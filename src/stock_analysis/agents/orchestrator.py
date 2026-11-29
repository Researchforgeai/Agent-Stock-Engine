"""Workflow orchestrator implementing ResearchWorkflowPort."""

from __future__ import annotations

from stock_analysis.agents.specialists import FundamentalAgent
from stock_analysis.app.domain import AgentResult, EvidenceSnapshot


class ResearchOrchestrator:
    """Coordinates specialist agents over a shared EvidenceSnapshot."""

    def __init__(self, fundamental_agent: FundamentalAgent) -> None:
        self._fundamental_agent = fundamental_agent

    async def run(self, snapshot: EvidenceSnapshot) -> tuple[AgentResult, ...]:
        fundamental_result = await self._fundamental_agent.analyze(snapshot)
        return (fundamental_result,)