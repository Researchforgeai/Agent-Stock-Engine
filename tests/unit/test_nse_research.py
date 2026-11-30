import json
import unittest
from datetime import date, timedelta
from statistics import fmean

from stock_analysis.adapters.outbound.mcp import (
    NseMcpResult,
    NseMcpServer,
    NseMcpTool,
    NseMcpToolError,
    NseMarketDataError,
    NseMarketResearchAdapter,
)
from stock_analysis.app.domain import (
    CorporateActionEvent,
    Exchange,
    HistoricalPriceBar,
    MarketEvidenceStatus,
    MarketHistoryEvidence,
)
from stock_analysis.app.ports import (
    MarketDataPort,
    MarketResearchDataPort,
    SymbolLookupPort,
)


def _tool(server: NseMcpServer, name: str, *arguments: str) -> NseMcpTool:
    return NseMcpTool(
        server=server,
        name=name,
        description=None,
        input_schema={
            "type": "object",
            "properties": {
                argument: {
                    "type": "integer"
                    if argument in {"days", "months"}
                    else "string"
                }
                for argument in arguments
            },
            "required": list(arguments),
        },
    )


def _json_result(payload: dict) -> NseMcpResult:
    return NseMcpResult(
        structured_content=None,
        content=({"type": "text", "text": json.dumps(payload)},),
    )


def _scalar_result(value: float) -> NseMcpResult:
    return NseMcpResult(
        structured_content=None,
        content=({"type": "text", "text": str(value)},),
    )


def _technical_history(
    *,
    days: int = 200,
    from_date: date = date(2025, 11, 27),
    actions: tuple[CorporateActionEvent, ...] = (),
) -> MarketHistoryEvidence:
    to_date = date(2026, 11, 27)
    bars = tuple(
        HistoricalPriceBar(
            trading_date=to_date - timedelta(days=days - index - 1),
            open_price=float(index + 100),
            high_price=float(index + 101),
            low_price=float(index + 99),
            close_price=float(index + 100),
            volume=index + 100,
            series="EQ",
        )
        for index in range(days)
    )
    return MarketHistoryEvidence(
        symbol="TCS",
        exchange=Exchange.NSE,
        from_date=from_date,
        to_date=to_date,
        bars=bars,
        corporate_actions=actions,
        history_status=MarketEvidenceStatus.AVAILABLE,
        corporate_actions_status=MarketEvidenceStatus.AVAILABLE,
        sources=(),
    )


def _volume_result(bars: tuple[HistoricalPriceBar, ...]) -> NseMcpResult:
    window = bars[-30:]
    average = fmean(bar.volume for bar in window)
    recent = [
        {
            "date": bar.trading_date.isoformat(),
            "volume": bar.volume,
            "vs_avg_pct": (bar.volume / average - 1) * 100,
            "close": bar.close_price,
            "pct_change": 0.0,
        }
        for bar in window[-5:]
    ]
    return _json_result(
        {
            "symbol": "TCS",
            "days_analysed": 30,
            "avg_volume": average,
            "max_volume": max(bar.volume for bar in window),
            "min_volume": min(bar.volume for bar in window),
            "last_volume": window[-1].volume,
            "last_vs_avg_pct": (window[-1].volume / average - 1) * 100,
            "volume_spike_days": sum(bar.volume > 2 * average for bar in window),
            "recent_5_days": recent,
        }
    )


def _price_bar(trading_date: str, *, close: float = 100.0) -> dict:
    return {
        "symbol": "TCS",
        "series": "EQ",
        "open": close - 1,
        "high": close + 2,
        "low": close - 2,
        "close": close,
        "volume": 1200,
        "date": trading_date,
    }


def _history_page(
    trading_date: str,
    *,
    next_end_date: str | None = None,
    close: float = 100.0,
) -> NseMcpResult:
    payload = {"data": [_price_bar(trading_date, close=close)]}
    if next_end_date is not None:
        payload["next_end_date"] = next_end_date
    return _json_result(payload)


