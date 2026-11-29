# Hybrid Financial Analysis Agent - MVP Design

## Goal

Build one LangGraph/LangChain financial analysis agent that accepts a natural-language request for an Indian stock, gathers market data from NSE MCP and financial statements from the existing Yahoo Finance adapter, and returns one structured, evidence-backed analysis.

The MVP combines market/technical evidence with the annual financial-statement data already supported by the application. It does not perform a fundamental valuation or make buy, sell, or target-price recommendations.

Example request:

```text
Analyze RELIANCE for the last one year.
```

## Confirmed MVP Scope

The agent will:

1. Accept an NSE ticker or partial ticker query and resolve it to an NSE-listed symbol.
2. Retrieve quote, historical OHLCV, 52-week range, corporate actions, moving averages, volume analysis, and NIFTY comparison from NSE MCP.
3. Retrieve annual income statement, balance sheet, and cash-flow data through the existing Yahoo Finance adapter.
4. Compute supported financial ratios deterministically in Python.
5. Combine validated market and financial evidence into one snapshot with per-source provenance.
6. Separate observed facts from interpretation.
7. Report missing, stale, delayed, or conflicting data explicitly.
8. Return a structured result with sources, timestamps, and a decision-support disclaimer.

## Confirmed Tool Set

### Required for the MVP

These NSE tools cover the market-data part of the MVP:

| Capability | NSE MCP Tool |
|---|---|
| Resolve a company or symbol | `nse_lookup_symbol` or `search_symbols` |
| Get the latest quote | `cm_get_stock_quote` |
| Get historical prices | `get_stock_history` |
| Get 52-week range | `get_52_week_high_low` |
| Get moving averages | `moving_average` |
| Get volume analysis | `get_volume_analysis` |
| Get corporate actions | `get_corporate_actions` |
| Get stock-versus-index comparison | `get_stock_vs_index` |

The exact argument and response schemas for each capability must be verified against
the running MCP servers before implementation.

The verified history and corporate-action contracts are:

- `get_corporate_actions(symbol, fromDate, toDate)` returns `actions` with `exDate`,
  `actionType`, `purpose`, and `adjustmentFactor`. An `error` means the lookup failed;
  a `warning` means the returned event list may be incomplete.
- `get_stock_history(symbol, months, endDate)` accepts at most three months per call.
  Its response contains daily records in `data` and a `next_end_date` cursor for older
  chunks. The current CLI supports 3-month, 6-month, 1-year, and 2-year windows.
- History prices are raw and unadjusted. The adapter retains NSE corporate-action
  factors as evidence but does not silently rewrite price bars.

### Existing Yahoo Finance Capabilities

The current application already has a `yfinance`-based `YahooFinancialDataAdapter` for
annual income-statement, balance-sheet, and cash-flow fields. It normalizes these into
`FinancialPeriod` records and computes supported ratios in Python. Keep this capability
for the hybrid MVP; do not make Yahoo the primary source for NSE quotes or technical
market data.

The existing `YahooMarketDataAdapter` can remain available as a separately identified
source, but NSE MCP is the primary source for overlapping quote fields. Do not silently
substitute Yahoo data if an NSE request fails. Any future quote fallback must be an
explicit policy and label the provider, retrieval time, and freshness.

### Recommended Context Tools

These are optional unless the user asks for market context or the MVP output contract
requires it:

| Capability | NSE MCP Tool |
|---|---|
| Get benchmark market context | `cm_get_index_quote` for NIFTY 50 |
| Get market breadth | `get_market_breadth` |
| Get market mood/context | `get_market_mood` |

### Tool-Ordering Requirements

For every stock analysis, the workflow must call `get_corporate_actions` before:

- `get_stock_history`
- `get_52_week_high_low`
- `get_stock_vs_index`

