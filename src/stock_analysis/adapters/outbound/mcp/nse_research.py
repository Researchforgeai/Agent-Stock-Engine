"""NSE MCP implementation of application symbol lookup and quote capabilities."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from datetime import date, datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from stock_analysis.adapters.outbound.mcp.nse_client import (
    NseMcpClient,
    NseMcpResult,
    NseMcpServer,
)
from stock_analysis.app.domain import Exchange, SourceReference
from stock_analysis.app.ports import (
    MarketQuoteSnapshot,
    MarketDataPort,
    SymbolLookupPort,
    SymbolMatch,
)


_REQUIRED_TOOL_ARGUMENTS = {
    (NseMcpServer.BHAVCOPY, "search_symbols"): "query",
    (NseMcpServer.BHAVCOPY, "nse_lookup_symbol"): "query",
    (NseMcpServer.CM_MARKET, "cm_get_stock_quote"): "symbol",
}


class NseMarketDataError(RuntimeError):
    """Raised when an NSE MCP response violates the expected data contract."""


class NseMarketResearchAdapter(MarketDataPort, SymbolLookupPort):
    """Translate approved NSE symbol and quote tools into application models.

    The supplied client must already be connected. Its lifecycle is owned by the
    application composition root or inbound adapter.
    """

    def __init__(self, client: NseMcpClient) -> None:
        self._client = client
        self._validate_advertised_tools()

    async def lookup_symbols(self, query: str) -> tuple[SymbolMatch, ...]:
        clean_query = query.strip()
        if not clean_query:
            raise ValueError("Symbol lookup query must not be empty")

        search_result = await self._client.call_tool(
            NseMcpServer.BHAVCOPY,
            "search_symbols",
            {"query": clean_query},
        )
        matches = self._parse_search_results(search_result)
        if matches:
            return matches

        lookup_result = await self._client.call_tool(
            NseMcpServer.BHAVCOPY,
            "nse_lookup_symbol",
            {"query": clean_query},
        )
        return self._parse_lookup_results(lookup_result)

    async def fetch_market_snapshot(
        self, symbol: str, exchange: Exchange
    ) -> MarketQuoteSnapshot:
        if exchange is not Exchange.NSE:
            raise ValueError("NSE MCP quote lookup supports only the NSE exchange")

        clean_symbol = symbol.strip().upper()
        if not clean_symbol:
            raise ValueError("NSE symbol must not be empty")

        result = await self._client.call_tool(
            NseMcpServer.CM_MARKET,
            "cm_get_stock_quote",
            {"symbol": clean_symbol},
        )
        payload = _decode_payload(result, "cm_get_stock_quote")
        stock = payload.get("stock")
        if not isinstance(stock, Mapping):
            raise NseMarketDataError(
                "NSE cm_get_stock_quote response is missing its stock object"
            )

        returned_symbol = stock.get("symbol")
        if not isinstance(returned_symbol, str) or returned_symbol.upper() != clean_symbol:
            raise NseMarketDataError(
                "NSE cm_get_stock_quote returned a different or missing symbol"
            )

        last_price = _optional_number(stock, "lastTradedPrice")
        if last_price is not None and last_price <= 0:
            raise NseMarketDataError("NSE quote lastTradedPrice must be positive")

        volume = _optional_integer(stock, "volume")
        latest_timestamp = _optional_market_timestamp(stock, "latestTimestamp")
        source = SourceReference(
            source_id=f"nse-cm-quote-{clean_symbol}",
            title=f"NSE CM live quote for {clean_symbol}",
            provider="nse-mcp",
            retrieved_at=datetime.now(timezone.utc),
        )

        return MarketQuoteSnapshot(
            symbol=clean_symbol,
            exchange=exchange,
            last_price=last_price,
            currency="INR",
            sources=(source,),
            open_price=_optional_number(stock, "openPrice"),
            high_price=_optional_number(stock, "highPrice"),
            low_price=_optional_number(stock, "lowPrice"),
            change=_optional_number(stock, "change"),
            change_percent=_optional_number(stock, "perChange"),
            volume=volume,
            fifty_two_week_high=_optional_number(stock, "fiftyTwoWeekHigh"),
            fifty_two_week_low=_optional_number(stock, "fiftyTwoWeekLow"),
            series=_optional_string(stock, "series"),
            latest_timestamp=latest_timestamp,
        )

    def _validate_advertised_tools(self) -> None:
        advertised = {
            (tool.server, tool.name): tool
            for tool in self._client.list_tools()
        }
        for key, argument in _REQUIRED_TOOL_ARGUMENTS.items():
            tool = advertised.get(key)
            if tool is None:
                server, name = key
                raise NseMarketDataError(
                    f"Required NSE MCP tool {server.value}/{name} is not advertised"
                )

            schema = tool.input_schema
            if not isinstance(schema, Mapping):
                raise NseMarketDataError(
                    f"NSE MCP tool {key[1]} has an incompatible input schema"
                )
            properties = schema.get("properties")
            required = schema.get("required", ())
            required_fields = (
                isinstance(required, (list, tuple)) and argument in required
            )
            argument_schema = (
                properties.get(argument) if isinstance(properties, Mapping) else None
            )
            if (
                schema.get("type") != "object"
                or not isinstance(properties, Mapping)
                or not required_fields
                or not isinstance(argument_schema, Mapping)
                or argument_schema.get("type") != "string"
            ):
                raise NseMarketDataError(
                    f"NSE MCP tool {key[1]} has an incompatible input schema"
                )

    @staticmethod
    def _parse_search_results(result: NseMcpResult) -> tuple[SymbolMatch, ...]:
        payload = _decode_payload(result, "search_symbols")
        rows = payload.get("results")
        if not isinstance(rows, list):
            raise NseMarketDataError(
                "NSE search_symbols response is missing its results list"
            )

        matches: list[SymbolMatch] = []
        for row in rows:
            if not isinstance(row, Mapping):
                raise NseMarketDataError(
                    "NSE search_symbols result contains a non-object item"
                )
            symbol = _required_string(row, "symbol", "search_symbols")
            matches.append(
                SymbolMatch(
                    symbol=symbol.upper(),
                    last_close=_optional_number(row, "last_close"),
                    percent_change=_optional_number(row, "pct_change"),
                    as_of_date=_optional_date_string(row, "last_date"),
                )
            )
        return _deduplicate_matches(matches)

    @staticmethod
    def _parse_lookup_results(result: NseMcpResult) -> tuple[SymbolMatch, ...]:
        payload = _decode_payload(result, "nse_lookup_symbol")
        symbols = payload.get("symbols")
        if not isinstance(symbols, list):
            raise NseMarketDataError(
                "NSE nse_lookup_symbol response is missing its symbols list"
            )

        matches = []
        for symbol in symbols:
            if not isinstance(symbol, str) or not symbol.strip():
                raise NseMarketDataError(
                    "NSE nse_lookup_symbol returned an invalid symbol"
                )
            matches.append(SymbolMatch(symbol=symbol.strip().upper()))
        return _deduplicate_matches(matches)


def _decode_payload(result: NseMcpResult, tool_name: str) -> Mapping[str, Any]:
    content = result.structured_content
    if isinstance(content, Mapping):
        return content
    if isinstance(content, str):
        text = content
    elif content is None:
        text_blocks = [
            block["text"]
            for block in result.content
            if block.get("type") == "text" and isinstance(block.get("text"), str)
        ]
        if len(text_blocks) != 1:
            raise NseMarketDataError(
                f"NSE {tool_name} response must contain one JSON text payload"
            )
        text = text_blocks[0]
    else:
        raise NseMarketDataError(
            f"NSE {tool_name} returned an unsupported structured payload"
        )

    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise NseMarketDataError(
            f"NSE {tool_name} returned invalid JSON text"
        ) from exc
    if not isinstance(payload, Mapping):
        raise NseMarketDataError(
            f"NSE {tool_name} JSON payload must be an object"
        )
    return payload


def _required_string(
    payload: Mapping[str, Any], field_name: str, tool_name: str
) -> str:
    value = payload.get(field_name)
    if not isinstance(value, str) or not value.strip():
        raise NseMarketDataError(
            f"NSE {tool_name} response has an invalid {field_name}"
        )
    return value.strip()


def _optional_string(payload: Mapping[str, Any], field_name: str) -> str | None:
    value = payload.get(field_name)
    if value is None:
        return None
    if not isinstance(value, str):
        raise NseMarketDataError(f"NSE quote field {field_name} must be a string")
    return value


def _optional_number(payload: Mapping[str, Any], field_name: str) -> float | None:
    value = payload.get(field_name)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise NseMarketDataError(f"NSE quote field {field_name} must be numeric")
    number = float(value)
    if not math.isfinite(number):
        raise NseMarketDataError(f"NSE quote field {field_name} must be finite")
    return number


def _optional_integer(payload: Mapping[str, Any], field_name: str) -> int | None:
    value = payload.get(field_name)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise NseMarketDataError(f"NSE quote field {field_name} must be a non-negative integer")
    return value


def _optional_date_string(payload: Mapping[str, Any], field_name: str) -> date | None:
    value = payload.get(field_name)
    if value is None:
        return None
    if not isinstance(value, str):
        raise NseMarketDataError(f"NSE search field {field_name} must be a string")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise NseMarketDataError(
            f"NSE search field {field_name} is not a valid date"
        ) from exc


def _optional_market_timestamp(
    payload: Mapping[str, Any], field_name: str
) -> datetime | None:
    value = payload.get(field_name)
    if value is None:
        return None
    if not isinstance(value, str):
        raise NseMarketDataError(f"NSE quote field {field_name} must be a timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise NseMarketDataError(
            f"NSE quote field {field_name} is not a valid timestamp"
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo("Asia/Kolkata"))
    return parsed


def _deduplicate_matches(matches: list[SymbolMatch]) -> tuple[SymbolMatch, ...]:
    unique: dict[str, SymbolMatch] = {}
    for match in matches:
        unique.setdefault(match.symbol, match)
    return tuple(unique.values())
