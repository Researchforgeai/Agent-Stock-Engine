import unittest
from datetime import date, datetime, timezone

from stock_analysis.app import (
    AnalyzeStockCommand,
    AnalyzeStockUseCase,
    MarketResearchError,
)
from stock_analysis.app.domain import (
    AgentResult,
    AgentRole,
    AgentStatus,
    CorporateActionEvent,
    EvidenceSnapshot,
    Exchange,
    FinancialPeriod,
    MarketEvidenceStatus,
    MarketHistoryEvidence,
    MarketTechnicalEvidence,
    PublicationStatus,
    SourceReference,
    VolumeAnalysisEvidence,
)
from stock_analysis.app.ports import (
    FinancialStatementsBatch,
    MarketQuoteSnapshot,
    SymbolMatch,
)


class StubFinancialData:
    def __init__(self, periods: tuple[FinancialPeriod, ...]) -> None:
        self._periods = periods

    async def fetch_financials(
        self, symbol: str, exchange: Exchange
    ) -> FinancialStatementsBatch:
        source = SourceReference(
            source_id=f"stub-fin-{symbol}",
            title=f"{symbol} Financials",
            provider="stub",
            retrieved_at=datetime.now(timezone.utc),
        )
        return FinancialStatementsBatch(periods=self._periods, sources=(source,))


class StubMarketData:
    def __init__(self, last_price: float | None) -> None:
        self._last_price = last_price

    async def fetch_market_snapshot(
        self, symbol: str, exchange: Exchange
    ) -> MarketQuoteSnapshot:
        source = SourceReference(
            source_id=f"stub-mkt-{symbol}",
            title=f"{symbol} Quote",
            provider="stub",
            retrieved_at=datetime.now(timezone.utc),
        )
        return MarketQuoteSnapshot(
            symbol=symbol,
            exchange=exchange,
            last_price=self._last_price,
            currency="INR",
            sources=(source,),
        )


class StubSymbolLookup:
    def __init__(self, matches: tuple[SymbolMatch, ...] | None = None) -> None:
        self._matches = matches
        self.queries: list[str] = []

    async def lookup_symbols(self, query: str) -> tuple[SymbolMatch, ...]:
        self.queries.append(query)
        if self._matches is not None:
            return self._matches
        return (SymbolMatch(symbol=query.strip().upper()),)


class StubMarketResearch:
    def __init__(
        self,
        evidence: MarketHistoryEvidence | None = None,
        error: str | None = None,
        technical_error: str | None = None,
    ) -> None:
        self.evidence = evidence
        self.error = error
        self.technical_error = technical_error
        self.calls: list[tuple[str, Exchange, int, date]] = []

    async def fetch_market_history(
        self,
        symbol: str,
        exchange: Exchange,
        *,
        months: int,
        end_date: date,
    ) -> MarketHistoryEvidence:
        self.calls.append((symbol, exchange, months, end_date))
        if self.error is not None:
            raise MarketResearchError(self.error)
        assert self.evidence is not None
        return self.evidence

    async def fetch_technical_evidence(
        self,
        symbol: str,
        exchange: Exchange,
        *,
        history: MarketHistoryEvidence,
    ) -> MarketTechnicalEvidence:
        if self.technical_error is not None:
            raise MarketResearchError(self.technical_error)
        return MarketTechnicalEvidence(
            symbol=symbol,
            exchange=exchange,
            moving_averages=(),
            volume_analysis=VolumeAnalysisEvidence(
                requested_days=30,
                days_analysed=None,
                average_volume=None,
                maximum_volume=None,
                minimum_volume=None,
                last_volume=None,
                last_vs_average_percent=None,
                volume_spike_days=None,
                recent_days=(),
                as_of_date=None,
                status=MarketEvidenceStatus.UNAVAILABLE,
                warnings=("not configured in test",),
            ),
            corporate_actions_from_date=history.from_date,
            corporate_actions_status=history.corporate_actions_status,
            corporate_actions=history.corporate_actions,
            sources=(),
        )


class StubWorkflow:
    def __init__(self, status: AgentStatus, missing_evidence: tuple[str, ...] = ()) -> None:
        self._status = status
        self._missing_evidence = missing_evidence
        self.received_snapshot: EvidenceSnapshot | None = None

    async def run(self, snapshot: EvidenceSnapshot) -> tuple[AgentResult, ...]:
        self.received_snapshot = snapshot
        return (
            AgentResult(
                role=AgentRole.FUNDAMENTAL,
                status=self._status,
                evidence_snapshot_id=snapshot.snapshot_id,
                findings=("Healthy cash generation.",) if snapshot.periods else (),
                source_references=(f"stub-fin-{snapshot.symbol}",) if snapshot.periods else (),
                assumptions=("Steady margins.",) if snapshot.periods else (),
                missing_evidence=self._missing_evidence,
            ),
        )


