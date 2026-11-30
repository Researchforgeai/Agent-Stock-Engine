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


@dataclass(frozen=True)
class MovingAverageEvidence:
    """One provider-reported simple moving average."""

    days: int
    value: float | None
    as_of_date: date | None
    status: MarketEvidenceStatus
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class VolumeAnalysisDay:
    """One recent daily volume observation from an NSE volume analysis."""

    trading_date: date
    volume: int
    vs_average_percent: float
    close_price: float
    percent_change: float


@dataclass(frozen=True)
class VolumeAnalysisEvidence:
    """Normalized volume summary and recent daily observations."""

    requested_days: int
    days_analysed: int | None
    average_volume: float | None
    maximum_volume: int | None
    minimum_volume: int | None
    last_volume: int | None
    last_vs_average_percent: float | None
    volume_spike_days: int | None
    recent_days: tuple[VolumeAnalysisDay, ...]
    as_of_date: date | None
    status: MarketEvidenceStatus
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class MarketTechnicalEvidence:
    """Moving-average and volume evidence with corporate-action context."""

    symbol: str
    exchange: Exchange
    moving_averages: tuple[MovingAverageEvidence, ...]
    volume_analysis: VolumeAnalysisEvidence
    corporate_actions_from_date: date
    corporate_actions_status: MarketEvidenceStatus
    corporate_actions: tuple[CorporateActionEvent, ...]
    sources: tuple[SourceReference, ...]
    warnings: tuple[str, ...] = ()
