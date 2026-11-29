import unittest
from datetime import datetime, timezone

from stock_analysis.app.domain import (
    AgentResult,
    AgentRole,
    AgentStatus,
    EvidenceSnapshot,
    Exchange,
    FinancialPeriod,
    SourceReference,
)
from stock_analysis.app.ports import (
    FinancialDataPort,
    FinancialStatementsBatch,
    MarketDataPort,
    MarketQuoteSnapshot,
    ResearchWorkflowPort,
    SymbolLookupPort,
    SymbolMatch,
)


class FakeFinancialAdapter:
    async def fetch_financials(
        self, symbol: str, exchange: Exchange
    ) -> FinancialStatementsBatch:
        source = SourceReference(
            source_id="src-fin",
            title=f"{symbol} Statements",
            provider="fake",
            retrieved_at=datetime.now(timezone.utc),
        )
        return FinancialStatementsBatch(
            periods=(FinancialPeriod(fiscal_year=2025, revenue=1000.0),),
            sources=(source,),
        )


class FakeMarketAdapter:
    async def fetch_market_snapshot(
        self, symbol: str, exchange: Exchange
    ) -> MarketQuoteSnapshot:
        return MarketQuoteSnapshot(
            symbol=symbol,
            exchange=exchange,
            last_price=1500.0,
            currency="INR",
            sources=(),
        )


class FakeSymbolLookup:
    async def lookup_symbols(self, query: str) -> tuple[SymbolMatch, ...]:
        return (SymbolMatch(symbol=query.strip().upper()),)


class FakeWorkflowRunner:
    async def run(self, snapshot: EvidenceSnapshot) -> tuple[AgentResult, ...]:
        return (
            AgentResult(
                role=AgentRole.FUNDAMENTAL,
                status=AgentStatus.COMPLETE,
                evidence_snapshot_id=snapshot.snapshot_id,
                findings=("Sample finding",),
                source_references=("src-fin",),
                assumptions=("Stable margins",),
                missing_evidence=(),
            ),
        )


class OutboundPortsContractTests(unittest.TestCase):
    def test_structural_typing_matches_ports_without_inheritance(self):
        self.assertIsInstance(FakeFinancialAdapter(), FinancialDataPort)
        self.assertIsInstance(FakeMarketAdapter(), MarketDataPort)
        self.assertIsInstance(FakeSymbolLookup(), SymbolLookupPort)
        self.assertIsInstance(FakeWorkflowRunner(), ResearchWorkflowPort)


if __name__ == "__main__":
    unittest.main()