"""Command-line inbound adapter for running single-stock fundamental analysis."""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence
import sys

from stock_analysis.app import (
    AnalyzeStockCommand,
    AnalyzeStockResponse,
    AnalyzeStockUseCase,
    AmbiguousSymbolError,
    SymbolNotFoundError,
)
from stock_analysis.app.domain import (
    Exchange,
    MarketHistoryEvidence,
    MarketTechnicalEvidence,
)
from stock_analysis.adapters.outbound.data import YahooMarketDataAdapter
from stock_analysis.adapters.outbound.mcp import NseMcpClient, NseMarketResearchAdapter
from stock_analysis.bootstrap import build_analyze_stock_use_case


def _fmt_num(value: float | None, suffix: str = "") -> str:
    return "N/A" if value is None else f"{value}{suffix}"


def _format_market_history(evidence: MarketHistoryEvidence) -> list[str]:
    lines = [
        "",
        "--- NSE Historical Evidence ---",
        f"History Status      : {evidence.history_status.value}",
        f"Requested Range     : {evidence.from_date} to {evidence.to_date}",
        "Price Basis         : raw, unadjusted NSE OHLCV",
        f"Trading Days        : {len(evidence.bars)}",
        f"Corporate Actions   : {evidence.corporate_actions_status.value} "
        f"({len(evidence.corporate_actions)})",
        "History Sources     : "
        + (
            ", ".join(sorted({source.provider for source in evidence.sources}))
            if evidence.sources
            else "unavailable"
        ),
    ]
    if evidence.bars:
        lines.append(
            f"Returned Bar Range  : {evidence.bars[0].trading_date} to "
            f"{evidence.bars[-1].trading_date}"
        )
    for action in evidence.corporate_actions:
        lines.append(
            f"  - {action.ex_date} {action.action_type}: {action.purpose}"
        )
    lines.extend(f"History Warning     : {warning}" for warning in evidence.warnings)
    return lines


def _format_market_technical(evidence: MarketTechnicalEvidence) -> list[str]:
    lines = [
        "",
        "--- NSE Technical Evidence ---",
        f"Technical Source    : "
        + (
            ", ".join(sorted({source.provider for source in evidence.sources}))
            if evidence.sources
            else "unavailable"
        ),
        f"Corporate Action Coverage : {evidence.corporate_actions_status.value} "
        f"(requested from {evidence.corporate_actions_from_date})",
        "Moving Averages    :",
    ]
    for metric in evidence.moving_averages:
        value = _fmt_num(metric.value, " INR")
        as_of = metric.as_of_date.isoformat() if metric.as_of_date else "unknown"
        lines.append(
            f"  {metric.days:>3}-day SMA        : {value} "
            f"({metric.status.value}, as of {as_of})"
        )
        lines.extend(f"    Warning          : {warning}" for warning in metric.warnings)

    volume = evidence.volume_analysis
    lines.extend(
        [
            f"Volume Analysis     : {volume.status.value} "
            f"({volume.days_analysed or 'N/A'}/{volume.requested_days} days)",
            f"  Average Volume    : {_fmt_num(volume.average_volume)}",
            f"  Maximum / Minimum : {_fmt_num(volume.maximum_volume)} / "
            f"{_fmt_num(volume.minimum_volume)}",
            f"  Latest Volume     : {_fmt_num(volume.last_volume)} "
            f"({_fmt_num(volume.last_vs_average_percent, '%')} vs average)",
            f"  Volume Spike Days : {_fmt_num(volume.volume_spike_days)}",
        ]
    )
    if volume.as_of_date is not None:
        lines.append(f"  Volume As Of      : {volume.as_of_date}")
    for day in volume.recent_days:
        lines.append(
            f"    {day.trading_date} volume={day.volume}, "
            f"vs_avg={day.vs_average_percent}%, close={day.close_price}, "
            f"change={day.percent_change}%"
        )
    lines.extend(f"  Volume Warning    : {warning}" for warning in volume.warnings)
    lines.extend(f"Technical Warning   : {warning}" for warning in evidence.warnings)
    return lines


def format_analysis_report(response: AnalyzeStockResponse) -> str:
    """Render an AnalyzeStockResponse into a concise plain-text report."""
    snap = response.snapshot
    metrics = snap.metrics
    quote = response.market_quote

    lines = [
        f"=== {snap.symbol} ({snap.exchange.value}) — {snap.horizon_years}Y Research ===",
        f"Snapshot ID : {snap.snapshot_id}",
        f"Latest Price: {_fmt_num(quote.last_price, f' {quote.currency}')}",
        f"Quote Source: {quote.sources[0].provider if quote.sources else 'unknown'}",
        (
            f"Quote As Of : {quote.latest_timestamp.isoformat()}"
            if quote.latest_timestamp is not None
            else "Quote As Of : unavailable"
        ),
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

    if response.market_history is not None:
        lines.extend(_format_market_history(response.market_history))
    elif response.market_history_error is not None:
        lines.extend(
            [
                "",
                "--- NSE Historical Evidence ---",
                "History Status      : unavailable",
                f"History Error       : {response.market_history_error}",
            ]
        )

    if response.market_technical_evidence is not None:
        lines.extend(_format_market_technical(response.market_technical_evidence))
    elif response.market_technical_error is not None:
        lines.extend(
            [
                "",
                "--- NSE Technical Evidence ---",
                "Technical Status    : unavailable",
                f"Technical Error     : {response.market_technical_error}",
            ]
        )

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
        description="Run evidence-backed research for an Indian listed stock.",
    )
    parser.add_argument(
        "--symbol",
        required=True,
        help="NSE ticker symbol or partial ticker query (e.g. INFY, TCS)",
    )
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
    parser.add_argument(
        "--market-period",
        choices=("3m", "6m", "1y", "2y"),
        default="1y",
        help="NSE historical-data period (default: 1y)",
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
        market_period_months={"3m": 3, "6m": 6, "1y": 12, "2y": 24}[
            args.market_period
        ],
    )
    try:
        if use_case is not None:
            response = await use_case.execute(command)
        elif command.exchange is Exchange.NSE:
            async with NseMcpClient() as nse_client:
                nse_research = NseMarketResearchAdapter(nse_client)
                runner = build_analyze_stock_use_case(
                    market_data=nse_research,
                    symbol_lookup=nse_research,
                    market_research=nse_research,
                )
                response = await runner.execute(command)
        else:
            runner = build_analyze_stock_use_case(
                market_data=YahooMarketDataAdapter(),
            )
            response = await runner.execute(command)
    except (SymbolNotFoundError, AmbiguousSymbolError) as exc:
        print(f"Symbol resolution failed: {exc}", file=sys.stderr)
        return 2

    print(format_analysis_report(response))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    return asyncio.run(run_cli_async(argv))


if __name__ == "__main__":
    raise SystemExit(main())