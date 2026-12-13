# M1-001 — Polyberg baseline and data-contract audit

## A1 · Checkout and authority

The clean build started at `bd728462b8e0dec7ef17467c1cc4fd316bc46982` on
`feat/m1-001-baseline-audit` in `/tmp/polyberg-m1-001-baseline-audit`. The owner
checkout was on `main` at the same commit as the local `origin/main` ref. Remote
freshness was outside this run. Owner status at entry was `M TODO.md`, with
`uv.lock`, `docs/POLYBERG_BLUEPRINT.md`, `polyberg-M1-001-handoff-v2.md`,
`polyberg-build-plan-v2.md`, and `prompts/M1-001-start.md` untracked. The build
worktree came from the commit. Its seeded SQLite and renders are temporary.

[CLAUDE.md](../CLAUDE.md), the [README](../README.md), the
[interface contract](INTERFACE_CONTRACT.md), and
[review configuration](../.llmcrossreview.toml) apply. No applicable AGENTS.md
was found. The external blueprint identifies the research path, the external
v2 plan supplies D-001–010 and Q-001–003, and the standalone handoff supplies
A1–A5. Its SHA-256 was
`140c603b7217771acbecd125cb0d3baccd6991da87aa8c8db4ae8dd71c88ccac`.

`llmcrossreview --version`, `llmcrossreview items`, `llmcrossreview roles show`,
`llmcrossreview grant list`, and `llmcrossreview review status M1-001` each
exited 0 from the build root. Version 0.1.0 uses `bounded-rounds@1`, base
`origin/main`, and Markdown briefs at `docs/briefs/<ID>.md` in filename
order. Briefs support optional title and role front matter. Review status
comes from the local review ledger. Dependencies and readiness are prose in
this provider. M1-001 is external and unregistered at the baseline, with cycle 1,
round 1 and no role lock. RATES-00 is a separate item.

Codex built the audit. Actual builder model ID and effort were unavailable.
Project roles resolved Claude `opus`, high effort from the local Claude default,
with a 1,800-second timeout. The two listed grants specified `claude-opus-5-5`
high, check-in/cap 3/5 and expiry on December 13 and 14 UTC. Listing confirms
configured terms. Send eligibility and actual invocation require preflight and
authorization on the pinned request.

| Planning IDs | Existing repo evidence and disposition |
| --- | --- |
| D-001, confirmed | CLAUDE.md and the account-free research path govern this audit. The README describes legacy behavior separately. |
| D-002, confirmed | [Rules and snapshots](RESEARCH_STORAGE.md), RATES-00/01, and `research/constraints.py` cover provenance, freshness and verified constraints. |
| D-003, agreed direction | The service dispatch and desktop RPC are existing reuse points for future clients. MCP and a shared catalyst graph remain future scope. |
| D-004, confirmed preference | The existing book minimum and fee schedule have separate purposes. Market reward configuration is a contract gap described below. |
| D-005, agreed direction | RATES-00 and the existing context and affected-market paths supply background. Dated releases and economic links require their own evidence. |
| D-006, proposed | Numbered SQLite migrations and application traversal are established. The MCP adapter choice remains open. |
| D-007, proposed | `Workspace.refresh` is on demand, with bounded per-read timeouts and open-interest batching. Wider batch refresh is future work. |
| D-008, proposed | Authenticated remote transport, client adapters and exposure decisions remain open. |
| D-009, proposed | The interface contract and frozen packet tests are compatibility anchors. A board and packet can read different refreshes. |
| D-010, proposed | RATES-01 defines representative-bucket arithmetic. Conditional economic forecasts remain hypotheses. |

These D-IDs are planning aliases. The inspected repo evidence uses brief and
milestone IDs such as RATES-00, RATES-01 and M05.

## A2 · Reproduction and checks