Corporate-action events must be used to flag split, bonus, and dividend effects.
`get_stock_history` and `get_52_week_high_low` return unadjusted NSE prices.
`get_stock_vs_index` already applies supported split and bonus adjustments; do not
adjust its output again.
The `moving_average` and `get_volume_analysis` responses do not report their
split/bonus adjustment treatment. Keep those values provider-reported, cross-check
against available raw OHLCV, and qualify results when action coverage is incomplete
or a structural action overlaps the indicator window.

### Capability and Source Matrix

The hybrid design uses NSE MCP for its market data and Yahoo for the financial-statement
capabilities already present in the application. Other fields remain future work.

| Tool / capability | NSE MCP availability | Current or potential source |
|---|---|---|
| Resolve symbol or partial ticker query | Yes - `nse_lookup_symbol`, `search_symbols`; full company-name coverage is not guaranteed | NSE MCP |
| Live stock quote and 52-week range | Yes - `cm_get_stock_quote`, `get_52_week_high_low` | NSE MCP is primary; Yahoo quote is not an implicit fallback |
| Historical daily OHLCV | Yes - `get_stock_history` | NSE MCP; check corporate actions separately |
| Moving averages and volume trend | Yes - `moving_average`, `get_volume_analysis` | NSE MCP |
| Stock-versus-NIFTY 50 return, beta, and correlation | Yes - `get_stock_vs_index` | NSE MCP |
| Corporate actions | Yes - `get_corporate_actions` | NSE MCP |
| Market mood and breadth | Yes - `get_market_mood`, `get_market_breadth` | NSE MCP, optional context |
| Annual balance sheet | Not available | Existing `YahooFinancialDataAdapter` via `yfinance` |
| Annual profit-and-loss statement | Not available | Existing `YahooFinancialDataAdapter` via `yfinance` |
| Annual cash-flow statement | Not available | Existing `YahooFinancialDataAdapter` via `yfinance` |
| Revenue growth, margins, ROE, FCF conversion, debt/equity | Not directly available as a complete stock-level dataset | Compute deterministically from available Yahoo statement fields; leave unavailable ratios null |
| Individual-stock P/E, P/B, EV/EBITDA, and dividend yield | Not available | Future licensed fundamentals provider or verified exchange data |
| Annual/quarterly filing documents and management commentary | Not available as normalized evidence | NSE/BSE announcements, official company IR sources, or a licensed filings/transcript provider |
| Peer-company fundamentals and industry mapping | Not available | Future fundamentals provider plus an explicit peer-mapping source |
| Analyst estimates, targets, news, and ESG scores | Not available | Future licensed providers, subject to licensing and provenance review |
| Institutional/promoter ownership and insider disclosures | Not available as normalized agent data | Exchange disclosures or a licensed aggregator |

The exact vendor should be selected only after confirming legal terms, licensing,
freshness, API coverage, and data provenance. Public exchange endpoints, scraping,
and third-party providers have different legal and operational constraints.

`yfinance` is an unofficial Yahoo Finance client. Record that provider clearly, expect
incomplete or changing field coverage, and do not present its values as exchange-verified
filings. A future licensed provider can replace the adapter without changing the
application contract.

The graph will invoke only the approved NSE adapter capabilities required for a request.
The LLM does not receive raw MCP tool names or arguments. Verify final tool names and
input schemas against the running MCP servers before implementation.

## MVP Input Contract

```python
from pydantic import BaseModel, Field


class FinancialAnalysisRequest(BaseModel):
    query: str = Field(min_length=1)
    market_period: str = "1y"
    financial_horizon_years: int = 3
    include_market_context: bool = True
```

`query` may be a ticker or partial ticker query and must be resolved through NSE MCP.
Full company-name searches may return no match; in that case, ask for an exact or
partial ticker rather than guessing.
`market_period` is validated against the MCP tool contract. `financial_horizon_years`
controls how many available annual Yahoo periods are included; it does not imply that
the provider will return that many periods.

## MVP Output Contract

