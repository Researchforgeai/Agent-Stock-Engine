"""Application use cases orchestrating ports, domain logic, and release gates."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from stock_analysis.app.commands import AnalyzeStockCommand
from stock_analysis.app.errors import (
    AmbiguousSymbolError,
    MarketResearchError,
    SymbolNotFoundError,
)
from stock_analysis.app.domain import (
    AgentResult,
    AgentStatus,
    EvidenceSnapshot,
    Exchange,
    MarketHistoryEvidence,
    MarketTechnicalEvidence,
    PublicationStatus,
    build_evidence_snapshot,
)
from stock_analysis.app.ports import (
    FinancialDataPort,
    MarketDataPort,
    MarketQuoteSnapshot,
    MarketResearchDataPort,
    ResearchWorkflowPort,
    SymbolLookupPort,
    SymbolMatch,
)


@dataclass(frozen=True)
class AnalyzeStockResponse:
    """Complete output of an on-demand stock analysis run."""

    snapshot: EvidenceSnapshot
    market_quote: MarketQuoteSnapshot
    agent_results: tuple[AgentResult, ...]
    publication_status: PublicationStatus
    publication_reasons: tuple[str, ...]
    market_history: MarketHistoryEvidence | None = None
    market_history_error: str | None = None
    market_technical_evidence: MarketTechnicalEvidence | None = None
    market_technical_error: str | None = None


def _evaluate_publication_status(
    snapshot: EvidenceSnapshot,
    market_quote: MarketQuoteSnapshot,
    agent_results: tuple[AgentResult, ...],
) -> tuple[PublicationStatus, tuple[str, ...]]:
    """Apply deterministic Python publication rules (never delegated to an LLM)."""
    abstain_reasons: list[str] = []
    if not snapshot.periods:
        abstain_reasons.append("No financial periods available in snapshot.")
    if not agent_results:
        abstain_reasons.append("No specialist agent results produced.")
    for result in agent_results:
        if result.status == AgentStatus.ABSTAIN:
            abstain_reasons.append(f"Agent '{result.role.value}' abstained.")

    if abstain_reasons:
        return PublicationStatus.ABSTAIN, tuple(abstain_reasons)

    qualify_reasons: list[str] = []
    if snapshot.metrics.missing_fields:
        qualify_reasons.append(
            "Missing metric inputs: " + ", ".join(snapshot.metrics.missing_fields)
        )
    if market_quote.last_price is None:
        qualify_reasons.append("Latest market price is unavailable.")

    for result in agent_results:
        if result.status == AgentStatus.PARTIAL:
            qualify_reasons.append(f"Agent '{result.role.value}' returned partial status.")
        if result.missing_evidence:
            qualify_reasons.append(
                f"Agent '{result.role.value}' flagged missing evidence: "
                + ", ".join(result.missing_evidence)
            )
        if result.findings and not result.source_references:
            qualify_reasons.append(
                f"Agent '{result.role.value}' returned findings without source references."
            )

    if qualify_reasons:
        return PublicationStatus.QUALIFIED, tuple(qualify_reasons)

    return PublicationStatus.PUBLISH, ("All required evidence and citations verified.",)


def _resolve_symbol(query: str, matches: tuple[SymbolMatch, ...]) -> str:
    """Prefer one exact ticker match; otherwise accept one unambiguous candidate."""
    normalized_query = query.strip().upper()
    exact_matches = tuple(
        match for match in matches if match.symbol.strip().upper() == normalized_query
    )
    if len(exact_matches) == 1:
        return exact_matches[0].symbol.strip().upper()
    if len(exact_matches) > 1:
        raise AmbiguousSymbolError(query, exact_matches)
    if len(matches) == 1:
        return matches[0].symbol.strip().upper()
    if not matches:
        raise SymbolNotFoundError(query)
    raise AmbiguousSymbolError(query, matches)


class AnalyzeStockUseCase:
    """Executes the end-to-end single-stock research flow."""

    def __init__(
        self,
        *,
        financial_data: FinancialDataPort,
        market_data: MarketDataPort,
        research_workflow: ResearchWorkflowPort,
        symbol_lookup: SymbolLookupPort | None = None,
        market_research: MarketResearchDataPort | None = None,
    ) -> None:
        self._financial_data = financial_data
        self._market_data = market_data
        self._research_workflow = research_workflow
        self._symbol_lookup = symbol_lookup
        self._market_research = market_research

    async def execute(self, command: AnalyzeStockCommand) -> AnalyzeStockResponse:
        symbol = command.symbol
        if command.exchange is Exchange.NSE:
            if self._symbol_lookup is None:
                raise RuntimeError("NSE analysis requires a symbol lookup provider")
            matches = await self._symbol_lookup.lookup_symbols(command.symbol)
            symbol = _resolve_symbol(command.symbol, matches)

        financial_batch, market_quote, history_result = await asyncio.gather(
            self._financial_data.fetch_financials(symbol, command.exchange),
            self._market_data.fetch_market_snapshot(symbol, command.exchange),
            self._fetch_optional_market_history(symbol, command),
        )
        market_history, market_history_error = history_result
        technical_result = await self._fetch_optional_market_technical(
            symbol, command.exchange, market_history
        )
        market_technical_evidence, market_technical_error = technical_result

        price_note = (
            f"Latest market price: {market_quote.last_price} {market_quote.currency}"
            if market_quote.last_price is not None
            else "Latest market price unavailable."
        )

        snapshot = build_evidence_snapshot(
            symbol=symbol,
            exchange=command.exchange,
            horizon_years=command.horizon_years,
            periods=financial_batch.periods,
            sources=(*financial_batch.sources, *market_quote.sources),
            notes=(price_note,),
        )

        agent_results = await self._research_workflow.run(snapshot)
        publication_status, publication_reasons = _evaluate_publication_status(
            snapshot, market_quote, agent_results
        )

        return AnalyzeStockResponse(
            snapshot=snapshot,
            market_quote=market_quote,
            agent_results=agent_results,
            publication_status=publication_status,
            publication_reasons=publication_reasons,
            market_history=market_history,
            market_history_error=market_history_error,
            market_technical_evidence=market_technical_evidence,
            market_technical_error=market_technical_error,
        )

    async def _fetch_optional_market_history(
        self,
        symbol: str,
        command: AnalyzeStockCommand,
    ) -> tuple[MarketHistoryEvidence | None, str | None]:
        if self._market_research is None or command.exchange is not Exchange.NSE:
            return None, None
        try:
            evidence = await self._market_research.fetch_market_history(
                symbol,
                command.exchange,
                months=command.market_period_months,
                end_date=datetime.now(ZoneInfo("Asia/Kolkata")).date(),
            )
        except MarketResearchError as exc:
            return None, str(exc)
        return evidence, None

    async def _fetch_optional_market_technical(
        self,
        symbol: str,
        exchange: Exchange,
        history: MarketHistoryEvidence | None,
    ) -> tuple[MarketTechnicalEvidence | None, str | None]:
        if (
            self._market_research is None
            or exchange is not Exchange.NSE
            or history is None
        ):
            return None, None
        try:
            evidence = await self._market_research.fetch_technical_evidence(
                symbol, exchange, history=history
            )
        except MarketResearchError as exc:
            return None, str(exc)
        return evidence, None