Setup used `uv venv --python 3.12 .venv`, then
`uv pip install --python .venv/bin/python -e '.[dev,legacy]'` at the root, and
`npm ci` in `gui/`, all exit 0. Python 3.12.13, SQLite 3.53.1, Pydantic
2.14.4, jsonschema 4.26.0, PyYAML 6.0.4, ruff 0.17.7 and pytest 9.2.0 were
observed. Node 22.23.5 and npm 11.13.0 installed the locked Electron 45.0.0,
Electron Vite 6.0.0, Vite 8.3.5, TypeScript 5.9.3, Vitest 5.0.5 and React
18.3.1. Python import and executable checks resolved
`src/polyberg/__init__.py` and `.venv/bin/python` inside the build. GUI
package resolution pointed to its `gui/node_modules`. The Electron repo
resolver, tested through CommonJS with its actual source dirname, returned the
build root. A direct Node TypeScript import under `node -e` instead supplied
`__dirname=.` and exited 1. That probe used a different module context from
Electron. The desktop suite and build passed. `npm ci` reported 13 advisories
in the existing dependency graph.

| Baseline command | CWD | Expected | Observed |
| --- | --- | --- | --- |
| `.venv/bin/ruff check src tests` | root | Lint passes | Exit 0, all checks passed |
| `.venv/bin/pytest -q` | root | Python suite passes | Exit 0, 1015 passed |
| `npm test` | gui | Desktop suite passes | Exit 0, 18 files and 166 tests passed |
| `npm run typecheck` | gui | Node and web checks pass | Exit 0 |
| `npm run build` | gui | Main, preload and renderer build | Exit 0, all three built |

Use the committed [diagnostic test](../tests/test_m1_001_baseline.py) from the
build root. It creates a database under pytest's temporary directory, seeds
project membership, freezes the clock and routes public HTTP to synthetic
Gamma, CLOB and Data fixtures. The test invokes CLI `main()` with a fresh
database connection for each operation. It exercises `--db <temp-db> research
refresh --project boc-path`, `research rate-board --project boc-path`,
`packet build --project boc-path --output-dir <temp-export>` with and without
`--context`, and `packet render <packet-id> --output-dir <temp-rerender>`.
Each invocation asserts exit 0. The four command shapes were checked with
`.venv/bin/python -m polyberg.cli` and the corresponding subcommand
`--help`. The fixture uses synthetic IDs and rules throughout.

```sh
.venv/bin/pytest -q tests/test_m1_001_baseline.py tests/test_research.py tests/test_research_rates.py tests/test_research_viewer.py tests/test_research_context.py tests/test_rates_evidence.py
```

Expected and observed were 15 successful refreshes and an empty failure list,
90 CLOB reads, one open-interest batch, three ordered meetings (801/802/803)
with five nonempty Yes buckets each, and checksum-verified v1 and v2 exports.
For synthetic market 910 in January, Yes asset 91010 had bid 0.29, ask 0.31,
and endpoint midpoint 0.30. The board chose that midpoint. Its market
observation and the packet snapshot both read 12:00 UTC. A 13:00 refresh
advanced the board while both frozen renders retained their hashes and
byte-identical output. The targeted suite exited 0 with 175 passes. The
fixture gives no historical or current assurance about the December 9
capture, current BoC event IDs, rules, eligibility or live provider behavior.
The optional live smoke was omitted. The reported real-world symptom was
unspecified and remains unreproduced. The seeded offline path passed.

## A3 · Data contracts

Provider references in this section were checked on 2026-12-13 UTC.

