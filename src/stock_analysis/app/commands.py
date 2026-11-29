"""Inbound application command DTOs."""

from __future__ import annotations

from dataclasses import dataclass

from stock_analysis.app.domain import Exchange


@dataclass(frozen=True)
class AnalyzeStockCommand:
    """Request to run evidence-backed research for a single listed security."""

    symbol: str
    exchange: Exchange = Exchange.NSE
    horizon_years: int = 3
    market_period_months: int = 12

    def __post_init__(self) -> None:
        normalized = self.symbol.strip().upper()
        if not normalized:
            raise ValueError("symbol must not be empty")
        if self.horizon_years <= 0:
            raise ValueError("horizon_years must be positive")
        if (
            isinstance(self.market_period_months, bool)
            or not isinstance(self.market_period_months, int)
            or not 1 <= self.market_period_months <= 24
        ):
            raise ValueError("market_period_months must be between 1 and 24")
        object.__setattr__(self, "symbol", normalized)