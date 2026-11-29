import io
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone

from stock_analysis.adapters.inbound.cli import run_cli_async
from stock_analysis.agents import FundamentalOutput
from stock_analysis.app.domain import Exchange, FinancialPeriod, SourceReference
from stock_analysis.app.ports import (
    FinancialStatementsBatch,
    MarketQuoteSnapshot,
    SymbolMatch,
)
from stock_analysis.bootstrap import build_analyze_stock_use_case


class FakeStructuredRunnable:
    def __init__(self, output: FundamentalOutput) -> None:
        self._output = output

    async def ainvoke(self, _messages):
        return self._output


class FakeChatModel:
    def __init__(self, output: FundamentalOutput) -> None:
        self._output = output

    def with_structured_output(self, _schema):
        return FakeStructuredRunnable(self._output)


class FakeFinancialData:
    async def fetch_financials(
        self, symbol: str, exchange: Exchange
    ) -> FinancialStatementsBatch:
        source = SourceReference(
            source_id=f"yf-fin-{symbol}",
            title=f"{symbol} Financials",
            provider="fake",
            retrieved_at=datetime.now(timezone.utc),
        )
        return FinancialStatementsBatch(
            periods=(
                FinancialPeriod(fiscal_year=2024, revenue=1000.0),
                FinancialPeriod(
                    fiscal_year=2025,
                    revenue=1120.0,
                    operating_profit=224.0,
                    net_income=168.0,
                    operating_cash_flow=195.0,
                    capex=20.0,
                    total_debt=30.0,
                    total_equity=950.0,
                ),
            ),
            sources=(source,),
        )


class FakeMarketData:
    async def fetch_market_snapshot(
        self, symbol: str, exchange: Exchange
    ) -> MarketQuoteSnapshot:
        return MarketQuoteSnapshot(
            symbol=symbol,
            exchange=exchange,
            last_price=1850.0,
            currency="INR",
            sources=(),
        )


class FakeSymbolLookup:
    async def lookup_symbols(self, query: str) -> tuple[SymbolMatch, ...]:
        return (SymbolMatch(symbol=query.strip().upper()),)


class BootstrapAndCliTests(unittest.IsolatedAsyncioTestCase):
    async def test_bootstrap_and_cli_render_end_to_end_report(self):
        fake_llm = FakeChatModel(
            FundamentalOutput(
                status="complete",
                findings=["12% YoY revenue growth with 20% operating margin."],
                source_references=["yf-fin-INFY"],
                assumptions=["Maintain 19-21% operating margin."],
                missing_evidence=[],
            )
        )
        use_case = build_analyze_stock_use_case(
            chat_model=fake_llm,
            financial_data=FakeFinancialData(),
            market_data=FakeMarketData(),
            symbol_lookup=FakeSymbolLookup(),
        )

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            exit_code = await run_cli_async(
                ["--symbol", "infy", "--exchange", "NSE", "--horizon", "3"],
                use_case=use_case,
            )

        output = buffer.getvalue()
        self.assertEqual(exit_code, 0)
        self.assertIn("=== INFY (NSE) — 3Y Research ===", output)
        self.assertIn("Release Gate: PUBLISH", output)
        self.assertIn("Quote Source: unknown", output)
        self.assertIn("Quote As Of : unavailable", output)
        self.assertIn("Revenue Growth YoY : 12.0%", output)
        self.assertIn("12% YoY revenue growth with 20% operating margin.", output)


if __name__ == "__main__":
    unittest.main()