- **Identity.** [CLI](../src/polyberg/cli.py) calls `service.dispatch`, then
  `Workspace.refresh` selects project markets and re-resolves each by Gamma
  market ID. [PublicClient](../src/polyberg/research/public.py) checks the
  requested ID, loads parent context when available, and normalizes the
  provider condition and question IDs separately. For fixture event 801,
  market 910 has a hex condition derived from 910, outcome IDs `910:0` and
  `910:1`, and assets `91010` and `91011`. `market_identity` aligns
  `outcomes`, `clobTokenIds` and `positionIds` by index. The code selects
  CTF tokens for v1, position IDs for v2, and leaves the asset unavailable
  for unknown protocols. An explicit token array is how it recognizes
  pre-versioned v1. Existing tests exercise the v2 mapping. Provider docs
  distinguish Gamma market ID, condition, outcome assets and the position
  systems. The BoC fixture exercises the v1 branch. [Gamma events](https://docs.polymarket.com/api-reference/events/get-event-by-id), [market details](https://docs.polymarket.com/market-data/market-details).
- **Books and quote units.** The public CLOB `GET /book` receives the outcome
  asset as `token_id`. Its documented response carries `asset_id`, `market`,
  `timestamp`, `hash`, decimal-string prices and sizes, `tick_size` and
  `min_order_size`. Prices quote collateral per share and sizes count
  outcome shares. `collect_quotes` checks a returned asset when supplied and
  does not cross-check the response's condition field. It parses floats,
  takes max bid and min ask independent of ordering, and retains price
  extrema without sizes. It keeps the upstream timestamp as a string and
  stamps retrieval independently. The test timestamp `1797076799000` is
  synthetic. The REST schema gives a string and does not establish a unit
  guarantee. Midpoint and last trade are separate endpoint reads. The
  viewer's `order_book` omits sizeless levels, sorts bids down and asks up,
  returns at most ten per side with cumulative sizes, and writes nothing.
  It parses tick and order minimum as floats and derives its own midpoint
  only with both sides. Exact source decimal precision and full depth do
  not survive refresh. The API supplies arrays, but a guarantee of complete
  upstream depth or exact timestamp units remains unverified. [Order book](https://docs.polymarket.com/api-reference/market-data/get-order-book), [prices and books](https://docs.polymarket.com/market-data/prices-order-books).
- **Failures and persistence.** A one-sided reply leaves the missing quote
  null and emits an incomplete-book warning. Crossed extrema carry a
  warning. Malformed or mismatched books produce a fixed unavailable message.
  [Workspace](../src/polyberg/research/workspace.py) records attempts and
  keeps the prior snapshot after a metadata failure. On a missing component
  timestamp, `_retain_quotes` can copy the preceding component when asset
  identity matches, retaining its original observation time and warning.
  [SQLite migrations](../src/polyberg/research/storage.py) currently reach
  version 7. `market_snapshots` holds immutable identification/retrieval
  provenance, `outcome_quotes` stores allowlisted `Quote` JSON keyed by
  snapshot and outcome, and `rules_versions` / `rules_observations`
  keep verbatim text and provenance separately. Neither raw book levels,
  source decimals, book hashes, tick size nor reward config are in
  `Quote`. Existing tests cover identity mismatch, crossed books,
  retained timestamps, immutability and rollback on failed migration.
- **Batching and limits.** Refresh reads individual books and price
  components. One Data API v2 `/v2/oi` request per chunk of up to 20 distinct
  condition IDs supplies activity. Missing rows get an explicit unknown
  warning, while a malformed response or request failure warns for the chunk.
  CLOB offers a separate read-only `POST /books` taking token IDs. Polyberg's
  current research HTTP client supports GET and does not use it. Provider
  docs list sliding limits with throttling, including 1,500 requests per
  10 seconds for `/book`, 500 for `/books`, and 800 for Data v2 overall.
  The reviewed batch documentation did not settle omission, ordering,
  mixed-validity behavior, or a request-array cap. Those need contract
  evidence before M1-005. [Batch books](https://docs.polymarket.com/api-reference/market-data/get-order-books-request-body), [rate limits](https://docs.polymarket.com/api-reference/rate-limits).
- **Rewards.** The public CLOB market rewards endpoint is scoped by condition
  ID and documents minimum size, max spread and token metadata plus
  paginated present and future configs with asset address, date window,
  daily rate and total. `sponsored=true` folds sponsorship into the daily
  rate. The active-config endpoint is a separate paginated view. The rewards
  program describes qualifying sizes in shares and distance from an
  adjusted midpoint in cents. Keep the payout asset with the rate and
  distinguish per-day allocation from a window total. The book's
  `min_order_size` and Gamma's taker-fee schedule serve other purposes.
  No research reward fetch, persisted reward observation or packet/board
  reward field was found. An absent row alone cannot prove inactivity
  without validated scope, pagination and endpoint semantics. Current BoC
  values, empty/mixed result behavior, date boundary behavior, and exact
  payout-asset normalization remain unverified. Eligibility is separate
  from earnings. [Current rewards](https://docs.polymarket.com/api-reference/rewards/get-current-active-rewards-configurations), [market rewards](https://docs.polymarket.com/api-reference/rewards/get-raw-rewards-for-a-specific-market), [reward program](https://docs.polymarket.com/programs/liquidity-rewards).
- **Packet and board.** [Packets](../src/polyberg/research/packets.py)
  freeze an allowlisted view into `packet_snapshots` and rehash on
  load. The manifest validates all four files and the snapshot hash.
  [Rate board](../src/polyberg/research/rates.py) reads the latest eligible
  snapshot by parsed retrieval time with a snapshot-ID tie break, and
  resolves Yes from that snapshot. It chooses a non-retained midpoint, then
  a non-retained displayed price. Its emitted retrieval time is the
  snapshot time. The board normalizes a complete set of priced buckets
  into representative basis-point expectations. It can sum expectations
  across meetings. Joint odds would require a dependence model.
  [Desktop RPC](../gui/src/main/ipc/research.ts) invokes the same CLI
  dispatcher with its own resolved database path. [RateBoard](../gui/src/renderer/src/research/RateBoard.tsx)
  consumes `rate_board`. Current board reads and frozen exports have no
  shared immutable board ID. Existing context tests cover verified
  constraints separately from hypotheses. The synthetic smoke does not
  assert current exactly-one or at-most-one groups for real BoC events.

## A4–A5 · Compatibility, decisions, and scope

| Question | Disposition |
| --- | --- |
| Q-001 | The pinned checkout and instructions are established. M1-001 uses the external handoff and existing review policy. The seeded baseline is healthy. A concrete real-world defect still needs a failing scenario or safe reproducible evidence. |
| Q-002 | Existing persistence retains identity, quote extrema and times, with no depth and reward observations. Durable depth and rewards require additive storage or a separately specified evidence store. The current SQLite migration path can support additive tables without changing packet v1/v2 shapes. Shipped schema and interfaces are unchanged. |
| Q-003 | Public references establish the core IDs, book and reward fields, and documented throttles. Exact live BoC protocol/field behavior and the batch, timestamp and missing-result guarantees above remain open. Resolve relevant facts before depending on them in M1-003–005. |

M1-002 is N/A for the reproduced offline refresh → packet/board path.
Depth and rewards are scoped enhancements under M1-003 and M1-004.
If the owner supplies a reproducible failing input, choose one blocking defect
and retain that input as the pre/post repair regression. Multiple independent
defects need separately approved scope. M1-005 depends on the depth and
reward contracts and validated partial-result semantics. M1-006 depends on
coherent refresh identity and an approved compatible output shape.

Before a future storage change, test upgrade from a copied schema-7 database,
unchanged old frozen hashes and existing GUI/RPC payloads, missing depth and
rewards on older snapshots, rollback on a deliberately failed transaction, and
restore from a pre-upgrade copy. Opening a newer schema with an older binary
may be refused. Use backups for rollback rather than assuming downgrade support.

The implementation diff consists of this note and one synthetic diagnostic
test. The configured gates apply unchanged to the implementation commit.
Per-round settings, gate receipts, dispositions and merge-check are recorded
by the separate review workflow and reported against that commit.
