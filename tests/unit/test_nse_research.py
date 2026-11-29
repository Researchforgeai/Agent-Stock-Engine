import json
import unittest

from stock_analysis.adapters.outbound.mcp import (
    NseMcpResult,
    NseMcpServer,
    NseMcpTool,
    NseMarketDataError,
    NseMarketResearchAdapter,
)
from stock_analysis.app.domain import Exchange
from stock_analysis.app.ports import MarketDataPort, SymbolLookupPort


def _tool(server: NseMcpServer, name: str, argument: str) -> NseMcpTool:
    return NseMcpTool(
        server=server,
        name=name,
        description=None,
        input_schema={
            "type": "object",
            "properties": {argument: {"type": "string"}},
            "required": [argument],
        },
    )


def _json_result(payload: dict) -> NseMcpResult:
    return NseMcpResult(
        structured_content=None,
        content=({"type": "text", "text": json.dumps(payload)},),
    )


class FakeNseMcpClient:
    def __init__(self, *, tools=None, responses=None):
        self._tools = tools or (
            _tool(NseMcpServer.BHAVCOPY, "search_symbols", "query"),
            _tool(NseMcpServer.BHAVCOPY, "nse_lookup_symbol", "query"),
            _tool(NseMcpServer.CM_MARKET, "cm_get_stock_quote", "symbol"),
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
        if isinstance(response, Exception):
            raise response
        if response is None:
            raise AssertionError(f"Unexpected tool call: {server}/{name}")
        return response


class NseMarketResearchAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def test_adapter_implements_application_ports(self):
        adapter = NseMarketResearchAdapter(FakeNseMcpClient())

        self.assertIsInstance(adapter, MarketDataPort)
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

    async def test_rejects_bse_quote_requests(self):
        adapter = NseMarketResearchAdapter(FakeNseMcpClient())

        with self.assertRaisesRegex(ValueError, "only the NSE exchange"):
            await adapter.fetch_market_snapshot("INFY", Exchange.BSE)


if __name__ == "__main__":
    unittest.main()
