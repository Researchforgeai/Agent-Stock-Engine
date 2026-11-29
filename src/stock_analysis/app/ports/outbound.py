"""Outbound port interfaces defining what the application core needs from external systems."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from stock_analysis.app.domain import (
    AgentResult,
    EvidenceSnapshot,
    Exchange,
    FinancialPeriod,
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


@runtime_checkable
class FinancialDataPort(Protocol):
    """Port for retrieving normalized company financial statements."""

    async def fetch_financials(
        self, symbol: str, exchange: Exchange
    ) -> FinancialStatementsBatch: ...


@runtime_checkable
class MarketDataPort(Protocol):
    """Port for retrieving market price and quote context."""

    async def fetch_market_snapshot(
        self, symbol: str, exchange: Exchange
    ) -> MarketQuoteSnapshot: ...


@runtime_checkable
class ResearchWorkflowPort(Protocol):
    """Port for executing the specialist agent reasoning workflow."""

    async def run(
        self, snapshot: EvidenceSnapshot
    ) -> tuple[AgentResult, ...]: ...