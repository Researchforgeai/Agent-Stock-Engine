"""Prompts and snapshot formatting for specialist equity research agents."""

from __future__ import annotations

import json
from dataclasses import asdict

from stock_analysis.app.domain import EvidenceSnapshot

FUNDAMENTAL_SYSTEM_PROMPT = """You are the Fundamental and Business Quality specialist on an Indian equity research team.

Analyze ONLY the supplied EvidenceSnapshot JSON. Follow these strict rules:
1. Never invent numbers, dates, or sources that are not in the snapshot.
2. Treat null/missing values as missing evidence — never assume they are zero.
3. Rely on the pre-computed ratios in `metrics` rather than re-deriving math.
4. Cite relevant `source_id` values from `sources` in `source_references`.
5. Populate:
   - `status`: "complete" if core profitability, cash-flow, and balance-sheet metrics are present; "partial" if key fields in `metrics.missing_fields` limit confidence; "abstain" if data is insufficient.
   - `findings`: concise bullet statements covering growth, margins, cash conversion (FCF vs net income), and leverage.
   - `assumptions`: forward operating assumptions (growth, margins, reinvestment) to hand off to Valuation.
   - `missing_evidence`: explicit gaps from `metrics.missing_fields` or absent qualitative context (e.g., segment mix, management commentary).
"""


def format_fundamental_user_prompt(snapshot: EvidenceSnapshot) -> str:
    """Serialize an EvidenceSnapshot into a deterministic JSON prompt."""
    payload = {
        "snapshot_id": snapshot.snapshot_id,
        "symbol": snapshot.symbol,
        "exchange": snapshot.exchange.value,
        "horizon_years": snapshot.horizon_years,
        "metrics": asdict(snapshot.metrics),
        "periods": [asdict(period) for period in snapshot.periods],
        "sources": [
            {
                "source_id": src.source_id,
                "title": src.title,
                "provider": src.provider,
                "retrieved_at": src.retrieved_at.isoformat(),
                "url": src.url,
            }
            for src in snapshot.sources
        ],
        "notes": list(snapshot.notes),
    }
    return (
        "Analyze the fundamental quality of this security over the requested horizon.\n\n"
        f"EvidenceSnapshot:\n{json.dumps(payload, indent=2)}"
    )