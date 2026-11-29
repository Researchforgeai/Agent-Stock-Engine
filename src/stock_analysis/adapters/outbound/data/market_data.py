"""Market price outbound adapter backed by yfinance."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

import yfinance as yf

from stock_analysis.adapters.outbound.data._yahoo import (
    to_optional_float,
    to_yahoo_symbol,
)
from stock_analysis.app.domain import Exchange, SourceReference
from stock_analysis.app.ports import MarketQuoteSnapshot


class YahooMarketDataAdapter:
    """Fetches latest market price and currency metadata via yfinance."""

    def __init__(
        self,
        ticker_factory: Callable[[str], Any] | None = None,
    ) -> None:
        self._ticker_factory = ticker_factory or yf.Ticker

    async def fetch_market_snapshot(
        self, symbol: str, exchange: Exchange
    ) -> MarketQuoteSnapshot:
        clean_symbol = symbol.strip().upper()
        yahoo_symbol = to_yahoo_symbol(clean_symbol, exchange)
        return await asyncio.to_thread(
            self._fetch_sync, clean_symbol, exchange, yahoo_symbol
        )

    def _fetch_sync(
        self, symbol: str, exchange: Exchange, yahoo_symbol: str
    ) -> MarketQuoteSnapshot:
        ticker = self._ticker_factory(yahoo_symbol)
        fast_info = getattr(ticker, "fast_info", {}) or {}

        last_price = to_optional_float(fast_info.get("lastPrice"))
        currency = str(fast_info.get("currency") or "INR")

        source = SourceReference(
            source_id=f"yf-mkt-{yahoo_symbol}",
            title=f"{yahoo_symbol} Market Quote (Yahoo Finance)",
            provider="yfinance",
            retrieved_at=datetime.now(timezone.utc),
            url=f"https://finance.yahoo.com/quote/{yahoo_symbol}",
        )
        return MarketQuoteSnapshot(
            symbol=symbol,
            exchange=exchange,
            last_price=last_price,
            currency=currency,
            sources=(source,),
        )