"""Specialist LLM agents operating on frozen EvidenceSnapshot objects."""

from __future__ import annotations

from typing import Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from stock_analysis.agents.prompts import (
    FUNDAMENTAL_SYSTEM_PROMPT,
    format_fundamental_user_prompt,
)
from stock_analysis.app.domain import (
    AgentResult,
    AgentRole,
    AgentStatus,
    EvidenceSnapshot,
)


class FundamentalOutput(BaseModel):
    """Structured schema enforced on the LLM response."""

    status: Literal["complete", "partial", "abstain"] = Field(
        description="Assessment completeness based on available snapshot evidence."
    )
    findings: list[str] = Field(
        description="Evidence-backed findings on growth, margins, cash conversion, and balance sheet."
    )
    source_references: list[str] = Field(
        description="List of source_id values from the snapshot supporting these findings."
    )
    assumptions: list[str] = Field(
        description="Operating assumptions for downstream valuation over the requested horizon."
    )
    missing_evidence: list[str] = Field(
        description="Explicitly missing data or context needed for higher confidence."
    )


class FundamentalAgent:
    """Evaluates business quality and operating assumptions from an EvidenceSnapshot."""

    def __init__(self, chat_model: BaseChatModel) -> None:
        self._structured_model = chat_model.with_structured_output(FundamentalOutput)

    async def analyze(self, snapshot: EvidenceSnapshot) -> AgentResult:
        if not snapshot.periods:
            return AgentResult(
                role=AgentRole.FUNDAMENTAL,
                status=AgentStatus.ABSTAIN,
                evidence_snapshot_id=snapshot.snapshot_id,
                findings=(),
                source_references=(),
                assumptions=(),
                missing_evidence=snapshot.metrics.missing_fields or ("financial_periods",),
            )

        messages = [
            SystemMessage(content=FUNDAMENTAL_SYSTEM_PROMPT),
            HumanMessage(content=format_fundamental_user_prompt(snapshot)),
        ]
        raw_response = await self._structured_model.ainvoke(messages)
        parsed = FundamentalOutput.model_validate(raw_response)

        return AgentResult(
            role=AgentRole.FUNDAMENTAL,
            status=AgentStatus(parsed.status),
            evidence_snapshot_id=snapshot.snapshot_id,
            findings=tuple(parsed.findings),
            source_references=tuple(parsed.source_references),
            assumptions=tuple(parsed.assumptions),
            missing_evidence=tuple(parsed.missing_evidence),
        )