class FakeNseMcpClient:
    def __init__(self, *, tools=None, responses=None):
        self._tools = tools or (
            _tool(NseMcpServer.BHAVCOPY, "search_symbols", "query"),
            _tool(NseMcpServer.BHAVCOPY, "nse_lookup_symbol", "query"),
            _tool(NseMcpServer.CM_MARKET, "cm_get_stock_quote", "symbol"),
            _tool(
                NseMcpServer.BHAVCOPY,
                "get_corporate_actions",
                "symbol",
                "fromDate",
                "toDate",
            ),
            _tool(
                NseMcpServer.BHAVCOPY,
                "get_stock_history",
                "symbol",
                "months",
                "endDate",
            ),
            _tool(
                NseMcpServer.BHAVCOPY,
                "moving_average",
                "symbol",
                "days",
            ),
            _tool(
                NseMcpServer.BHAVCOPY,
                "get_volume_analysis",
                "symbol",
                "days",
            ),
        )
        self._responses = responses or {}
        self.calls = []

    def list_tools(self, server=None):
        if server is None:
            return self._tools
        return tuple(tool for tool in self._tools if tool.server is server)

    async def call_tool(self, server, name, arguments):
        self.calls.append((server, name, arguments))
        response = self._responses.get((server, name))
        if isinstance(response, list):
            if not response:
                raise AssertionError(f"No responses left for {server}/{name}")
            response = response.pop(0)
        if isinstance(response, Exception):
            raise response
        if response is None:
            raise AssertionError(f"Unexpected tool call: {server}/{name}")
        return response


class NseMarketResearchAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def test_adapter_implements_application_ports(self):
        adapter = NseMarketResearchAdapter(FakeNseMcpClient())

        self.assertIsInstance(adapter, MarketDataPort)
        self.assertIsInstance(adapter, MarketResearchDataPort)
        self.assertIsInstance(adapter, SymbolLookupPort)

    async def test_search_symbols_returns_normalized_candidates(self):
        client = FakeNseMcpClient(
            responses={
                (NseMcpServer.BHAVCOPY, "search_symbols"): _json_result(
                    {
                        "count": 2,
                        "query": "TCS",
                        "results": [
                            {
                                "symbol": "TCS",
                                "last_close": 2572.5,
                                "pct_change": -2.57,
                                "last_date": "2026-11-27",
                            },
                            {
                                "symbol": "WSTCSTPAPR",
                                "last_close": 630.85,
                                "pct_change": -3.12,
                                "last_date": "2026-11-27",
                            },
                        ],
                    }
                )
            }
        )
        adapter = NseMarketResearchAdapter(client)

        matches = await adapter.lookup_symbols(" TCS ")

        self.assertEqual([match.symbol for match in matches], ["TCS", "WSTCSTPAPR"])
        self.assertEqual(matches[0].last_close, 2572.5)
        self.assertEqual(matches[0].percent_change, -2.57)
        self.assertEqual(matches[0].as_of_date.isoformat(), "2026-11-27")
        self.assertEqual(
            client.calls,
            [
                (
                    NseMcpServer.BHAVCOPY,
                    "search_symbols",
                    {"query": "TCS"},
                )
            ],
        )

    async def test_empty_search_falls_back_to_lightweight_ticker_lookup(self):
        client = FakeNseMcpClient(
            responses={
                (NseMcpServer.BHAVCOPY, "search_symbols"): _json_result(
                    {"count": 0, "query": "BANK", "results": []}
                ),
                (NseMcpServer.BHAVCOPY, "nse_lookup_symbol"): _json_result(
                    {"count": 2, "query": "BANK", "symbols": ["BANKBARODA", "CANBK"]}
                ),
            }
        )
        adapter = NseMarketResearchAdapter(client)

        matches = await adapter.lookup_symbols("BANK")

        self.assertEqual(
            [match.symbol for match in matches],
            ["BANKBARODA", "CANBK"],
        )
        self.assertEqual(len(client.calls), 2)

    async def test_quote_response_is_normalized_and_timestamp_is_ist(self):
        client = FakeNseMcpClient(
            responses={
                (NseMcpServer.CM_MARKET, "cm_get_stock_quote"): _json_result(
                    {
                        "updatedAt": "2026-11-29T17:46:27.089367854Z",
                        "stock": {
                            "type": "CM",
                            "symbol": "RELIANCE",
                            "series": "EQ",
                            "openPrice": 1393.8,
                            "highPrice": 1398.0,
                            "lowPrice": 1373.1,
                            "preClosePrice": 1396.2,
                            "lastTradedPrice": 1382.6,
                            "change": -13.6,
                            "perChange": -0.97,
                            "volume": 12173225,
                            "fiftyTwoWeekHigh": 1611.8,
                            "fiftyTwoWeekLow": 1152.2,
                            "latestTimestamp": "2026-11-27 16:00:28",
                        },
                    }
                )
            }
        )
        adapter = NseMarketResearchAdapter(client)

        snapshot = await adapter.fetch_market_snapshot("reliance", Exchange.NSE)

        self.assertEqual(snapshot.symbol, "RELIANCE")
        self.assertEqual(snapshot.last_price, 1382.6)
        self.assertEqual(snapshot.change_percent, -0.97)
        self.assertEqual(snapshot.volume, 12173225)
        self.assertEqual(snapshot.fifty_two_week_low, 1152.2)
        self.assertEqual(snapshot.latest_timestamp.utcoffset().total_seconds(), 19800)
        self.assertEqual(snapshot.latest_timestamp.hour, 16)
        self.assertEqual(snapshot.sources[0].provider, "nse-mcp")

    async def test_history_fetches_actions_first_then_follows_three_month_chunks(self):
        client = FakeNseMcpClient(
            responses={
                (NseMcpServer.BHAVCOPY, "get_corporate_actions"): _json_result(
                    {
                        "symbol": "TCS",
                        "from": "2025-11-29",
                        "to": "2026-11-29",
                        "count": 1,
                        "actions": [
                            {
                                "exDate": "2026-07-01",
                                "actionType": "BONUS",
                                "purpose": "1:1 Bonus",
                                "adjustmentFactor": 0.5,
                            }
                        ],
                    }
                ),
                (NseMcpServer.BHAVCOPY, "get_stock_history"): [
                    _history_page("2026-11-27", next_end_date="2026-08-28", close=104),
                    _history_page("2026-08-28", next_end_date="2026-05-28", close=103),
                    _history_page("2026-05-28", next_end_date="2026-02-27", close=102),
                    _history_page("2026-02-27", close=101),
                ],
            }
        )
        adapter = NseMarketResearchAdapter(client)

        evidence = await adapter.fetch_market_history(
            "tcs",
            Exchange.NSE,
            months=12,
            end_date=date(2026, 11, 29),
        )

        self.assertEqual(evidence.from_date, date(2025, 11, 29))
        self.assertEqual(evidence.history_status, MarketEvidenceStatus.AVAILABLE)
        self.assertEqual(
            evidence.corporate_actions_status,
            MarketEvidenceStatus.AVAILABLE,
        )
        self.assertEqual(len(evidence.bars), 4)
        self.assertEqual(
            [bar.trading_date.isoformat() for bar in evidence.bars],
            ["2026-02-27", "2026-05-28", "2026-08-28", "2026-11-27"],
        )
        self.assertEqual(evidence.bars[-1].close_price, 104.0)
        self.assertEqual(evidence.bars[-1].volume, 1200)
        self.assertEqual(len(evidence.corporate_actions), 1)
        self.assertEqual(evidence.corporate_actions[0].adjustment_factor, 0.5)
        self.assertEqual(
            [call[1] for call in client.calls],
            [
                "get_corporate_actions",
                "get_stock_history",
                "get_stock_history",
                "get_stock_history",
                "get_stock_history",
            ],
        )
        self.assertEqual(
            [call[2]["months"] for call in client.calls[1:]],
            [3, 3, 3, 3],
        )

    async def test_fetches_and_cross_checks_technical_evidence(self):
        history = _technical_history()
        client = FakeNseMcpClient(
            responses={
                (NseMcpServer.BHAVCOPY, "moving_average"): [
                    _scalar_result(fmean(bar.close_price for bar in history.bars[-days:]))
                    for days in (20, 50, 100, 200)
                ],
                (NseMcpServer.BHAVCOPY, "get_volume_analysis"): [
                    _volume_result(history.bars)
                ],
            }
        )

        evidence = await NseMarketResearchAdapter(
            client
        ).fetch_technical_evidence("tcs", Exchange.NSE, history=history)

        self.assertEqual(
            [metric.days for metric in evidence.moving_averages],
            [20, 50, 100, 200],
        )
        self.assertTrue(
            all(metric.status is MarketEvidenceStatus.AVAILABLE for metric in evidence.moving_averages)
        )
        self.assertEqual(
            [metric.value for metric in evidence.moving_averages],
            [
                fmean(bar.close_price for bar in history.bars[-days:])
                for days in (20, 50, 100, 200)
            ],
        )
        self.assertEqual(evidence.volume_analysis.status, MarketEvidenceStatus.AVAILABLE)
        self.assertEqual(evidence.volume_analysis.days_analysed, 30)
        self.assertEqual(evidence.volume_analysis.last_volume, history.bars[-1].volume)
        self.assertEqual(evidence.volume_analysis.as_of_date, history.bars[-1].trading_date)
        self.assertEqual(
            [call[1] for call in client.calls],
            ["moving_average"] * 4 + ["get_volume_analysis"],
        )

    async def test_marks_split_bonus_overlap_and_short_history_as_partial(self):
        action = CorporateActionEvent(
            ex_date=date(2026, 11, 10),
            action_type="BONUS",
            purpose="1:1 Bonus",
            adjustment_factor=0.5,
        )
        history = _technical_history(days=30, from_date=date(2026, 8, 27), actions=(action,))
        client = FakeNseMcpClient(
            responses={
                (NseMcpServer.BHAVCOPY, "get_corporate_actions"): _json_result(
                    {"symbol": "TCS", "actions": []}
                ),
                (NseMcpServer.BHAVCOPY, "moving_average"): [
                    _scalar_result(100.0) for _ in (20, 50, 100, 200)
                ],
                (NseMcpServer.BHAVCOPY, "get_volume_analysis"): [
                    _volume_result(history.bars)
                ],
            }
        )

        evidence = await NseMarketResearchAdapter(
            client
        ).fetch_technical_evidence("TCS", Exchange.NSE, history=history)

        self.assertEqual(evidence.corporate_actions_status, MarketEvidenceStatus.AVAILABLE)
        self.assertEqual(evidence.corporate_actions_from_date, date(2025, 11, 27))
        self.assertEqual(evidence.moving_averages[0].status, MarketEvidenceStatus.PARTIAL)
        self.assertTrue(
            any(
                "bonus event" in warning.lower()
                for warning in evidence.moving_averages[0].warnings
            )
        )
        self.assertEqual(evidence.moving_averages[-1].status, MarketEvidenceStatus.PARTIAL)
        self.assertEqual(evidence.volume_analysis.status, MarketEvidenceStatus.PARTIAL)
        action_call = client.calls[0]
        self.assertEqual(action_call[1], "get_corporate_actions")
        self.assertEqual(action_call[2]["fromDate"], "2025-11-27")
        self.assertEqual(action_call[2]["toDate"], "2026-08-26")

    async def test_malformed_volume_does_not_discard_moving_averages(self):
        history = _technical_history()
        client = FakeNseMcpClient(
            responses={
                (NseMcpServer.BHAVCOPY, "moving_average"): [
                    _scalar_result(fmean(bar.close_price for bar in history.bars[-days:]))
                    for days in (20, 50, 100, 200)
                ],
                (NseMcpServer.BHAVCOPY, "get_volume_analysis"): [
                    _json_result({"symbol": "TCS", "days_analysed": 30})
                ],
            }
        )

        evidence = await NseMarketResearchAdapter(
            client
        ).fetch_technical_evidence("TCS", Exchange.NSE, history=history)

        self.assertTrue(
            all(metric.status is MarketEvidenceStatus.AVAILABLE for metric in evidence.moving_averages)
        )
        self.assertEqual(
            evidence.volume_analysis.status, MarketEvidenceStatus.UNAVAILABLE
        )
        self.assertTrue(
            any("avg_volume" in warning for warning in evidence.volume_analysis.warnings)
        )

    async def test_missing_technical_tools_are_optional_and_reported(self):
        tools = tuple(
            tool
            for tool in FakeNseMcpClient().list_tools()
            if tool.name not in {"moving_average", "get_volume_analysis"}
        )
        client = FakeNseMcpClient(
            tools=tools,
            responses={
                (NseMcpServer.BHAVCOPY, "get_corporate_actions"): _json_result(
                    {"symbol": "TCS", "actions": []}
                ),
                (NseMcpServer.BHAVCOPY, "get_stock_history"): [
                    _history_page("2026-11-27", next_end_date="2026-08-27"),
                    _history_page("2026-08-27", next_end_date="2026-05-27"),
                    _history_page("2026-05-27", next_end_date="2026-02-27"),
                    _history_page("2026-02-27"),
                ],
            },
        )
        adapter = NseMarketResearchAdapter(client)
        history = await adapter.fetch_market_history(
            "TCS", Exchange.NSE, months=12, end_date=date(2026, 11, 29)
        )

        evidence = await adapter.fetch_technical_evidence(
            "TCS", Exchange.NSE, history=history
        )

        self.assertEqual(history.history_status, MarketEvidenceStatus.AVAILABLE)
        self.assertTrue(
            all(metric.status is MarketEvidenceStatus.UNAVAILABLE for metric in evidence.moving_averages)
        )
        self.assertEqual(
            evidence.volume_analysis.status, MarketEvidenceStatus.UNAVAILABLE
        )
        self.assertTrue(evidence.moving_averages[0].warnings)
        self.assertTrue(evidence.volume_analysis.warnings)

    async def test_distinguishes_empty_actions_from_failed_lookup(self):
        empty_actions_client = FakeNseMcpClient(
            responses={
                (NseMcpServer.BHAVCOPY, "get_corporate_actions"): _json_result(
                    {"symbol": "TCS", "actions": []}
                ),
                (NseMcpServer.BHAVCOPY, "get_stock_history"): [
                    _history_page("2026-11-27")
                ],
            }
        )
        failed_actions_client = FakeNseMcpClient(
            responses={
                (NseMcpServer.BHAVCOPY, "get_corporate_actions"): _json_result(
                    {"error": "NSE corporate action service unavailable"}
                ),
                (NseMcpServer.BHAVCOPY, "get_stock_history"): [
                    _history_page("2026-11-27")
                ],
            }
        )

        empty_result = await NseMarketResearchAdapter(
            empty_actions_client
        ).fetch_market_history(
            "TCS", Exchange.NSE, months=3, end_date=date(2026, 11, 29)
        )
        failed_result = await NseMarketResearchAdapter(
            failed_actions_client
        ).fetch_market_history(
            "TCS", Exchange.NSE, months=3, end_date=date(2026, 11, 29)
        )

        self.assertEqual(
            empty_result.corporate_actions_status,
            MarketEvidenceStatus.AVAILABLE,
        )
        self.assertEqual(empty_result.corporate_actions, ())
        self.assertEqual(
            failed_result.corporate_actions_status,
            MarketEvidenceStatus.UNAVAILABLE,
        )
        self.assertEqual(failed_result.corporate_actions, ())
        self.assertTrue(failed_result.warnings)
        self.assertEqual(failed_result.history_status, MarketEvidenceStatus.AVAILABLE)

    async def test_marks_history_partial_when_pagination_ends_early(self):
        client = FakeNseMcpClient(
            responses={
                (NseMcpServer.BHAVCOPY, "get_corporate_actions"): _json_result(
                    {"symbol": "TCS", "actions": []}
                ),
                (NseMcpServer.BHAVCOPY, "get_stock_history"): [
                    _history_page("2026-11-27")
                ],
            }
        )
        adapter = NseMarketResearchAdapter(client)

        evidence = await adapter.fetch_market_history(
            "TCS", Exchange.NSE, months=6, end_date=date(2026, 11, 29)
        )

        self.assertEqual(evidence.history_status, MarketEvidenceStatus.PARTIAL)
        self.assertEqual(len(evidence.bars), 1)
        self.assertTrue(any("pagination ended" in warning for warning in evidence.warnings))

    async def test_rejects_non_advancing_history_cursor(self):
        client = FakeNseMcpClient(
            responses={
                (NseMcpServer.BHAVCOPY, "get_corporate_actions"): _json_result(
                    {"symbol": "TCS", "actions": []}
                ),
                (NseMcpServer.BHAVCOPY, "get_stock_history"): [
                    _history_page("2026-11-27", next_end_date="2026-11-29")
                ],
            }
        )

        with self.assertRaisesRegex(NseMarketDataError, "did not advance"):
            await NseMarketResearchAdapter(client).fetch_market_history(
                "TCS", Exchange.NSE, months=6, end_date=date(2026, 11, 29)
            )

    async def test_deduplicates_identical_bars_at_chunk_boundaries(self):
        overlapping_page = _json_result(
            {
                "data": [
                    _price_bar("2026-11-27"),
                    _price_bar("2026-08-28", close=99),
                ]
            }
        )
        client = FakeNseMcpClient(
            responses={
                (NseMcpServer.BHAVCOPY, "get_corporate_actions"): _json_result(
                    {"symbol": "TCS", "actions": []}
                ),
                (NseMcpServer.BHAVCOPY, "get_stock_history"): [
                    _history_page("2026-11-27", next_end_date="2026-08-28"),
                    overlapping_page,
                ],
            }
        )

        evidence = await NseMarketResearchAdapter(client).fetch_market_history(
            "TCS", Exchange.NSE, months=6, end_date=date(2026, 11, 29)
        )

        self.assertEqual(len(evidence.bars), 2)

    async def test_corporate_action_tool_failure_is_reported_but_history_is_retained(self):
        client = FakeNseMcpClient(
            responses={
                (NseMcpServer.BHAVCOPY, "get_corporate_actions"): NseMcpToolError(
                    "NSE corporate action server unavailable"
                ),
                (NseMcpServer.BHAVCOPY, "get_stock_history"): [
                    _history_page("2026-11-27")
                ],
            }
        )

        evidence = await NseMarketResearchAdapter(client).fetch_market_history(
            "TCS", Exchange.NSE, months=3, end_date=date(2026, 11, 29)
        )

        self.assertEqual(
            evidence.corporate_actions_status,
            MarketEvidenceStatus.UNAVAILABLE,
        )
        self.assertEqual(evidence.history_status, MarketEvidenceStatus.AVAILABLE)
        self.assertEqual(len(evidence.bars), 1)
        self.assertIn("get_corporate_actions", client.calls[0][1])

    async def test_corporate_action_warning_marks_coverage_partial(self):
        client = FakeNseMcpClient(
            responses={
                (NseMcpServer.BHAVCOPY, "get_corporate_actions"): _json_result(
                    {
                        "symbol": "TCS",
                        "actions": [],
                        "warning": "Some older events could not be verified",
                    }
                ),
                (NseMcpServer.BHAVCOPY, "get_stock_history"): [
                    _history_page("2026-11-27")
                ],
            }
        )

        evidence = await NseMarketResearchAdapter(client).fetch_market_history(
            "TCS", Exchange.NSE, months=3, end_date=date(2026, 11, 29)
        )

        self.assertEqual(
            evidence.corporate_actions_status,
            MarketEvidenceStatus.PARTIAL,
        )
        self.assertTrue(any("coverage is incomplete" in warning for warning in evidence.warnings))

    async def test_history_tool_failure_preserves_completed_chunks_as_partial(self):
        client = FakeNseMcpClient(
            responses={
                (NseMcpServer.BHAVCOPY, "get_corporate_actions"): _json_result(
                    {"symbol": "TCS", "actions": []}
                ),
                (NseMcpServer.BHAVCOPY, "get_stock_history"): [
                    _history_page("2026-11-27", next_end_date="2026-08-28"),
                    NseMcpToolError("history server unavailable"),
                ],
            }
        )

        evidence = await NseMarketResearchAdapter(client).fetch_market_history(
            "TCS", Exchange.NSE, months=6, end_date=date(2026, 11, 29)
        )

        self.assertEqual(evidence.history_status, MarketEvidenceStatus.PARTIAL)
        self.assertEqual(len(evidence.bars), 1)
        self.assertTrue(any("retrieval failed" in warning for warning in evidence.warnings))

    async def test_rejects_inconsistent_ohlc_data(self):
        invalid_bar = _price_bar("2026-11-27")
        invalid_bar["high"] = 99
        client = FakeNseMcpClient(
            responses={
                (NseMcpServer.BHAVCOPY, "get_corporate_actions"): _json_result(
                    {"symbol": "TCS", "actions": []}
                ),
                (NseMcpServer.BHAVCOPY, "get_stock_history"): [
                    _json_result({"data": [invalid_bar]})
                ],
            }
        )

        with self.assertRaisesRegex(NseMarketDataError, "inconsistent OHLC"):
            await NseMarketResearchAdapter(client).fetch_market_history(
                "TCS", Exchange.NSE, months=3, end_date=date(2026, 11, 29)
            )

    async def test_quote_rejects_mismatched_response_symbol(self):
        client = FakeNseMcpClient(
            responses={
                (NseMcpServer.CM_MARKET, "cm_get_stock_quote"): _json_result(
                    {"stock": {"symbol": "TCS", "lastTradedPrice": 100.0}}
                )
            }
        )
        adapter = NseMarketResearchAdapter(client)

        with self.assertRaisesRegex(NseMarketDataError, "different or missing symbol"):
            await adapter.fetch_market_snapshot("INFY", Exchange.NSE)

    async def test_rejects_malformed_tool_payload(self):
        client = FakeNseMcpClient(
            responses={
                (NseMcpServer.BHAVCOPY, "search_symbols"): NseMcpResult(
                    structured_content=None,
                    content=({"type": "text", "text": "not-json"},),
                )
            }
        )
        adapter = NseMarketResearchAdapter(client)

        with self.assertRaisesRegex(NseMarketDataError, "invalid JSON"):
            await adapter.lookup_symbols("INFY")

    async def test_fails_fast_if_advertised_input_contract_changes(self):
        tools = (
            _tool(NseMcpServer.BHAVCOPY, "search_symbols", "query"),
            _tool(NseMcpServer.BHAVCOPY, "nse_lookup_symbol", "query"),
            NseMcpTool(
                server=NseMcpServer.CM_MARKET,
                name="cm_get_stock_quote",
                description=None,
                input_schema={
                    "type": "object",
                    "properties": {"ticker": {"type": "string"}},
                    "required": ["ticker"],
                },
            ),
        )

        with self.assertRaisesRegex(NseMarketDataError, "incompatible input schema"):
            NseMarketResearchAdapter(FakeNseMcpClient(tools=tools))

    async def test_fails_clearly_if_advertised_schema_is_malformed(self):
        tools = (
            NseMcpTool(
                server=NseMcpServer.BHAVCOPY,
                name="search_symbols",
                description=None,
                input_schema=None,
            ),
            _tool(NseMcpServer.BHAVCOPY, "nse_lookup_symbol", "query"),
            _tool(NseMcpServer.CM_MARKET, "cm_get_stock_quote", "symbol"),
        )

        with self.assertRaisesRegex(NseMarketDataError, "incompatible input schema"):
            NseMarketResearchAdapter(FakeNseMcpClient(tools=tools))

    async def test_missing_history_tools_do_not_disable_symbol_lookup(self):
        tools = (
            _tool(NseMcpServer.BHAVCOPY, "search_symbols", "query"),
            _tool(NseMcpServer.BHAVCOPY, "nse_lookup_symbol", "query"),
            _tool(NseMcpServer.CM_MARKET, "cm_get_stock_quote", "symbol"),
        )
        client = FakeNseMcpClient(
            tools=tools,
            responses={
                (NseMcpServer.BHAVCOPY, "search_symbols"): _json_result(
                    {"results": [{"symbol": "TCS"}]}
                )
            },
        )
        adapter = NseMarketResearchAdapter(client)

        matches = await adapter.lookup_symbols("TCS")

        self.assertEqual(matches[0].symbol, "TCS")
        with self.assertRaisesRegex(NseMarketDataError, "get_corporate_actions"):
            await adapter.fetch_market_history(
                "TCS", Exchange.NSE, months=3, end_date=date(2026, 11, 29)
            )

    async def test_rejects_bse_quote_requests(self):
        adapter = NseMarketResearchAdapter(FakeNseMcpClient())

        with self.assertRaisesRegex(ValueError, "only the NSE exchange"):
            await adapter.fetch_market_snapshot("INFY", Exchange.BSE)


if __name__ == "__main__":
    unittest.main()