```python
class FinancialAnalysisOutput(BaseModel):
    symbol: str
    company_name: str | None
    market_evidence: MarketEvidence | None
    financial_evidence: FinancialEvidence | None
    observations: list[str]
    strengths: list[str]
    risks: list[str]
    data_status: DataStatus
    warnings: list[str]
    sources: list[EvidenceSource]
    disclaimer: str
```

The response combines validated market and statement evidence, but retains source
provenance for each dataset. It should return evidence-backed observations rather than
a recommendation and distinguish:

- Retrieved facts
- Agent interpretation
- Missing or unavailable data
- Information that may be delayed or stale

## LangGraph Shape

The graph should contain:

1. Request validation
2. NSE symbol resolution
3. Independent evidence acquisition: NSE market data and Yahoo financial statements
4. Tool-result validation and normalization
5. Deterministic financial metric calculations
6. Single-agent evidence synthesis
7. Final response formatting and explicit error/partial-result handling

The graph should follow this flow:

```mermaid
flowchart TD
    Start[User Request] --> Validate[Validate Request]
    Validate -->|Invalid| Error[Return Validation Error]
    Validate -->|Valid| Resolve[Resolve Symbol with NSE]
    Resolve -->|Unknown or ambiguous| Error
    Resolve -->|Resolved| NseData[Fetch NSE Evidence]
    Resolve -->|Resolved| YahooData[Fetch Yahoo Financial Statements]
    NseData --> Normalize[Validate and Normalize Each Source]
    YahooData --> Normalize
    Normalize --> Metrics[Calculate Available Financial Metrics]
    Metrics -->|Usable evidence| Agent[Single Agent Synthesizes Evidence]
    Metrics -->|No usable evidence| Error
    Agent --> Respond[Return Structured Hybrid Analysis]
    Respond --> End[End]
    Error --> End
```

Within the NSE branch, fetch corporate actions before interpreting historical prices.
Yahoo financial retrieval can run independently after symbol resolution. A failed
provider should produce a partial result when the other source still provides usable
evidence.

For the MVP, source and tool selection should remain strict:

- NSE MCP calls must come from an allowlist; model output never supplies arbitrary tool names.
- Yahoo is used for statement capabilities not available from NSE, not as a silent substitute for NSE quotes.
- `cm_get_stock_quote` and `get_stock_history` require a resolved NSE symbol.
- Every provider response is validated before it is sent to the agent.
- Unknown/ambiguous symbols stop the workflow; one source failing does not discard valid results from the other.

## Required Prompts

### System Prompt

The system prompt must:

- Define the model as a cautious Indian-equity analyst.
- Restrict conclusions to the supplied, source-labelled evidence from NSE and Yahoo.
- Never invent prices, financial values, dates, percentages, or corporate actions.
- Explicitly label missing or stale data.
- Distinguish exchange market data from Yahoo financial-statement data.
- Keep observed facts separate from interpretation.
- Avoid buy, sell, hold, or target-price recommendations.
- End responses with a general informational-only disclaimer.

### Symbol-Resolution Prompt

Use deterministic resolution logic and the NSE lookup tool; do not ask the LLM to guess a ticker. It must:

- Normalize a user-provided ticker or partial ticker query. Full company-name matching
  is best-effort and must not be assumed.
- Prefer NSE-listed symbols.
- Avoid guessing when multiple or ambiguous matches exist.
- Ask for clarification or return a structured ambiguity result.

### Analysis Prompt

The analysis prompt must request:

- A concise summary integrating market and annual financial evidence.
- The latest NSE quote with its timestamp and data context.
- Historical trend, 52-week position, moving averages, and volume when available.
- Corporate-action context and any unadjusted-price caveat.
- NIFTY comparison with its period and base/as-of dates.
- Financial-period trends and ratios only where required inputs exist.
- Clear strengths and risks.
- Confidence based on completeness, freshness, and source reliability.

### Error and Fallback Prompt

Fallback behavior must handle:

- Unknown symbol
- Ambiguous symbol
- NSE MCP connection/tool failure
- Yahoo retrieval failure
- Empty or malformed provider response
- Unsupported period
- Delayed or stale quote
- Missing optional market or financial fields
- Conflicting or differently dated provider data

