# Market-centric research architecture and isolation audit

The default CLI and desktop workspace use public market data and a new local SQLite database. No registry, portfolio, account cache, catalyst log, notes, `.env`, or session artifact is imported. The initial project is `default`, with zero markets. Existing files remain in place. Account work requires `polyberg legacy …` or explicit selection of **Legacy portfolio** in the desktop app.

## Boundaries

| Component | Role | Permitted inputs |
| --- | --- | --- |
| `polyberg.cli` | Default CLI and structured stdin RPC | Validated research requests, explicit database path |
| `research.public` | Discovery, identifiers, public normalization, prices, activity and on-demand depth | Gamma events/markets/search; CLOB public book, midpoint and last-trade endpoints; Data API v2 open interest |
| `research.history` | Outcome price history | Data API v2 `/v2/prices-history`; CLOB `/prices-history` fallback |
| `research.venues` | Other-venue search, preview, user-confirmed links and cached comparisons (information only) | Adjacent public `/api/v1/public/markets` (Kalshi); Manifold `/v0/search-markets`, `/v0/market/{id}` |
| `research.storage` | Python-owned SQLite access and numbered migrations | Validated research records |
| `research.workspace` | Follow, refresh, research entries, projects, rules and relationships | Research database and public client |
| `research.packets` | Freeze, render and publish packets | Explicitly allowlisted research records; persisted packet snapshots |
| `research.service` | Shared typed operation dispatch | Strict Pydantic request; no arbitrary command, path or legacy-stage field |
| `polyberg.http` | Shared GET-only transport | URLs, query parameters, caller-supplied headers |
| `polyberg.legacy_cli` | Previous CLI argument shapes and implementations | Legacy files and optionally authenticated services |
| Electron research IPC | Spawn a fixed Python namespace with JSON stdin | Validated operation allowlist; main-process database and export locations |
| React `ResearchProvider` | Default empty/followed-market workspace | Research IPC only |
| Lazy `LegacyWorkspace` | Previous portfolio UI | Legacy IPC after explicit per-window selection |

Research never imports account collectors, portfolio loaders, packet/session implementations, or authentication support. The existing Gamma and CLOB collectors import the neutral transport. `polymarket_account` re-exports the transport and error aliases for legacy callers. The previous `polyberg_session_v1` implementation and schema remain unchanged.

## Account inventory and exposure paths

This inventory names paths and roles without reproducing account identifiers or values.

| Existing surface | Account coupling or exposure | Research treatment |
| --- | --- | --- |
| `.env`; CLOB/Polymarket environment variables | Authenticated account reads and cancellation support | Dotenv loads only in legacy; known credential variables removed from research subprocess environment |
| `collectors/polymarket_account.py` | Public personal-position queries; US account snapshots; optional Ed25519 support | No imports or calls from research |
| `collectors/polymarket_clob_auth.py`, `_orders.py`, `_balance.py` | Authenticated balances and open orders | Legacy only |
| `account_normalizer.py`, `paste_import.py`, `loaders.py` | Portfolio, account and order normalization; local overlays | Not imported by research |
| `context/*local*`; `portfolio_current.yaml`, `open_orders.yaml`, `live_state.yaml` | Holdings, cash, watchlists and account state | Never read or migrated by research |
| `live/order_books.*`, `token_map.json`, `session_starter.md` | Resting-order annotations and generated account context | Never read; research fetches public prices independently |
| `live/order_log.jsonl`; ladder targets and execution modules | Order IDs, historical activity and existing cancellation behavior | Isolated legacy features; no new action subsystem |
| `reports/generated/account/` and decision inputs | Raw account caches and pasted model responses | Excluded from research reads and watchers |
| `reports/sessions/`, `latest_session.txt` | Legacy canonical raw account inputs | Separate contract and directories; never a research source |
| Legacy prompts, catalyst logs and screenshots | Can contain account interpretation or private notes | Not included in research exports or examples |
| Account-import test fixture | Previously copied account-shaped sample | Entire payload replaced with deterministic invented data |
| Default legacy tests | Could consume local overlays or changing registry IDs | Two failing assumptions replaced by temporary synthetic context; dual-packet tests use that context |

User-authored research text is preserved, so users control what they write into their own notes and source references. The isolation guarantee excludes upstream *unknown fields* and all legacy sources; it is not a claim that arbitrary user prose can be automatically classified as private.

## Public data decisions

