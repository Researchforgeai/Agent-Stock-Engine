"""Application-level errors surfaced to inbound adapters."""

from __future__ import annotations

from stock_analysis.app.ports import SymbolMatch


class MarketResearchError(RuntimeError):
    """Raised when market research data cannot be validated or retrieved."""


class SymbolNotFoundError(LookupError):
    """Raised when a user query does not resolve to a listed symbol."""

    def __init__(self, query: str) -> None:
        self.query = query
        super().__init__(f"No NSE symbol matched {query!r}. Try an exact ticker.")


class AmbiguousSymbolError(LookupError):
    """Raised when a query matches multiple symbols and has no exact match."""

    def __init__(self, query: str, matches: tuple[SymbolMatch, ...]) -> None:
        self.query = query
        self.matches = matches
        symbols = ", ".join(match.symbol for match in matches)
        super().__init__(f"{query!r} matched multiple NSE symbols: {symbols}")