The response should preserve valid partial evidence, identify which provider failed, and
never rewrite missing data into a confident answer.

## Required Infrastructure

- Pydantic v2 request and response models
- LangGraph state model
- LangChain Azure Foundry chat model
- Existing NSE MCP Python client
- Existing Yahoo financial-statement adapter
- Provider-neutral market-data port and source-labelled evidence models
- NSE tool allowlist and argument validation
- Explicit primary-source policy for overlapping data
- Retry, timeout, and error-translation policy
- Correlation/request IDs for logs
- Secret-safe structured logging
- Unit tests for every graph state and routing branch
- Mocked LLM and MCP tests
- Live smoke tests that are opt-in
- Prompt regression fixtures

## Explicitly Out of Scope for the MVP

- Licensed fundamentals replacement for Yahoo
- Earnings estimates
- Management/concall analysis
- Peer-fundamental scoring
- Portfolio construction
- Buy/sell/hold recommendations
- Price prediction or target prices
- Multiple specialist agents
- Autonomous trading or order placement
- Persistent conversation memory
- External news or social-media sources

## Inputs Needed from You

### Required

1. **Azure Foundry direct-endpoint URL**
   - The direct HTTPS model/service endpoint for an opt-in model smoke test.
   - Use an environment variable; do not paste the key into this document or source files.

2. **Azure Foundry deployment/model name**
   - The deployment name that should receive chat and tool-call requests.

3. **Azure Foundry API key availability**
   - Confirm that the key should be supplied through `AZURE_AI_FOUNDRY_API_KEY`.

4. **Preferred MVP symbol test cases**
   - At least 2-3 NSE symbols, including one liquid large cap and one edge case such as a delisted, ambiguous, or SME symbol.

### Needs Confirmation

5. **User-facing interface**
   - CLI first, REST API first, or a small Python library first.

6. **Analysis period**
   - Confirm whether `1y` is the default and whether `1mo`, `3mo`, and `6mo` are required.

7. **NIFTY comparison behavior**
   - Confirm whether every analysis should include NIFTY 50, or whether it should be optional.

8. **Output language**
   - English only for MVP, or English plus another language.

9. **Recommendation policy**
   - Confirm the MVP should remain descriptive and exclude buy/sell/hold recommendations.

10. **Data freshness policy**
    - Define what the agent should label as stale, for example data older than one trading day or one market session.

11. **Prompt strictness**
    - Prefer conservative "insufficient evidence" responses, or allow limited inference clearly labeled as interpretation.

12. **Provider precedence and freshness**
    - Confirm NSE MCP is authoritative for quote/history/technical market data and Yahoo is used for statement data.
    - Decide whether Yahoo quote fallback should ever be enabled. It should be disabled by default and explicitly labelled if later permitted.

### Will Be Verified from the MCP

13. **Exact MCP tool parameter schemas**
14. **Supported historical-period values**
15. **Availability and shape of corporate-action data**
16. **Availability and shape of moving-average data**
17. **Index-comparison tool behavior**
18. **Live quote timestamp and freshness fields**
19. **Whether NSE tools require session state or additional arguments**
20. **Yahoo field availability, fiscal-period conventions, and symbol mapping**

## Implementation Boundary

Application and domain code should depend on LangChain's common chat-model interface,
project-owned data ports, and normalized models. It should not import Azure-specific
classes, NSE MCP SDK types, or Yahoo/yfinance types outside their outbound adapters.

The approved architecture is:

```text
inbound adapter
  -> application workflow
  -> LangGraph agent
  -> LangChain BaseChatModel
  -> normalized evidence snapshot
       ├── NSE market-research port -> NSE MCP adapter -> NSE MCP client
       └── financial-data port -> Yahoo financial adapter -> yfinance
  -> structured response
```

## Recommended MVP Implementation Plan

### 1. Set the Hybrid MVP Boundary

