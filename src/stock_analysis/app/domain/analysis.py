"""Pure domain models and deterministic fundamental calculations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4

from stock_analysis.app.domain.enums import AgentRole, AgentStatus, Exchange


@dataclass(frozen=True)
class SourceReference:
    """Tracks where a specific piece of evidence came from."""

    source_id: str
    title: str
    provider: str
    retrieved_at: datetime
    url: str | None = None


@dataclass(frozen=True)
class FinancialPeriod:
    """Normalized annual financial numbers (in INR crores or consistent unit).

    Missing items stay None so downstream logic never mistakes missing for zero.
    """

    fiscal_year: int
    revenue: float | None = None
    operating_profit: float | None = None
    net_income: float | None = None
    operating_cash_flow: float | None = None
    capex: float | None = None
    free_cash_flow: float | None = None
    total_debt: float | None = None
    total_equity: float | None = None


@dataclass(frozen=True)
class FundamentalMetrics:
    """Deterministic ratios computed in Python before any LLM agent runs."""

    latest_fiscal_year: int | None
    revenue_growth_yoy_pct: float | None
    operating_margin_pct: float | None
    net_margin_pct: float | None
    roe_pct: float | None
    fcf_to_net_income_pct: float | None
    debt_to_equity: float | None
    missing_fields: tuple[str, ...]


@dataclass(frozen=True)
class EvidenceSnapshot:
    """Immutable, versioned evidence bundle shared across all agents."""

    snapshot_id: str
    symbol: str
    exchange: Exchange
    horizon_years: int
    created_at: datetime
    periods: tuple[FinancialPeriod, ...]
    metrics: FundamentalMetrics
    sources: tuple[SourceReference, ...]
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class AgentResult:
    """Minimal structured output returned by every specialist agent."""

    role: AgentRole
    status: AgentStatus
    evidence_snapshot_id: str
    findings: tuple[str, ...]
    source_references: tuple[str, ...]
    assumptions: tuple[str, ...]
    missing_evidence: tuple[str, ...]


def _safe_pct(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator is None or denominator <= 0:
        return None
    return round((numerator / denominator) * 100.0, 2)


def _derive_fcf(period: FinancialPeriod) -> float | None:
    if period.free_cash_flow is not None:
        return period.free_cash_flow
    if period.operating_cash_flow is not None and period.capex is not None:
        # Capex may be reported as negative outflow or positive spend; normalize with abs().
        return period.operating_cash_flow - abs(period.capex)
    return None


def calculate_fundamental_metrics(
    periods: tuple[FinancialPeriod, ...],
) -> FundamentalMetrics:
    """Compute core ratios and explicitly record any missing inputs."""
    if not periods:
        return FundamentalMetrics(
            latest_fiscal_year=None,
            revenue_growth_yoy_pct=None,
            operating_margin_pct=None,
            net_margin_pct=None,
            roe_pct=None,
            fcf_to_net_income_pct=None,
            debt_to_equity=None,
            missing_fields=("financial_periods",),
        )

    ordered = tuple(sorted(periods, key=lambda p: p.fiscal_year))
    latest = ordered[-1]
    missing: list[str] = []

    revenue_growth: float | None = None
    if len(ordered) >= 2:
        prev = ordered[-2]
        if latest.revenue is not None and prev.revenue is not None and prev.revenue > 0:
            revenue_growth = round(
                ((latest.revenue - prev.revenue) / prev.revenue) * 100.0, 2
            )
        else:
            missing.append("prior_revenue_for_growth")
    else:
        missing.append("two_periods_for_yoy_growth")

    operating_margin = _safe_pct(latest.operating_profit, latest.revenue)
    if operating_margin is None:
        missing.append("operating_margin_inputs")

    net_margin = _safe_pct(latest.net_income, latest.revenue)
    if net_margin is None:
        missing.append("net_margin_inputs")

    roe = _safe_pct(latest.net_income, latest.total_equity)
    if roe is None:
        missing.append("roe_inputs")

    fcf = _derive_fcf(latest)
    fcf_conversion = _safe_pct(fcf, latest.net_income)
    if fcf_conversion is None:
        missing.append("fcf_conversion_inputs")

    debt_to_equity: float | None = None
    if (
        latest.total_debt is not None
        and latest.total_equity is not None
        and latest.total_equity > 0
    ):
        debt_to_equity = round(latest.total_debt / latest.total_equity, 2)
    else:
        missing.append("debt_to_equity_inputs")

    return FundamentalMetrics(
        latest_fiscal_year=latest.fiscal_year,
        revenue_growth_yoy_pct=revenue_growth,
        operating_margin_pct=operating_margin,
        net_margin_pct=net_margin,
        roe_pct=roe,
        fcf_to_net_income_pct=fcf_conversion,
        debt_to_equity=debt_to_equity,
        missing_fields=tuple(missing),
    )


def build_evidence_snapshot(
    *,
    symbol: str,
    exchange: Exchange,
    horizon_years: int,
    periods: tuple[FinancialPeriod, ...],
    sources: tuple[SourceReference, ...],
    notes: tuple[str, ...] = (),
) -> EvidenceSnapshot:
    """Validate inputs, compute metrics, and freeze an EvidenceSnapshot."""
    clean_symbol = symbol.strip().upper()
    if not clean_symbol:
        raise ValueError("symbol must not be empty")
    if horizon_years <= 0:
        raise ValueError("horizon_years must be positive")

    ordered_periods = tuple(sorted(periods, key=lambda p: p.fiscal_year))
    metrics = calculate_fundamental_metrics(ordered_periods)

    return EvidenceSnapshot(
        snapshot_id=f"snap-{clean_symbol}-{uuid4().hex[:8]}",
        symbol=clean_symbol,
        exchange=exchange,
        horizon_years=horizon_years,
        created_at=datetime.now(timezone.utc),
        periods=ordered_periods,
        metrics=metrics,
        sources=sources,
        notes=notes,
    )