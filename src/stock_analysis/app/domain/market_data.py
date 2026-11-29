"""Provider-neutral models for historical market evidence."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from stock_analysis.app.domain.analysis import SourceReference
from stock_analysis.app.domain.enums import Exchange, MarketEvidenceStatus


@dataclass(frozen=True)
class HistoricalPriceBar:
    """One raw daily OHLCV record for an NSE-listed security."""

    trading_date: date
    open_price: float
    high_price: float
    low_price: float
    close_price: float
    volume: int
    series: str | None = None


@dataclass(frozen=True)
class CorporateActionEvent:
    """A normalized exchange-reported corporate action."""

    ex_date: date
    action_type: str
    purpose: str
    adjustment_factor: float | None = None


@dataclass(frozen=True)
class MarketHistoryEvidence:
    """Historical prices and corporate-action coverage for one requested period."""

    symbol: str
    exchange: Exchange
    from_date: date
    to_date: date
    bars: tuple[HistoricalPriceBar, ...]
    corporate_actions: tuple[CorporateActionEvent, ...]
    history_status: MarketEvidenceStatus
    corporate_actions_status: MarketEvidenceStatus
    sources: tuple[SourceReference, ...]
    warnings: tuple[str, ...] = ()
