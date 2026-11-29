import unittest
from datetime import datetime, timezone

from stock_analysis.agents import (
    FundamentalAgent,
    FundamentalOutput,
    ResearchOrchestrator,
)
from stock_analysis.app.domain import (
    AgentRole,
    AgentStatus,
    Exchange,
    FinancialPeriod,
    SourceReference,
    build_evidence_snapshot,
)
from stock_analysis.app.ports import ResearchWorkflowPort


class FakeStructuredRunnable:
    def __init__(self, output: FundamentalOutput) -> None:
        self._output = output
        self.recorded_messages: list[list[object]] = []

    async def ainvoke(self, messages):
        self.recorded_messages.append(list(messages))
        return self._output


class FakeChatModel:
    def __init__(self, output: FundamentalOutput) -> None:
        self.runnable = FakeStructuredRunnable(output)
        self.schema = None

    def with_structured_output(self, schema):
        self.schema = schema
        return self.runnable


class FundamentalAgentTests(unittest.IsolatedAsyncioTestCase):
    def _sample_snapshot(self, periods: tuple[FinancialPeriod, ...]):
        source = SourceReference(
            source_id="yf-fin-INFY.NS",
            title="INFY.NS Annual Financial Statements",
            provider="yfinance",
            retrieved_at=datetime.now(timezone.utc),
        )
        return build_evidence_snapshot(
            symbol="INFY",
            exchange=Exchange.NSE,
            horizon_years=3,
            periods=periods,
            sources=(source,),
        )

    def test_orchestrator_satisfies_research_workflow_port(self):
        fake_llm = FakeChatModel(
            FundamentalOutput(
                status="complete",
                findings=[],
                source_references=[],
                assumptions=[],
                missing_evidence=[],
            )
        )
        orchestrator = ResearchOrchestrator(FundamentalAgent(fake_llm))
        self.assertIsInstance(orchestrator, ResearchWorkflowPort)

    async def test_fundamental_agent_returns_structured_result_bound_to_snapshot(self):
        snapshot = self._sample_snapshot(
            (
                FinancialPeriod(fiscal_year=2024, revenue=1000.0),
                FinancialPeriod(
                    fiscal_year=2025,
                    revenue=1100.0,
                    operating_profit=220.0,
                    net_income=165.0,
                    operating_cash_flow=200.0,
                    capex=20.0,
                    total_debt=50.0,
                    total_equity=1000.0,
                ),
            )
        )
        fake_llm = FakeChatModel(
            FundamentalOutput(
                status="complete",
                findings=["Steady 10% revenue growth with 20% operating margin."],
                source_references=["yf-fin-INFY.NS"],
                assumptions=["8-10% annual revenue growth over 3 years."],
                missing_evidence=["Segment-level margin breakdown"],
            )
        )

        orchestrator = ResearchOrchestrator(FundamentalAgent(fake_llm))
        results = await orchestrator.run(snapshot)

        self.assertIs(fake_llm.schema, FundamentalOutput)
        self.assertEqual(len(fake_llm.runnable.recorded_messages), 1)
        prompt_text = str(fake_llm.runnable.recorded_messages[0][1].content)
        self.assertIn(snapshot.snapshot_id, prompt_text)
        self.assertIn("INFY", prompt_text)
        self.assertIn("yf-fin-INFY.NS", prompt_text)

        self.assertEqual(len(results), 1)
        result = results[0]
        self.assertEqual(result.role, AgentRole.FUNDAMENTAL)
        self.assertEqual(result.status, AgentStatus.COMPLETE)
        self.assertEqual(result.evidence_snapshot_id, snapshot.snapshot_id)
        self.assertEqual(result.source_references, ("yf-fin-INFY.NS",))

    async def test_abstains_without_calling_llm_when_no_periods_exist(self):
        snapshot = self._sample_snapshot(())
        fake_llm = FakeChatModel(
            FundamentalOutput(
                status="complete",
                findings=[],
                source_references=[],
                assumptions=[],
                missing_evidence=[],
            )
        )

        result = await FundamentalAgent(fake_llm).analyze(snapshot)

        self.assertEqual(result.status, AgentStatus.ABSTAIN)
        self.assertEqual(result.missing_evidence, ("financial_periods",))
        self.assertEqual(len(fake_llm.runnable.recorded_messages), 0)


if __name__ == "__main__":
    unittest.main()