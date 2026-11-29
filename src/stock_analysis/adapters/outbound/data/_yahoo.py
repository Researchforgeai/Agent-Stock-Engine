"""Shared helpers for normalizing yfinance payloads."""

from __future__ import annotations

import math
from typing import Any

from stock_analysis.app.domain import Exchange


def to_yahoo_symbol(symbol: str, exchange: Exchange) -> str:
    """Map an Indian ticker and exchange to Yahoo Finance suffix notation."""
    clean = symbol.strip().upper()
    if not clean:
        raise ValueError("symbol must not be empty")
    if clean.endswith((".NS", ".BO")):
        return clean
    suffix = ".NS" if exchange == Exchange.NSE else ".BO"
    return f"{clean}{suffix}"


def to_optional_float(value: Any) -> float | None:
    """Convert numeric values to float, keeping NaN/missing as None."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def extract_row_by_year(
    frame: Any,
    candidate_labels: tuple[str, ...],
) -> dict[int, float | None]:
    """Extract {fiscal_year: value} from a yfinance statement DataFrame."""
    if frame is None or getattr(frame, "empty", True):
        return {}

    matched_label = next(
        (label for label in candidate_labels if label in frame.index),
        None,
    )
    if matched_label is None:
        return {}

    values_by_year: dict[int, float | None] = {}
    for col in frame.columns:
        year = col.year if hasattr(col, "year") else int(str(col)[:4])
        values_by_year[year] = to_optional_float(frame.loc[matched_label, col])
    return values_by_year