Public identifiers remain distinct: event ID, Gamma market ID, condition ID, question ID, outcome index/ID, CTF token ID, and V2 position/asset ID. Following a single market also retrieves its public parent membership when available, so an event export can identify uncollected siblings. Outcome IDs use `<Gamma market ID>:<public outcome index>`. Labels are retained verbatim and never coerced into YES/NO. Parallel label, price and identifier arrays are joined by their documented indices. V2 selects `positionIds` only when `version` is `v2`; absent V2 IDs do not fall back to CTF IDs. Unsupported versions leave assets unavailable. Pre-versioned responses with explicit CTF arrays are recognized as legacy CTF data. See the [official identifier documentation](https://docs.polymarket.com/market-data/market-details).

Displayed prices, best bid, best ask, midpoint, and last trade are independent fields. The collector visits each available outcome asset. Best bid uses `max`; best ask uses `min`, without depending on book ordering. Missing prices stay missing; incomplete distributions are never rescaled and complementary prices are never manufactured. See the [official pricing documentation](https://docs.polymarket.com/market-data/prices-order-books).

Market `description` is preserved byte-for-byte as a Python string, with a SHA-256 of its UTF-8 representation. Event descriptions remain separate. The collector never invents rules or substitutes event text. Rules and displayed quotes record the actual supplying API URL, including when market data came from an event response. Rules versions include source URLs and established public resolution source/status; retrieval observations retain every successful observation, including unavailable rules. Identical rules versions deduplicate. Changes flag prior annotations for review. Annotation kinds cover conditions, oracle, resolution source, fallback, ambiguity, dispute, measurement period and resolution deadline. Unknowns stay empty. Trading start/end values are explicitly labelled trading dates.

Market activity uses only allowlisted Gamma figures from the payload a refresh already fetches, plus one batched open-interest read. Values that are missing or out of range stay missing. Price history is validated point by point; malformed points are dropped with a warning. The series served is the latest successful retrieval, and its supplying URL is recorded. Book depth is a read-only live view: levels are sorted by price, the top 10 per side are kept, and nothing is stored. The book's market-wide `last_trade_price` is not attributed to an outcome. All viewer data travels in separate models and response keys outside `ResearchPacket`.

Network requests finish before transactional writes. Metadata failure records a failed attempt and preserves the last snapshot and successful retrieval time. Component failures retain historical quotes only for matching outcome assets, with their original retrieval timestamps and explicit warnings. A valid empty book replaces the old book with unavailable best quotes; it does not resurrect old liquidity.

## Other venues

Other venues are read-only context and never a trading or resolution source. Kalshi data comes from Adjacent's free public tier: no key, about a 15-minute delay, and a last-traded price on a 0–100 scale with no bid/ask. The Kalshi adapter takes a swappable source, so Kalshi's own public API can replace Adjacent without changing stored links. Before relying on Adjacent, review its terms of service at https://adjacent.markets/terms; its docs restrict only paid plans (no redistribution or use in a financial product). Kalshi's developer agreement restricts its own API to members' trading. Manifold is public play money.

Matching is deterministic: the copied registry tokenizer plus number overlap and close-date distance. No model is called, and nothing is linked without explicit confirmation. Adapters allowlist fields: Manifold's rich-text `description` object is ignored in favour of `textDescription`; non-http(s) source URLs are dropped; invalid, non-finite or out-of-range numbers stay missing with a warning. Every transport or shape failure becomes a fixed message (status class and a bounded Retry-After at most) and never carries upstream text. Venue reads finish before transactions; a cache hit writes nothing. Venue results travel in separate response keys outside `ResearchPacket`.

## Dependencies

| Layer | Dependencies | Account requirement |
| --- | --- | --- |
| Research persistence and network | Python standard-library `sqlite3`, `urllib`, hashing, JSON and UTC datetime | None; no database service or HTTP SDK |
| Contracts | Pydantic 2 and JSON Schema validation | None |
| Existing compatibility | PyYAML, RFC3339 validator, Windows tzdata | No account dependency; legacy YAML support retained |
| Optional legacy extra | `cryptography>=42` | US authenticated snapshot signing only; lazy import |
| Desktop | Electron, React/React DOM, chokidar, existing TypeScript/Vite toolchain | Research uses public IPC; `js-yaml` remains for the lazy legacy workspace |
| Verification | pytest, Ruff, Vitest, TypeScript | CI installs the legacy extra to exercise existing authentication tests |

No server, model-provider SDK, forecasting engine, trading subsystem, or database dependency was added. There is no change to existing legacy cancellation semantics.

## Verification scope and limits

Hermetic tests use invented market data and deny account imports and dotenv loading in a fresh process. They cover URL host/path parsing, child-contract selection, typed condition IDs, arbitrary outcomes, V2 assets, distributions, unsorted/malformed books, failed and partial refreshes, preserved timestamps, rules changes, sourced verification, archive history, project memberships, relationships, migration rollback, strict schemas, deterministic rendering and incomplete exports. Nested account-field injection sentinels are checked against storage, all exports and diagnostics. GUI tests exercise request rejection, fixed subprocess arguments, credential removal, isolated watchers, workspace access and empty startup. CI runs Python tests/lint and GUI tests/typecheck/build.

Evidence verification remains a manual user action supported by references; it does not independently confirm the source claim. Rules depend on public-source availability. SQLite is local, single-user storage. Refresh and model handoffs are manual. Follow-up priorities: richer source capture, scheduled public refresh, optional quantitative-analysis inputs, Metaculus community forecasts, threshold-ladder and date-distribution normalization for other venues, and an opt-in packet section for venue evidence.

## Relationships, scenarios and hedges (planned: M02–M06)

This extends the research workspace from single markets to *sets* of related contracts. The
questions are: which combinations of outcomes can actually happen, what a set of positions pays
in each, and which cheap position pays where a primary thesis fails. Briefs:
`docs/briefs/M02…M06`. It stays research only: positions are hypothetical, nothing places or
sizes a real order, and `execution_allowed` stays `false`.

### Principles

- **One engine.** Arbitrage and hedging use the same scenario and payoff engine
  (`polyberg/scenarios.py`, pure, no I/O). Guaranteed arbitrage is just the case where the
  minimum net over feasible scenarios is positive. The legacy HEDGE tab moves onto the same
  engine.
- **Only verified logic removes scenarios.** A relationship constrains the scenario set only if
  it is of a deterministic kind (`mutually_exclusive`, `exhaustive`, `implication`) and the user
  has verified it, or if it is derived from two verified measurement specs. A probabilistic or
  hypothesized relationship never becomes a hard constraint; it is shown as context.
- **Payoffs are computed, not labelled.** Opportunity classes (`guaranteed_arbitrage`,
  `full_downside_hedge`, `partial_hedge`, `no_protection`) come from the payoff matrix, never
  from text.
- **No invented probabilities.** Expected value, expected shortfall and probability of loss
  appear only when the user enters scenario probabilities. Otherwise they are explicitly
  unavailable.
- **Executable prices.** Hedge costs walk the live public book (top 10 levels). A candidate
  that the shown depth cannot fill is downgraded. Fees are an explicit, displayed assumption.
- **Account-free.** Research positions are typed in by the user. Real holdings stay in the
  legacy HEDGE tab.

### Relationship classes

Existing kinds keep their names. Each gets a fixed class; no new edge kinds are added.

| Class | Kinds | Effect |
| --- | --- | --- |
| deterministic | `mutually_exclusive`, `exhaustive`, `implication` | Scenario constraint once verified |
| probabilistic | `correlated`, `same_measurement`, `overlapping`, `complementary` | Context only |
| hypothesis | `causal`, `prerequisite` | Context only; a research question |
| context | `related`, `same_topic`, `alternative_deadline` | Context only |

A neg-risk event contributes "exactly one" over its markets when every market in the event is
known, and "at most one" otherwise. A cross-event exclusivity (for example "party finishes 2nd"
vs "party finishes 3rd") is a verified pairwise `mutually_exclusive`.

### Observables

The one new entity is the **measurement spec**: a machine-readable reading of a market's
resolution rule, with a quote of the rule text and the rules version it came from. It records
the source, the metric, the aggregation (sum, max, mean, rolling mean, first passage), the
window, the operator and the threshold. Specs sharing an `observable_key` (for example
`portwatch:hormuz:transit_calls`) are transformations of the same underlying series.
Deterministic rules derive implications between verified, compatible specs (for example a
seven-day total ≥ 22 implies a daily peak ≥ 4). A rules change makes a spec stale until it is
re-verified.

### Deliberately not built

These are out of scope until the work above proves useful:
- a graph database, NetworkX, numpy/scipy or an LP solver (the relationships table already is
  an edge list, and scenario sets are small);
- LLM extraction of specs (the repository has no model integration);
- forecasting of maritime traffic;
- a daily-path constraint solver;
- catalyst-triggered watchlists;
- BigQuery;
- reading account holdings into research.

### Changed by the rates assessment (2026-12-08)

`docs/briefs/RATES-00-assessment.md` moves two items out of the list above:

- **Probabilistic inference and correlation estimation are allowed, with guardrails.** They
  are limited to the conditional rate-decision model:
  - standard library only;
  - transition counts with a stated smoothing, and n shown on every number;
  - pre-registered metrics.

  Their output reaches the scenario engine only when the user adopts it as hedge-study
  scenario probabilities, labelled as statistical. It never becomes a constraint, and it is
  never applied to an incomplete scenario space. Relationship classes are unchanged: a
  statistical dependency stays `correlated` context.
- **Central-bank and election adapters are planned**, now that such markets are followed. The
  first is the Bank of Canada Valet adapter, which is GET-only and attributed. The others follow
  the phased backlog in the assessment.
