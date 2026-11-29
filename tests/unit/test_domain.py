import unittest
from dataclasses import FrozenInstanceError
from datetime import datetime, timezone

from stock_analysis.app.domain import (
    EvidenceSnapshot,
    Exchange,
    FinancialPeriod,
    SourceReference,
    build_evidence_snapshot,
    calculate_fundamental_metrics,
)


class DomainFundamentalMetricsTests(unittest.TestCase):
    def test_calculates_metrics_from_unordered_periods(self):
        fy25 = FinancialPeriod(
            fiscal_year=2025,
            revenue=1100.0,
            operating_profit=220.0,
            net_income=165.0,
            operating_cash_flow=200.0,
            capex=20.0,
            total_debt=50.0,
            total_equity=1000.0,
        )
        fy24 = FinancialPeriod(fiscal_year=2024, revenue=1000.0)

        # Pass FY25 before FY24 to confirm sorting works.
        metrics = calculate_fundamental_metrics((fy25, fy24))

        self.assertEqual(metrics.latest_fiscal_year, 2025)
        self.assertEqual(metrics.revenue_growth_yoy_pct, 10.0)
        self.assertEqual(metrics.operating_margin_pct, 20.0)
        self.assertEqual(metrics.net_margin_pct, 15.0)
        self.assertEqual(metrics.roe_pct, 16.5)
        self.assertEqual(metrics.fcf_to_net_income_pct, 109.09)
        self.assertEqual(metrics.debt_to_equity, 0.05)
        self.assertEqual(metrics.missing_fields, ())

    def test_keeps_missing_inputs_none_and_records_gaps(self):
        fy25 = FinancialPeriod(fiscal_year=2025, revenue=500.0)

        metrics = calculate_fundamental_metrics((fy25,))

        self.assertIsNone(metrics.revenue_growth_yoy_pct)
        self.assertIsNone(metrics.operating_margin_pct)
        self.assertIn("two_periods_for_yoy_growth", metrics.missing_fields)
        self.assertIn("operating_margin_inputs", metrics.missing_fields)
        self.assertIn("debt_to_equity_inputs", metrics.missing_fields)

    def test_snapshot_is_immutable_and_normalizes_symbol(self):
        source = SourceReference(
            source_id="src-1",
            title="FY25 Financial Summary",
            provider="fixture",
            retrieved_at=datetime.now(timezone.utc),
        )
        snapshot = build_evidence_snapshot(
            symbol=" infy ",
            exchange=Exchange.NSE,
            horizon_years=3,
            periods=(FinancialPeriod(fiscal_year=2025, revenue=100.0),),
            sources=(source,),
        )

        self.assertIsInstance(snapshot, EvidenceSnapshot)
        self.assertEqual(snapshot.symbol, "INFY")
        self.assertTrue(snapshot.snapshot_id.startswith("snap-INFY-"))
        with self.assertRaises(FrozenInstanceError):
            snapshot.symbol = "TCS"  # type: ignore[misc]


if __name__ == "__main__":
    unittest.main()