Use NSE MCP for symbol resolution and the available NSE market/technical data. Keep
the current Yahoo financial-statement adapter for annual income statement, balance
sheet, and cash-flow data. Compute supported ratios in Python from normalized inputs.
Do not make buy/sell/hold or target-price recommendations.

### 2. Keep Provider-Owned Adapters Behind Application Ports

Retain the existing `FinancialDataPort` for normalized financial periods and its
`YahooFinancialDataAdapter` implementation. Add an app-owned market-research port for
NSE capabilities; do not expose MCP tool names or response objects in application
models.

```python
from datetime import date
from typing import Protocol


class MarketResearchDataPort(Protocol):
    async def resolve_symbol(self, query: str) -> list[SymbolMatch]: ...
    async def get_quote(self, symbol: str) -> StockQuote: ...
    async def get_history(self, symbol: str, months: int) -> PriceHistory: ...
    async def get_fifty_two_week_range(
        self, symbol: str
    ) -> FiftyTwoWeekRange: ...
    async def get_moving_average(
        self, symbol: str, days: int
    ) -> MovingAverage: ...
    async def get_volume_analysis(
        self, symbol: str, days: int
    ) -> VolumeAnalysis: ...
    async def get_corporate_actions(
        self, symbol: str, from_date: date, to_date: date
    ) -> list[CorporateAction]: ...
    async def compare_with_index(
        self, symbol: str, index_name: str, months: int
    ) -> IndexComparison: ...
    async def get_market_context(self, date: date) -> MarketContext: ...
```

`NseMarketResearchAdapter` implements the market port using the existing MCP client.
The Yahoo financial adapter continues implementing the financial-data port. Keep
source selection in the composition root/application policy, not provider conditionals
inside the agent.

This boundary allows a future licensed provider to replace or complement Yahoo without
changing the agent. Do not add a generic provider registry until there is a real second
implementation of the same capability.

### NSE Adapter Lifecycle and Data Retrieval

The existing `NseMcpClient` is an async context manager. The composition root or
inbound application lifespan must own its connection and closure; construct the
`NseMarketResearchAdapter` with the connected client rather than opening a new MCP
session for every tool call.

The client currently connects to both NSE endpoints during context entry. Decide
whether both endpoints are required for an analysis run. If a failure in one endpoint
must still allow data from the other, change the client to manage endpoint connections
independently and test the partial-availability behavior.

`get_stock_history` returns a limited date range per call (currently documented as up
to three months). For longer requests, follow the server's `next_end_date` cursor with
a strict maximum page count, duplicate/date validation, and explicit handling when a
cursor is missing or repeats. Confirm the current limit and argument names from the
advertised schema at implementation time.

After symbol resolution, Yahoo statement retrieval may run concurrently with the NSE
corporate-action lookup. Within the NSE history workflow, perform the corporate-action
lookup before history/return interpretation. Bound concurrent MCP calls and use
timeouts; translate known failures explicitly rather than hiding them with broad
exception handling.

### 3. Keep Provider Tool Calls Outside the LLM Reasoning Core

The graph should orchestrate provider calls deterministically; the LLM should synthesize
validated evidence. The LLM should not be given unrestricted access to:

- Arbitrary MCP tool names
- Arbitrary arguments
- HTTP endpoints
- Provider-specific response objects
- Future network or filesystem tools

Only the outbound adapter should call NSE MCP. The adapter and use case must validate:

- Symbol format
- Period/range
- Date format
- Moving-average period
- Index name
- Maximum result size

Tool execution should reject every unregistered tool name before calling NSE MCP. Avoid
an open-ended LLM tool-call loop for this fixed MVP workflow.

### 4. Recommended LangGraph Flow

