"""Financial statement outbound adapter backed by yfinance."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

import yfinance as yf

from stock_analysis.adapters.outbound.data._yahoo import (
    extract_row_by_year,
    to_yahoo_symbol,
)
from stock_analysis.app.domain import Exchange, FinancialPeriod, SourceReference
from stock_analysis.app.ports import FinancialStatementsBatch


class YahooFinancialDataAdapter:
    """Fetches annual income, balance-sheet, and cash-flow data via yfinance."""

    def __init__(
        self,
        ticker_factory: Callable[[str], Any] | None = None,
    ) -> None:
        self._ticker_factory = ticker_factory or yf.Ticker

    async def fetch_financials(
        self, symbol: str, exchange: Exchange
    ) -> FinancialStatementsBatch:
        yahoo_symbol = to_yahoo_symbol(symbol, exchange)
        return await asyncio.to_thread(self._fetch_sync, yahoo_symbol)

    def _fetch_sync(self, yahoo_symbol: str) -> FinancialStatementsBatch:
        ticker = self._ticker_factory(yahoo_symbol)
        income = ticker.income_stmt
        balance = ticker.balance_sheet
        cashflow = ticker.cashflow

        revenue = extract_row_by_year(income, ("Total Revenue", "Operating Revenue"))
        operating_profit = extract_row_by_year(
            income, ("Operating Income", "EBIT")
        )
        net_income = extract_row_by_year(
            income, ("Net Income", "Net Income Common Stockholders")
        )
        operating_cf = extract_row_by_year(
            cashflow,
            ("Operating Cash Flow", "Cash Flow From Continuing Operating Activities"),
        )
        capex = extract_row_by_year(
            cashflow, ("Capital Expenditure", "Purchase Of PPE")
        )
        free_cf = extract_row_by_year(cashflow, ("Free Cash Flow",))
        total_debt = extract_row_by_year(balance, ("Total Debt",))
        total_equity = extract_row_by_year(
            balance,
            ("Stockholders Equity", "Common Stock Equity", "Total Equity Gross Minority Interest"),
        )

        years = sorted(
            {
                *revenue.keys(),
                *operating_profit.keys(),
                *net_income.keys(),
                *operating_cf.keys(),
                *total_debt.keys(),
                *total_equity.keys(),
            }
        )

        periods = tuple(
            FinancialPeriod(
                fiscal_year=year,
                revenue=revenue.get(year),
                operating_profit=operating_profit.get(year),
                net_income=net_income.get(year),
                operating_cash_flow=operating_cf.get(year),
                capex=capex.get(year),
                free_cash_flow=free_cf.get(year),
                total_debt=total_debt.get(year),
                total_equity=total_equity.get(year),
            )
            for year in years
        )

        source = SourceReference(
            source_id=f"yf-fin-{yahoo_symbol}",
            title=f"{yahoo_symbol} Annual Financial Statements (Yahoo Finance)",
            provider="yfinance",
            retrieved_at=datetime.now(timezone.utc),
            url=f"https://finance.yahoo.com/quote/{yahoo_symbol}/financials",
        )
        return FinancialStatementsBatch(periods=periods, sources=(source,))