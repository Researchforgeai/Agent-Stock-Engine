"""NSE MCP implementation of application symbol, quote, and history capabilities."""

from __future__ import annotations

import json
import math
from calendar import monthrange
from collections.abc import Mapping
from datetime import date, datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from stock_analysis.adapters.outbound.mcp.nse_client import (
    NseMcpClient,
    NseMcpResult,
    NseMcpServer,
    NseMcpToolError,
)
from stock_analysis.app import MarketResearchError
from stock_analysis.app.domain import (
    CorporateActionEvent,
    Exchange,
    HistoricalPriceBar,
    MarketEvidenceStatus,
    MarketHistoryEvidence,
    SourceReference,
)
from stock_analysis.app.ports import (
    MarketDataPort,
    MarketQuoteSnapshot,
    MarketResearchDataPort,
    SymbolLookupPort,
    SymbolMatch,
)


_CORE_TOOL_ARGUMENTS = {
    (NseMcpServer.BHAVCOPY, "search_symbols"): {"query": "string"},
    (NseMcpServer.BHAVCOPY, "nse_lookup_symbol"): {"query": "string"},
    (NseMcpServer.CM_MARKET, "cm_get_stock_quote"): {"symbol": "string"},
}
_HISTORY_TOOL_ARGUMENTS = {
    (NseMcpServer.BHAVCOPY, "get_corporate_actions"): {
        "symbol": "string",
        "fromDate": "string",
        "toDate": "string",
    },
    (NseMcpServer.BHAVCOPY, "get_stock_history"): {
        "symbol": "string",
        "months": "integer",
        "endDate": "string",
    },
}


class NseMarketDataError(MarketResearchError):
    """Raised when an NSE MCP response violates the expected data contract."""