```mermaid
flowchart TD
    Start[User Request] --> Validate[Validate and Normalize Request]
    Validate -->|Invalid| Error[Structured Error]
    Validate -->|Valid| Resolve[Resolve NSE Symbol]
    Resolve -->|Unknown or Ambiguous| Error
    Resolve -->|Resolved| Corporate[Fetch NSE Corporate Actions]
    Resolve -->|Resolved| Yahoo[Fetch Yahoo Financial Statements]
    Corporate --> Market[Fetch NSE Quote and Technical Evidence]
    Market --> Normalize[Normalize Each Provider Result]
    Yahoo --> Normalize
    Normalize --> Metrics[Calculate Available Financial Metrics]
    Metrics -->|Usable Evidence| Agent[Single Agent Synthesizes Evidence]
    Metrics -->|No Usable Evidence| Error
    Agent --> Final[Build Structured Hybrid Analysis]
    Final --> End[End]
    Error --> End
```

Start with these graph nodes:

| Node | Responsibility |
|---|---|
| `validate_request` | Parse request and set default period/context options |
| `resolve_symbol` | Match the user query to one unambiguous NSE symbol |
| `fetch_yahoo_financials` | Fetch available annual financial statements through the existing port/adapter |
| `fetch_corporate_actions` | Obtain event context before requesting/interpreting historical NSE prices |
| `fetch_nse_market_evidence` | Retrieve quote, history, range, MAs, volume, benchmark, and requested context |
| `normalize_evidence` | Validate and map each provider result to app-owned models |
| `calculate_metrics` | Compute ratios from available statement inputs deterministically |
| `analyze_evidence` | Interpret the combined evidence without inventing missing fields |
| `format_response` | Produce the versioned final response with per-source provenance |
| `handle_error` | Produce structured errors or partial-result warnings |

These are bounded workflow nodes, not an open-ended agent loop. If one provider fails,
retain valid evidence from the other and mark the result partial. If neither source
returns usable evidence, return a structured failure.

### 5. Correct Tool Execution Sequence

1. Validate the symbol/company query, market period, and financial horizon.
2. Resolve the NSE symbol; stop on no match or ambiguity.
3. Start Yahoo financial-statement retrieval and NSE corporate-action lookup.
4. After corporate-action lookup, retrieve NSE history and other market evidence.
5. Normalize each provider response and retain source timestamps.
6. Calculate only ratios whose inputs are present.
7. Synthesize the combined evidence and format the response.

The corporate-action check must happen before historical-price interpretation:

- Flag bonuses and splits as corporate-action effects.
- Do not present raw split/bonus price drops as market losses.
- Report unadjusted historical prices clearly.
- Use `get_stock_vs_index` only for its returned adjusted comparison; do not adjust
  those fields a second time.

Independent calls may run concurrently after symbol resolution and corporate-action
retrieval, but provider calls should use bounded concurrency and shared timeouts.
Do not use one provider's response to silently fill a missing field from another. In
particular, NSE is authoritative for market/technical data; Yahoo is used for statement
data in this MVP. Any future quote fallback requires an explicit policy and clear labels.

### 6. Normalized Domain Models

Keep provider-neutral models in the application/domain package, for example:

```python
class SymbolMatch(BaseModel):
    symbol: str
    name: str | None
    series: str | None


class StockQuote(BaseModel):
    symbol: str
    last_price: Decimal
    currency: str
    change: Decimal | None
    change_percent: Decimal | None
    latest_timestamp: datetime | None


class PeriodEvidence(BaseModel):
    period: str
    start: date
    end: date
    first_close: Decimal
    last_close: Decimal
    return_percent: Decimal
    corporate_actions: list[CorporateAction]


class FinancialEvidence(BaseModel):
    periods: list[FinancialPeriod]
    metrics: FundamentalMetrics
    sources: list[EvidenceSource]


class MarketEvidence(BaseModel):
    quote: StockQuote | None
    history: PriceHistory | None
    period_performance: PeriodEvidence | None
    fifty_two_week_range: FiftyTwoWeekRange | None
    moving_averages: list[MovingAverage]
    volume: VolumeAnalysis | None
    benchmark_comparison: IndexComparison | None
    corporate_actions: list[CorporateAction]
    sources: list[EvidenceSource]
    warnings: list[str]


class FinancialAnalysisOutput(BaseModel):
    symbol: str
    company_name: str | None
    financial_evidence: FinancialEvidence | None
    market_evidence: MarketEvidence | None
    observations: list[EvidenceObservation]
    data_status: DataStatus
    warnings: list[str]
    sources: list[EvidenceSource]
    disclaimer: str
```

