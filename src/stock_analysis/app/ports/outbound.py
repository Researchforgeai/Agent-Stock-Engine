"""Outbound port interfaces defining what the application core needs from external systems."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol, runtime_checkable

from stock_analysis.app.domain import (
    AgentResult,
    EvidenceSnapshot,
    Exchange,
    FinancialPeriod,
    MarketHistoryEvidence,
    MarketTechnicalEvidence,
    SourceReference,
)


@dataclass(frozen=True)
class FinancialStatementsBatch:
    """Normalized financial periods and provenance returned by a financial adapter."""

    periods: tuple[FinancialPeriod, ...]
    sources: tuple[SourceReference, ...]


@dataclass(frozen=True)
class MarketQuoteSnapshot:
    """Minimal market price context returned by a market-data adapter."""

    symbol: str
    exchange: Exchange
    last_price: float | None
    currency: str
    sources: tuple[SourceReference, ...]
    open_price: float | None = None
    high_price: float | None = None
    low_price: float | None = None
    change: float | None = None
    change_percent: float | None = None
    volume: int | None = None
    fifty_two_week_high: float | None = None
    fifty_two_week_low: float | None = None
    series: str | None = None
    latest_timestamp: datetime | None = None


@dataclass(frozen=True)
class SymbolMatch:
    """A normalized NSE symbol candidate returned by a symbol lookup provider."""

    symbol: str
    last_close: float | None = None
    percent_change: float | None = None
    as_of_date: date | None = None

    def __post_init__(self) -> None:
        normalized = self.symbol.strip().upper()
        if not normalized:
            raise ValueError("Symbol match must not be empty")
        object.__setattr__(self, "symbol", normalized)


@runtime_checkable
class FinancialDataPort(Protocol):
    """Port for retrieving normalized company financial statements."""

    async def fetch_financials(
        self, symbol: str, exchange: Exchange
    ) -> FinancialStatementsBatch: ...


@runtime_checkable
class MarketDataPort(Protocol):
    """Port for retrieving a market quote for a resolved symbol."""

    async def fetch_market_snapshot(
        self, symbol: str, exchange: Exchange
    ) -> MarketQuoteSnapshot: ...


@runtime_checkable
class SymbolLookupPort(Protocol):
    """Port for finding listed symbols from a user-provided query."""

    async def lookup_symbols(self, query: str) -> tuple[SymbolMatch, ...]: ...


@runtime_checkable
class MarketResearchDataPort(Protocol):
    """Port for retrieving historical prices and NSE technical evidence."""

    async def fetch_market_history(
        self,
        symbol: str,
        exchange: Exchange,
        *,
        months: int,
        end_date: date,
    ) -> MarketHistoryEvidence: ...

    async def fetch_technical_evidence(
        self,
        symbol: str,
        exchange: Exchange,
        *,
        history: MarketHistoryEvidence,
    ) -> MarketTechnicalEvidence: ...


@runtime_checkable
class ResearchWorkflowPort(Protocol):
    """Port for executing the specialist agent reasoning workflow."""

    async def run(
        self, snapshot: EvidenceSnapshot
    ) -> tuple[AgentResult, ...]: ...