class AnalyzeStockUseCaseTests(unittest.IsolatedAsyncioTestCase):
    def _complete_periods(self) -> tuple[FinancialPeriod, ...]:
        return (
            FinancialPeriod(fiscal_year=2024, revenue=1000.0),
            FinancialPeriod(
                fiscal_year=2025,
                revenue=1150.0,
                operating_profit=230.0,
                net_income=175.0,
                operating_cash_flow=210.0,
                capex=25.0,
                total_debt=40.0,
                total_equity=1000.0,
            ),
        )

    def test_command_rejects_out_of_range_market_period(self):
        with self.assertRaisesRegex(ValueError, "market_period_months"):
            AnalyzeStockCommand(symbol="INFY", market_period_months=25)

        with self.assertRaisesRegex(ValueError, "market_period_months"):
            AnalyzeStockCommand(symbol="INFY", market_period_months=True)

    async def test_publishes_when_metrics_price_and_agent_are_complete(self):
        workflow = StubWorkflow(status=AgentStatus.COMPLETE)
        use_case = AnalyzeStockUseCase(
            financial_data=StubFinancialData(self._complete_periods()),
            market_data=StubMarketData(last_price=1820.0),
            research_workflow=workflow,
            symbol_lookup=StubSymbolLookup(),
        )

        response = await use_case.execute(AnalyzeStockCommand(symbol=" infy "))

        self.assertEqual(response.snapshot.symbol, "INFY")
        self.assertEqual(response.snapshot.metrics.revenue_growth_yoy_pct, 15.0)
        self.assertEqual(response.publication_status, PublicationStatus.PUBLISH)
        self.assertIs(workflow.received_snapshot, response.snapshot)

    async def test_qualifies_when_price_or_evidence_is_incomplete(self):
        workflow = StubWorkflow(
            status=AgentStatus.PARTIAL,
            missing_evidence=("Segment revenue split",),
        )
        use_case = AnalyzeStockUseCase(
            financial_data=StubFinancialData(self._complete_periods()),
            market_data=StubMarketData(last_price=None),
            research_workflow=workflow,
            symbol_lookup=StubSymbolLookup(),
        )

        response = await use_case.execute(AnalyzeStockCommand(symbol="INFY"))

        self.assertEqual(response.publication_status, PublicationStatus.QUALIFIED)
        self.assertTrue(
            any("market price" in reason.lower() for reason in response.publication_reasons)
        )

    async def test_abstains_when_no_financial_periods_exist(self):
        workflow = StubWorkflow(status=AgentStatus.ABSTAIN)
        use_case = AnalyzeStockUseCase(
            financial_data=StubFinancialData(periods=()),
            market_data=StubMarketData(last_price=1820.0),
            research_workflow=workflow,
            symbol_lookup=StubSymbolLookup(),
        )

        response = await use_case.execute(AnalyzeStockCommand(symbol="INFY"))

        self.assertEqual(response.publication_status, PublicationStatus.ABSTAIN)
        self.assertTrue(
            any("No financial periods" in reason for reason in response.publication_reasons)
        )

    async def test_prefers_exact_symbol_match_over_partial_candidates(self):
        workflow = StubWorkflow(status=AgentStatus.COMPLETE)
        use_case = AnalyzeStockUseCase(
            financial_data=StubFinancialData(self._complete_periods()),
            market_data=StubMarketData(last_price=1820.0),
            research_workflow=workflow,
            symbol_lookup=StubSymbolLookup(
                (
                    SymbolMatch(symbol="TCS"),
                    SymbolMatch(symbol="WSTCSTPAPR"),
                )
            ),
        )

        response = await use_case.execute(AnalyzeStockCommand(symbol="TCS"))

        self.assertEqual(response.snapshot.symbol, "TCS")

    async def test_raises_for_ambiguous_symbol_query(self):
        use_case = AnalyzeStockUseCase(
            financial_data=StubFinancialData(self._complete_periods()),
            market_data=StubMarketData(last_price=1820.0),
            research_workflow=StubWorkflow(status=AgentStatus.COMPLETE),
            symbol_lookup=StubSymbolLookup(
                (SymbolMatch(symbol="TATASTEEL"), SymbolMatch(symbol="TATAMOTORS"))
            ),
        )

        with self.assertRaisesRegex(LookupError, "multiple NSE symbols"):
            await use_case.execute(AnalyzeStockCommand(symbol="TATA"))

    async def test_raises_when_symbol_is_not_found(self):
        use_case = AnalyzeStockUseCase(
            financial_data=StubFinancialData(self._complete_periods()),
            market_data=StubMarketData(last_price=1820.0),
            research_workflow=StubWorkflow(status=AgentStatus.COMPLETE),
            symbol_lookup=StubSymbolLookup(()),
        )

        with self.assertRaisesRegex(LookupError, "No NSE symbol matched"):
            await use_case.execute(AnalyzeStockCommand(symbol="NO-SUCH-SYMBOL"))

    async def test_bse_request_does_not_use_nse_symbol_lookup(self):
        lookup = StubSymbolLookup(())
        market_research = StubMarketResearch(error="must not be called for BSE")
        use_case = AnalyzeStockUseCase(
            financial_data=StubFinancialData(self._complete_periods()),
            market_data=StubMarketData(last_price=1820.0),
            research_workflow=StubWorkflow(status=AgentStatus.COMPLETE),
            symbol_lookup=lookup,
            market_research=market_research,
        )

        response = await use_case.execute(
            AnalyzeStockCommand(symbol="INFY", exchange=Exchange.BSE)
        )

        self.assertEqual(response.snapshot.exchange, Exchange.BSE)
        self.assertEqual(lookup.queries, [])
        self.assertEqual(market_research.calls, [])

    async def test_includes_market_history_for_nse_requests(self):
        evidence = MarketHistoryEvidence(
            symbol="INFY",
            exchange=Exchange.NSE,
            from_date=date(2025, 11, 29),
            to_date=date(2026, 11, 29),
            bars=(),
            corporate_actions=(
                CorporateActionEvent(
                    ex_date=date(2026, 5, 1),
                    action_type="DIVIDEND",
                    purpose="Dividend",
                    adjustment_factor=1.0,
                ),
            ),
            history_status=MarketEvidenceStatus.AVAILABLE,
            corporate_actions_status=MarketEvidenceStatus.AVAILABLE,
            sources=(),
        )
        market_research = StubMarketResearch(evidence=evidence)
        use_case = AnalyzeStockUseCase(
            financial_data=StubFinancialData(self._complete_periods()),
            market_data=StubMarketData(last_price=1820.0),
            research_workflow=StubWorkflow(status=AgentStatus.COMPLETE),
            symbol_lookup=StubSymbolLookup(),
            market_research=market_research,
        )

        response = await use_case.execute(
            AnalyzeStockCommand(symbol="infy", market_period_months=6)
        )

        self.assertIs(response.market_history, evidence)
        self.assertIsNone(response.market_history_error)
        self.assertIsNotNone(response.market_technical_evidence)
        self.assertIsNone(response.market_technical_error)
        self.assertEqual(market_research.calls[0][:3], ("INFY", Exchange.NSE, 6))

    async def test_technical_failure_is_reported_without_discarding_history_or_analysis(self):
        evidence = MarketHistoryEvidence(
            symbol="INFY",
            exchange=Exchange.NSE,
            from_date=date(2025, 11, 29),
            to_date=date(2026, 11, 29),
            bars=(),
            corporate_actions=(),
            history_status=MarketEvidenceStatus.AVAILABLE,
            corporate_actions_status=MarketEvidenceStatus.AVAILABLE,
            sources=(),
        )
        market_research = StubMarketResearch(
            evidence=evidence, technical_error="volume response was invalid"
        )
        use_case = AnalyzeStockUseCase(
            financial_data=StubFinancialData(self._complete_periods()),
            market_data=StubMarketData(last_price=1820.0),
            research_workflow=StubWorkflow(status=AgentStatus.COMPLETE),
            symbol_lookup=StubSymbolLookup(),
            market_research=market_research,
        )

        response = await use_case.execute(AnalyzeStockCommand(symbol="INFY"))

        self.assertIs(response.market_history, evidence)
        self.assertIsNone(response.market_technical_evidence)
        self.assertEqual(
            response.market_technical_error, "volume response was invalid"
        )
        self.assertEqual(response.market_quote.last_price, 1820.0)
        self.assertEqual(response.snapshot.periods, self._complete_periods())

    async def test_market_history_failure_is_reported_without_discarding_analysis(self):
        use_case = AnalyzeStockUseCase(
            financial_data=StubFinancialData(self._complete_periods()),
            market_data=StubMarketData(last_price=1820.0),
            research_workflow=StubWorkflow(status=AgentStatus.COMPLETE),
            symbol_lookup=StubSymbolLookup(),
            market_research=StubMarketResearch(error="history payload was invalid"),
        )

        response = await use_case.execute(AnalyzeStockCommand(symbol="INFY"))

        self.assertIsNone(response.market_history)
        self.assertEqual(response.market_history_error, "history payload was invalid")
        self.assertEqual(response.market_quote.last_price, 1820.0)
        self.assertEqual(response.snapshot.periods, self._complete_periods())


if __name__ == "__main__":
    unittest.main()