class NseMarketResearchAdapter(
    MarketDataPort, MarketResearchDataPort, SymbolLookupPort
):
    """Translate approved NSE research tools into provider-neutral application models.

    The supplied client must already be connected. Its lifecycle is owned by the
    application composition root or inbound adapter.
    """

    def __init__(self, client: NseMcpClient) -> None:
        self._client = client
        self._validate_advertised_tools(_CORE_TOOL_ARGUMENTS)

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

    async def fetch_market_history(
        self,
        symbol: str,
        exchange: Exchange,
        *,
        months: int,
        end_date: date,
    ) -> MarketHistoryEvidence:
        if exchange is not Exchange.NSE:
            raise ValueError("NSE MCP history lookup supports only the NSE exchange")
        if (
            isinstance(months, bool)
            or not isinstance(months, int)
            or not 1 <= months <= 24
        ):
            raise ValueError("Market history months must be between 1 and 24")

        clean_symbol = symbol.strip().upper()
        if not clean_symbol:
            raise ValueError("NSE symbol must not be empty")

        self._validate_advertised_tools(_HISTORY_TOOL_ARGUMENTS)
        from_date = _subtract_months(end_date, months)
        warnings: list[str] = []
        actions, actions_status, actions_source = await self._fetch_corporate_actions(
            clean_symbol, from_date, end_date, warnings
        )
        bars, history_status, history_source = await self._fetch_history_chunks(
            clean_symbol, from_date, end_date, months, warnings
        )
        sources = tuple(
            source for source in (actions_source, history_source) if source is not None
        )
        return MarketHistoryEvidence(
            symbol=clean_symbol,
            exchange=exchange,
            from_date=from_date,
            to_date=end_date,
            bars=bars,
            corporate_actions=actions,
            history_status=history_status,
            corporate_actions_status=actions_status,
            sources=sources,
            warnings=tuple(warnings),
        )

    async def _fetch_corporate_actions(
        self,
        symbol: str,
        from_date: date,
        to_date: date,
        warnings: list[str],
    ) -> tuple[
        tuple[CorporateActionEvent, ...],
        MarketEvidenceStatus,
        SourceReference | None,
    ]:
        try:
            result = await self._client.call_tool(
                NseMcpServer.BHAVCOPY,
                "get_corporate_actions",
                {
                    "symbol": symbol,
                    "fromDate": from_date.isoformat(),
                    "toDate": to_date.isoformat(),
                },
            )
        except NseMcpToolError as exc:
            warnings.append(f"Corporate-action lookup unavailable: {exc}")
            return (), MarketEvidenceStatus.UNAVAILABLE, None

        payload = _decode_payload(result, "get_corporate_actions")
        provider_error = _optional_provider_message(payload, "error")
        if provider_error is not None:
            warnings.append(f"Corporate-action lookup unavailable: {provider_error}")
            return (), MarketEvidenceStatus.UNAVAILABLE, None

        actions = _parse_corporate_actions(payload, symbol, from_date, to_date)
        provider_warning = _optional_provider_message(payload, "warning")
        status = MarketEvidenceStatus.AVAILABLE
        if provider_warning is not None:
            warnings.append(f"Corporate-action coverage is incomplete: {provider_warning}")
            status = MarketEvidenceStatus.PARTIAL

        source = SourceReference(
            source_id=f"nse-corporate-actions-{symbol}-{from_date}-{to_date}",
            title=f"NSE corporate actions for {symbol}",
            provider="nse-mcp",
            retrieved_at=datetime.now(timezone.utc),
        )
        return actions, status, source

    async def _fetch_history_chunks(
        self,
        symbol: str,
        from_date: date,
        to_date: date,
        months: int,
        warnings: list[str],
    ) -> tuple[
        tuple[HistoricalPriceBar, ...],
        MarketEvidenceStatus,
        SourceReference | None,
    ]:
        bars_by_date: dict[date, HistoricalPriceBar] = {}
        cursor = to_date
        remaining_months = months
        seen_cursors: set[date] = set()
        completed_pages = 0
        is_partial = False

        while remaining_months > 0:
            chunk_months = min(3, remaining_months)
            if cursor in seen_cursors:
                raise NseMarketDataError(
                    "NSE get_stock_history pagination repeated an end date"
                )
            seen_cursors.add(cursor)
            try:
                result = await self._client.call_tool(
                    NseMcpServer.BHAVCOPY,
                    "get_stock_history",
                    {
                        "symbol": symbol,
                        "months": chunk_months,
                        "endDate": cursor.isoformat(),
                    },
                )
            except NseMcpToolError as exc:
                status = (
                    MarketEvidenceStatus.PARTIAL
                    if completed_pages
                    else MarketEvidenceStatus.UNAVAILABLE
                )
                warnings.append(f"Historical-price retrieval failed: {exc}")
                return (
                    _ordered_bars(bars_by_date),
                    status,
                    _history_source(symbol, from_date, to_date, completed_pages)
                    if completed_pages
                    else None,
                )

            payload = _decode_payload(result, "get_stock_history")
            provider_error = _optional_provider_message(payload, "error")
            if provider_error is not None:
                status = (
                    MarketEvidenceStatus.PARTIAL
                    if completed_pages
                    else MarketEvidenceStatus.UNAVAILABLE
                )
                warnings.append(f"Historical-price retrieval failed: {provider_error}")
                return (
                    _ordered_bars(bars_by_date),
                    status,
                    _history_source(symbol, from_date, to_date, completed_pages)
                    if completed_pages
                    else None,
                )

            rows = payload.get("data")
            if not isinstance(rows, list):
                raise NseMarketDataError(
                    "NSE get_stock_history response is missing its data list"
                )
            for row in rows:
                if not isinstance(row, Mapping):
                    raise NseMarketDataError(
                        "NSE get_stock_history contains a non-object data item"
                    )
                bar = _parse_price_bar(row, symbol)
                if from_date <= bar.trading_date <= to_date:
                    prior = bars_by_date.setdefault(bar.trading_date, bar)
                    if prior != bar:
                        raise NseMarketDataError(
                            "NSE get_stock_history returned conflicting bars "
                            f"for {bar.trading_date.isoformat()}"
                        )

            completed_pages += 1
            provider_warning = _optional_provider_message(payload, "warning")
            if provider_warning is not None:
                warnings.append(f"Historical-price coverage is incomplete: {provider_warning}")
                is_partial = True

            remaining_months -= chunk_months
            if remaining_months == 0:
                break

            next_end_date = payload.get("next_end_date")
            if not isinstance(next_end_date, str):
                warnings.append(
                    "Historical-price pagination ended before the requested period "
                    "was covered."
                )
                is_partial = True
                break
            try:
                next_cursor = date.fromisoformat(next_end_date)
            except ValueError as exc:
                raise NseMarketDataError(
                    "NSE get_stock_history returned an invalid next_end_date"
                ) from exc
            if next_cursor >= cursor or next_cursor in seen_cursors:
                raise NseMarketDataError(
                    "NSE get_stock_history pagination did not advance to an older date"
                )
            cursor = next_cursor

        ordered_bars = _ordered_bars(bars_by_date)
        if not ordered_bars:
            warnings.append("NSE returned no historical price bars for the requested period.")
        return (
            ordered_bars,
            MarketEvidenceStatus.PARTIAL if is_partial else MarketEvidenceStatus.AVAILABLE,
            _history_source(symbol, from_date, to_date, completed_pages)
            if completed_pages
            else None,
        )

    def _validate_advertised_tools(
        self,
        required_tools: Mapping[tuple[NseMcpServer, str], Mapping[str, str]],
    ) -> None:
        advertised = {
            (tool.server, tool.name): tool
            for tool in self._client.list_tools()
        }
        for key, arguments in required_tools.items():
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
            if schema.get("type") != "object" or not isinstance(properties, Mapping):
                raise NseMarketDataError(
                    f"NSE MCP tool {key[1]} has an incompatible input schema"
                )
            for argument, expected_type in arguments.items():
                argument_schema = properties.get(argument)
                if (
                    not isinstance(required, (list, tuple))
                    or argument not in required
                    or not isinstance(argument_schema, Mapping)
                    or argument_schema.get("type") != expected_type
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


def _subtract_months(value: date, months: int) -> date:
    absolute_month = value.year * 12 + value.month - 1 - months
    year, month_index = divmod(absolute_month, 12)
    month = month_index + 1
    day = min(value.day, monthrange(year, month)[1])
    return date(year, month, day)


def _parse_corporate_actions(
    payload: Mapping[str, Any],
    requested_symbol: str,
    from_date: date,
    to_date: date,
) -> tuple[CorporateActionEvent, ...]:
    returned_symbol = _required_string(payload, "symbol", "get_corporate_actions")
    if returned_symbol.upper() != requested_symbol:
        raise NseMarketDataError(
            "NSE get_corporate_actions returned a different or missing symbol"
        )
    rows = payload.get("actions")
    if not isinstance(rows, list):
        raise NseMarketDataError(
            "NSE get_corporate_actions response is missing its actions list"
        )

    unique: dict[tuple[date, str, str], CorporateActionEvent] = {}
    for row in rows:
        if not isinstance(row, Mapping):
            raise NseMarketDataError(
                "NSE get_corporate_actions contains a non-object action"
            )
        ex_date = _required_date(row, "exDate", "get_corporate_actions")
        if not from_date <= ex_date <= to_date:
            raise NseMarketDataError(
                "NSE get_corporate_actions returned an event outside the requested range"
            )
        action_type = _required_string(row, "actionType", "get_corporate_actions")
        purpose = _required_string(row, "purpose", "get_corporate_actions")
        adjustment_factor = _optional_number(
            row, "adjustmentFactor", context="corporate-action"
        )
        if adjustment_factor is not None and adjustment_factor <= 0:
            raise NseMarketDataError(
                "NSE corporate-action adjustmentFactor must be positive"
            )
        event = CorporateActionEvent(
            ex_date=ex_date,
            action_type=action_type.upper(),
            purpose=purpose,
            adjustment_factor=adjustment_factor,
        )
        key = (event.ex_date, event.action_type, event.purpose)
        prior = unique.setdefault(key, event)
        if prior != event:
            raise NseMarketDataError(
                "NSE get_corporate_actions returned conflicting records for "
                f"{event.ex_date.isoformat()}"
            )
    return tuple(sorted(unique.values(), key=lambda event: event.ex_date))


def _parse_price_bar(
    payload: Mapping[str, Any], requested_symbol: str
) -> HistoricalPriceBar:
    symbol = _required_string(payload, "symbol", "get_stock_history")
    if symbol.upper() != requested_symbol:
        raise NseMarketDataError(
            "NSE get_stock_history returned a different or missing symbol"
        )
    trading_date = _required_date(payload, "date", "get_stock_history")
    open_price = _required_number(payload, "open", "get_stock_history")
    high_price = _required_number(payload, "high", "get_stock_history")
    low_price = _required_number(payload, "low", "get_stock_history")
    close_price = _required_number(payload, "close", "get_stock_history")
    volume = _required_integer(payload, "volume", "get_stock_history")
    if (
        high_price < low_price
        or high_price < max(open_price, close_price)
        or low_price > min(open_price, close_price)
    ):
        raise NseMarketDataError(
            f"NSE get_stock_history returned inconsistent OHLC values for {trading_date}"
        )
    series = payload.get("series")
    if series is not None and not isinstance(series, str):
        raise NseMarketDataError("NSE get_stock_history field series must be a string")
    return HistoricalPriceBar(
        trading_date=trading_date,
        open_price=open_price,
        high_price=high_price,
        low_price=low_price,
        close_price=close_price,
        volume=volume,
        series=series,
    )


def _required_number(
    payload: Mapping[str, Any], field_name: str, tool_name: str
) -> float:
    value = _optional_number(payload, field_name, context=tool_name)
    if value is None or value <= 0:
        raise NseMarketDataError(
            f"NSE {tool_name} field {field_name} must be positive"
        )
    return value


def _required_integer(
    payload: Mapping[str, Any], field_name: str, tool_name: str
) -> int:
    value = payload.get(field_name)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise NseMarketDataError(
            f"NSE {tool_name} field {field_name} must be a non-negative integer"
        )
    return value


def _required_date(
    payload: Mapping[str, Any], field_name: str, tool_name: str
) -> date:
    value = _required_string(payload, field_name, tool_name)
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise NseMarketDataError(
            f"NSE {tool_name} field {field_name} is not a valid date"
        ) from exc


def _optional_provider_message(
    payload: Mapping[str, Any], field_name: str
) -> str | None:
    value = payload.get(field_name)
    if value is None or value is False or value == "":
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return "; ".join(value) or None
    raise NseMarketDataError(
        f"NSE provider response field {field_name} must be text"
    )


def _ordered_bars(
    bars_by_date: dict[date, HistoricalPriceBar],
) -> tuple[HistoricalPriceBar, ...]:
    return tuple(bars_by_date[trading_date] for trading_date in sorted(bars_by_date))


def _history_source(
    symbol: str,
    from_date: date,
    to_date: date,
    page_count: int,
) -> SourceReference:
    return SourceReference(
        source_id=f"nse-stock-history-{symbol}-{from_date}-{to_date}",
        title=f"NSE historical prices for {symbol} ({page_count} chunks)",
        provider="nse-mcp",
        retrieved_at=datetime.now(timezone.utc),
    )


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


def _optional_number(
    payload: Mapping[str, Any],
    field_name: str,
    *,
    context: str = "quote",
) -> float | None:
    value = payload.get(field_name)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise NseMarketDataError(f"NSE {context} field {field_name} must be numeric")
    number = float(value)
    if not math.isfinite(number):
        raise NseMarketDataError(f"NSE {context} field {field_name} must be finite")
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
