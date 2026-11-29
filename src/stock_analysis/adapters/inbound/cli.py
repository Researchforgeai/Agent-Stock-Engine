"""Command-line inbound adapter for running single-stock fundamental analysis."""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence

from stock_analysis.app import (
    AnalyzeStockCommand,
    AnalyzeStockResponse,
    AnalyzeStockUseCase,
)
from stock_analysis.app.domain import Exchange
from stock_analysis.bootstrap import build_analyze_stock_use_case


def _fmt_num(value: float | None, suffix: str = "") -> str:
    return "N/A" if value is None else f"{value}{suffix}"


def format_analysis_report(response: AnalyzeStockResponse) -> str:
    """Render an AnalyzeStockResponse into a concise plain-text report."""
    snap = response.snapshot
    metrics = snap.metrics
    quote = response.market_quote

    lines = [
        f"=== {snap.symbol} ({snap.exchange.value}) — {snap.horizon_years}Y Research ===",
        f"Snapshot ID : {snap.snapshot_id}",
        f"Latest Price: {_fmt_num(quote.last_price, f' {quote.currency}')}",
        f"Release Gate: {response.publication_status.value.upper()}",
        "Gate Reasons:",
        *(f"  - {reason}" for reason in response.publication_reasons),
        "",
        f"--- Computed Metrics (FY{metrics.latest_fiscal_year or 'N/A'}) ---",
        f"  Revenue Growth YoY : {_fmt_num(metrics.revenue_growth_yoy_pct, '%')}",
        f"  Operating Margin   : {_fmt_num(metrics.operating_margin_pct, '%')}",
        f"  Net Margin         : {_fmt_num(metrics.net_margin_pct, '%')}",
        f"  ROE                : {_fmt_num(metrics.roe_pct, '%')}",
        f"  FCF / Net Income   : {_fmt_num(metrics.fcf_to_net_income_pct, '%')}",
        f"  Debt / Equity      : {_fmt_num(metrics.debt_to_equity)}",
    ]

    if metrics.missing_fields:
        lines.append(f"  Missing Inputs     : {', '.join(metrics.missing_fields)}")

    for result in response.agent_results:
        lines.extend(
            [
                "",
                f"--- Agent: {result.role.value} ({result.status.value}) ---",
                "Findings:",
                *(f"  * {item}" for item in (result.findings or ("None",))),
                "Operating Assumptions:",
                *(f"  * {item}" for item in (result.assumptions or ("None",))),
                "Source References:",
                *(f"  * {item}" for item in (result.source_references or ("None",))),
                "Missing Evidence:",
                *(f"  * {item}" for item in (result.missing_evidence or ("None",))),
            ]
        )

    return "\n".join(lines)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="stock-analysis",
        description="Run fundamental equity research for an Indian listed stock.",
    )
    parser.add_argument("--symbol", required=True, help="Ticker symbol (e.g. INFY, TCS)")
    parser.add_argument(
        "--exchange",
        default=Exchange.NSE.value,
        choices=[ex.value for ex in Exchange],
        help="Exchange (default: NSE)",
    )
    parser.add_argument(
        "--horizon",
        type=int,
        default=3,
        help="Investment horizon in years (default: 3)",
    )
    return parser


async def run_cli_async(
    argv: Sequence[str] | None = None,
    *,
    use_case: AnalyzeStockUseCase | None = None,
) -> int:
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    command = AnalyzeStockCommand(
        symbol=args.symbol,
        exchange=Exchange(args.exchange),
        horizon_years=args.horizon,
    )
    runner = use_case or build_analyze_stock_use_case()
    response = await runner.execute(command)
    print(format_analysis_report(response))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    return asyncio.run(run_cli_async(argv))


if __name__ == "__main__":
    raise SystemExit(main())