Use explicit currencies and units for financial values; prefer `Decimal` for prices
and percentages in new normalized models. Store timestamps with timezone information.
Keep existing normalized statement/domain models where useful; extend the evidence
snapshot to carry both financial and market evidence. Do not let raw Yahoo or MCP
dictionaries pass from adapters into graph reasoning.

### 7. Evidence and Confidence Rules

Every observation should indicate its evidence type:

```python
class EvidenceObservation(BaseModel):
    fact: str
    interpretation: str | None = None
    confidence: Literal["high", "medium", "low"]
    sources: list[str]
```

Confidence should reduce when:

- The NSE quote is stale or outside market hours.
- Corporate-action lookup fails.
- History is incomplete.
- Yahoo statement fields or fiscal periods are missing.
- Market and financial evidence have materially different as-of dates.
- The source is unofficial or its field mapping is uncertain.
- Splits/bonuses may distort raw OHLCV.
- An index comparison lacks enough trading days.

The output must support partial success. For example, a Yahoo failure should not discard
valid NSE market evidence, and an optional NSE context-tool failure should not discard
valid quote/history results. Clearly mark which evidence is absent.

### 8. Prompt Design

Use separate, versioned prompt templates:

1. **System prompt**
   - Cautious Indian-equity analyst role
   - Evidence-only behavior across NSE market data and Yahoo statements
   - Preserve and mention provider/source and as-of date distinctions
   - No recommendation or prediction claims
   - No invented values

2. **Symbol resolution prompt**
   - Prefer deterministic NSE symbol lookup
   - Return ambiguity instead of guessing; do not use the LLM to choose among candidates
   - Reject unsupported instruments clearly

3. **Analysis prompt**
   - Separate fact, interpretation, and uncertainty
   - Treat NSE as the market-data source and Yahoo as the financial-statement source
   - Mention corporate actions, data freshness, and statement periods
   - Produce concise strengths and risks without recommendations
   - Never infer a ratio when its source inputs are missing

4. **Error prompt/fallback**
   - Convert failures into structured output
   - Preserve valid evidence from the provider that succeeded
   - Never frame missing evidence as a confident conclusion

Store prompt text outside Python node functions and include a prompt/version identifier
in traces.

### 9. Extensibility and Source Policy

Use separate, stable capability ports and compose concrete providers at the application
boundary:

```text
FinancialDataPort
  -> YahooFinancialDataAdapter
  -> future licensed fundamentals adapter

MarketResearchDataPort
  -> NseMarketResearchAdapter
  -> future market-data adapter
```

Define source priority per capability, not a single provider priority for the whole
application:

- NSE MCP is primary for NSE symbol resolution, quotes, history, corporate actions,
  technical indicators, volume, and stock/index comparison.
- Yahoo is used for annual income statements, balance sheets, and cash flows.
- A future provider may replace Yahoo by implementing `FinancialDataPort`.
- A future provider may implement `MarketResearchDataPort` if the required market
  capabilities match.
- Do not silently mix provider values for the same field. Any fallback must be explicit,
  tested, and include provider and freshness metadata.

Do not add a generic provider/tool registry yet. The workflow is deterministic, and
the current capabilities can be wired directly through the composition root.

### 10. Proposed Folder Structure

