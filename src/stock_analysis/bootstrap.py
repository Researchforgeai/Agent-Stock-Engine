"""Composition root wiring concrete outbound adapters into application use cases."""

from __future__ import annotations

from langchain_core.language_models import BaseChatModel

from stock_analysis.adapters.outbound.data import YahooFinancialDataAdapter
from stock_analysis.adapters.outbound.llm.azure_foundry import create_chat_model
from stock_analysis.agents import FundamentalAgent, ResearchOrchestrator
from stock_analysis.app import AnalyzeStockUseCase
from stock_analysis.app.ports import (
    FinancialDataPort,
    MarketDataPort,
    MarketResearchDataPort,
    SymbolLookupPort,
)


def build_analyze_stock_use_case(
    *,
    market_data: MarketDataPort,
    chat_model: BaseChatModel | None = None,
    financial_data: FinancialDataPort | None = None,
    symbol_lookup: SymbolLookupPort | None = None,
    market_research: MarketResearchDataPort | None = None,
) -> AnalyzeStockUseCase:
    """Wire application ports to explicitly selected provider adapters."""
    llm = chat_model or create_chat_model()
    orchestrator = ResearchOrchestrator(FundamentalAgent(llm))

    return AnalyzeStockUseCase(
        financial_data=financial_data or YahooFinancialDataAdapter(),
        market_data=market_data,
        research_workflow=orchestrator,
        symbol_lookup=symbol_lookup,
        market_research=market_research,
    )