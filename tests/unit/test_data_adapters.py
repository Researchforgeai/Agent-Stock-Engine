import math
import unittest
from types import SimpleNamespace

import pandas as pd

from stock_analysis.adapters.outbound.data import (
    YahooFinancialDataAdapter,
    YahooMarketDataAdapter,
)
from stock_analysis.app.domain import Exchange
from stock_analysis.app.ports import FinancialDataPort, MarketDataPort


class FakeTicker:
    def __init__(self, symbol: str) -> None:
        self.symbol = symbol
        cols = [pd.Timestamp("2025-03-31"), pd.Timestamp("2024-03-31")]
        self.income_stmt = pd.DataFrame(
            {
                cols[0]: [1500.0, 300.0, 225.0],
                cols[1]: [1200.0, 240.0, float("nan")],
            },
            index=["Total Revenue", "Operating Income", "Net Income"],
        )
        self.balance_sheet = pd.DataFrame(
            {
                cols[0]: [100.0, 1000.0],
                cols[1]: [120.0, 850.0],
            },
            index=["Total Debt", "Stockholders Equity"],
        )
        self.cashflow = pd.DataFrame(
            {
                cols[0]: [250.0, -30.0],
                cols[1]: [200.0, -25.0],
            },
            index=["Operating Cash Flow", "Capital Expenditure"],
        )
        self.fast_info = {"lastPrice": 1825.5, "currency": "INR"}


class YahooAdaptersTests(unittest.IsolatedAsyncioTestCase):
    def test_adapters_satisfy_outbound_ports(self):
        self.assertIsInstance(YahooFinancialDataAdapter(FakeTicker), FinancialDataPort)
        self.assertIsInstance(YahooMarketDataAdapter(FakeTicker), MarketDataPort)

    async def test_fetches_and_normalizes_financial_periods(self):
        seen_symbols: list[str] = []

        def factory(sym: str) -> FakeTicker:
            seen_symbols.append(sym)
            return FakeTicker(sym)

        adapter = YahooFinancialDataAdapter(ticker_factory=factory)
        batch = await adapter.fetch_financials("infy", Exchange.NSE)

        self.assertEqual(seen_symbols, ["INFY.NS"])
        self.assertEqual(len(batch.periods), 2)
        fy24, fy25 = batch.periods
        self.assertEqual(fy24.fiscal_year, 2024)
        self.assertIsNone(fy24.net_income)  # NaN stays None, never 0
        self.assertEqual(fy25.fiscal_year, 2025)
        self.assertEqual(fy25.revenue, 1500.0)
        self.assertEqual(batch.sources[0].provider, "yfinance")

    async def test_fetches_market_snapshot_and_handles_missing_price(self):
        def missing_price_factory(_sym: str) -> SimpleNamespace:
            return SimpleNamespace(fast_info={"lastPrice": math.nan, "currency": "INR"})

        adapter = YahooMarketDataAdapter(ticker_factory=missing_price_factory)
        quote = await adapter.fetch_market_snapshot("TCS", Exchange.BSE)

        self.assertEqual(quote.symbol, "TCS")
        self.assertEqual(quote.exchange, Exchange.BSE)
        self.assertIsNone(quote.last_price)
        self.assertEqual(quote.currency, "INR")


if __name__ == "__main__":
    unittest.main()