```text
src/stock_analysis/
  app/
    domain/
      market_data.py
    ports/
      outbound.py                 # Existing financial port plus market-research port
  agents/
    financial_analysis/
      graph.py
      state.py
      nodes.py
      prompts/
        system.md
        evidence_analysis.md
        error_fallback.md
      models.py
      policies.py
  adapters/
    outbound/
      mcp/
        nse_client.py
        nse_settings.py
        nse_research.py
      data/
        financials.py             # Existing Yahoo annual statement adapter
        market_data.py            # Yahoo quote adapter; not primary for NSE quote
      llm/
        azure_foundry.py
  bootstrap.py

tests/
  unit/
    test_financial_analysis_graph.py
    test_nse_research.py
    test_financial_analysis_models.py
  fixtures/
    nse/
      symbol_lookup.json
      quote.json
      stock_history.json
      corporate_actions.json
      moving_average.json
      volume_analysis.json
      benchmark_comparison.json
    yahoo/
      financial_periods.json
  integration/
    test_nse_research_tools.py
    test_azure_foundry_smoke.py
```

### 11. Implementation Sequence

The current application slice supports NSE symbol lookup and quotes, and now adds
provider-neutral historical bars and corporate-action evidence. The Yahoo financial
statement adapter remains unchanged. Historical evidence is reported separately from
the current fundamental-agent snapshot; raw bars are not yet sent to the LLM.

Completed in this slice:

- Verify live history/corporate-action schemas and representative responses.
- Normalize historical OHLCV bars and corporate actions behind
  `MarketResearchDataPort`.
- Fetch corporate actions before history; paginate in bounded three-month chunks.
- Preserve valid quote and financial evidence when history is unavailable, and
  distinguish an empty action list from failed or incomplete coverage.
- Normalize NSE 20/50/100/200-day simple moving averages and 30-day volume analysis.
- Extend action coverage to the 12-month technical lookback, cross-check indicators
  against available raw OHLCV, and expose partial/unavailable results with caveats.
- Report technical evidence in the CLI without passing raw market payloads to agents.

Remaining implementation sequence:

1. Add stock-versus-NIFTY comparison, preserving its documented built-in split/bonus
   adjustments and not adjusting its output a second time.
2. Extend the analysis workflow to consume compact, source-labelled market evidence;
   keep raw MCP payloads outside the agent.
3. Run mocked adapter/use-case tests, opt-in NSE/Yahoo integration tests, and the Azure
   Foundry smoke test.
4. Add regression fixtures for source failures, incomplete history, corporate-action
   events, freshness, and provenance.

### 12. Tests and Evaluation

Required tests:

- Exact symbol resolution
- Ambiguous symbol handling
- Unknown symbol handling
- Live quote parsing
- Incomplete quote handling
- Historical period parsing
- Corporate action before historical analysis
- Bonus/split price discontinuity
- History pagination termination, repeated cursor, and maximum pages
- 20/50/100/200-day moving-average parsing and raw-OHLCV cross-checks
- Volume summary/recent-day parsing and incomplete-window handling
- Extended corporate-action coverage and split/bonus indicator warnings
- NIFTY 50 beta/correlation behavior
- Optional context failure with partial success
- MCP timeout and malformed response
- MCP endpoint lifecycle and unavailable-server behavior
- Unknown tool rejection
- Invalid arguments rejected before provider call
- Prompt output without invented values
- Secret-safe logs

Useful evaluation cases:

- Large-cap, liquid stock: `RELIANCE`
- Another liquid stock with different sector: `TCS`
- Ambiguous company name
- Unknown ticker
- Stock with a recent bonus or split
- Weekend or market-holiday request
- NSE MCP unavailable while Yahoo statements succeed
- Yahoo retrieval unavailable while NSE market data succeeds
- Partial optional-tool failure
- Financial statements with missing fiscal years or fields
- Different source/as-of timestamps in one response

### 13. Explicit Non-Goals

Do not add or simulate:

- Fundamental metrics whose source inputs are missing
- Filing analysis
- Management guidance extraction
- Buy/sell/hold output
- Price targets or forecasting
- Multiple agents
- Autonomous trading
- External web data
- Persistent memory
- Generic tool execution for arbitrary LLM output
