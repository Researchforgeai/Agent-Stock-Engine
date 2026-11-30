import unittest
from datetime import date, datetime, timezone

from stock_analysis.app.domain import (
    AgentResult,
    AgentRole,
    AgentStatus,
    CorporateActionEvent,
    EvidenceSnapshot,
    Exchange,
    FinancialPeriod,
    MarketEvidenceStatus,
    MarketHistoryEvidence,
    MarketTechnicalEvidence,
    SourceReference,
)
from stock_analysis.app.ports import (
    FinancialDataPort,
    FinancialStatementsBatch,
    MarketDataPort,
    MarketQuoteSnapshot,
    MarketResearchDataPort,
    ResearchWorkflowPort,
    SymbolLookupPort,
    SymbolMatch,
)


class FakeFinancialAdapter:
    async def fetch_financials(
        self, symbol: str, exchange: Exchange
    ) -> FinancialStatementsBatch:
        source = SourceReference(
            source_id="src-fin",
            title=f"{symbol} Statements",
            provider="fake",
            retrieved_at=datetime.now(timezone.utc),
        )
        return FinancialStatementsBatch(
            periods=(FinancialPeriod(fiscal_year=2025, revenue=1000.0),),
            sources=(source,),
        )


class FakeMarketAdapter:
    async def fetch_market_snapshot(
        self, symbol: str, exchange: Exchange
    ) -> MarketQuoteSnapshot:
        return MarketQuoteSnapshot(
            symbol=symbol,
            exchange=exchange,
            last_price=1500.0,
            currency="INR",
            sources=(),
        )


class FakeSymbolLookup:
    async def lookup_symbols(self, query: str) -> tuple[SymbolMatch, ...]:
        return (SymbolMatch(symbol=query.strip().upper()),)


class FakeMarketResearch:
    async def fetch_market_history(
        self, symbol: str, exchange: Exchange, *, months: int, end_date: date
    ) -> MarketHistoryEvidence:
        return MarketHistoryEvidence(
            symbol=symbol,
            exchange=exchange,
            from_date=date(2025, 1, 1),
            to_date=end_date,
            bars=(),
            corporate_actions=(
                CorporateActionEvent(
                    ex_date=date(2025, 5, 1),
                    action_type="DIVIDEND",
                    purpose="Dividend",
                    adjustment_factor=1.0,
                ),
            ),
            history_status=MarketEvidenceStatus.AVAILABLE,
            corporate_actions_status=MarketEvidenceStatus.AVAILABLE,
            sources=(),
        )

    async def fetch_technical_evidence(
        self,
        symbol: str,
        exchange: Exchange,
        *,
        history: MarketHistoryEvidence,
    ) -> MarketTechnicalEvidence:
        raise NotImplementedError


class FakeWorkflowRunner:
    async def run(self, snapshot: EvidenceSnapshot) -> tuple[AgentResult, ...]:
        return (
            AgentResult(
                role=AgentRole.FUNDAMENTAL,
                status=AgentStatus.COMPLETE,
                evidence_snapshot_id=snapshot.snapshot_id,
                findings=("Sample finding",),
                source_references=("src-fin",),
                assumptions=("Stable margins",),
                missing_evidence=(),
            ),
        )


class OutboundPortsContractTests(unittest.TestCase):
    def test_structural_typing_matches_ports_without_inheritance(self):
        self.assertIsInstance(FakeFinancialAdapter(), FinancialDataPort)
        self.assertIsInstance(FakeMarketAdapter(), MarketDataPort)
        self.assertIsInstance(FakeSymbolLookup(), SymbolLookupPort)
        self.assertIsInstance(FakeMarketResearch(), MarketResearchDataPort)
        self.assertIsInstance(FakeWorkflowRunner(), ResearchWorkflowPort)


if __name__ == "__main__":
    unittest.main()