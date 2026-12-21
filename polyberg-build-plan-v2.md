# Polyberg — catalyst-aware research infrastructure

> **M1 status · 21 December 2026**
> M1-001 through M1-005 landed in [#26](https://github.com/mcleblanc711/polyberg/pull/26), [#28](https://github.com/mcleblanc711/polyberg/pull/28), [#27](https://github.com/mcleblanc711/polyberg/pull/27), [#29](https://github.com/mcleblanc711/polyberg/pull/29) and [#30](https://github.com/mcleblanc711/polyberg/pull/30), respectively. The [baseline audit](docs/M1-001-baseline-audit.md) records the M1-001 result.
> M1-006 landed in [#31](https://github.com/mcleblanc711/polyberg/pull/31) on 21 December 2026. The implementation at `89b58c2` passed local review and merge-check. The December 13 local sample covered 15 markets and 30 books with partial rewards. Its generated files live under the gitignored `reports/research/m1-boc-20261213T205205Z/` directory.
> The original M1 readiness labels and launch instructions below are historical. Review the M1 evidence before moving on to catalyst design.

**Draft build plan · 2026-12-12 · Revision 2: GPT builder / Claude reviewer · Owner review required before backlog export**

## 1. Project brief

### Current state (evidence, not a repository audit)

Polyberg is a Polymarket-focused research project with a previously demonstrated `boc-path` research packet and rate board. The December 9 packet retained market IDs, verbatim resolution rules, rule hashes, timestamps, top-of-book quotes, verified outcome constraints and a provenance appendix. It distinguished context relationships from constraints. The rate board normalized price buckets for expected rate changes and explicitly did not produce joint probabilities. The owner reports that Polyberg currently needs fixing; neither the failure nor the current checkout has been examined for this plan.

The December 11 trading discussion required manual screenshots of January, March and April depth and manual confirmation of reward minimum sizes (20 shares in the discussed March market; 50 in the discussed April market). Those observations are dated examples, not permanent market configuration. The manual workflow exposed gaps in the research packet: full depth, market-specific rewards, refreshed snapshot identity, catalyst links, portfolio context and repeatable research across clients.

### Desired outcome

Polyberg owns market evidence, typed relationships and dates to watch. AI clients consume the same versioned research state instead of recreating it from screenshots and context dumps. The initial vertical slice is the Bank of Canada January/March/April 2027 project; the architecture must not hard-code central-bank-specific assumptions into generic market data or graph primitives.

Owner-visible success: from a supported client, ask **“What information could invalidate my March BoC thesis, when does it arrive, and what is the current executable market depth?”** Receive sourced catalysts, distinct January-to-March dependency hypotheses, verified outcome constraints, dated quotes and reward parameters; be able to trace each claim to a snapshot or source. The same graph and evidence must be available to Claude Code, Codex, Claude Web and, if the account/integration permits, ChatGPT Web. A visual graph and dates-to-watch view should support the same inquiry without an LLM.

### Scope boundaries and preserved behavior

- Preserve existing packet/rate-board CLI and output semantics, rule provenance, verified constraints and freshness warnings; version additive changes and document compatibility rather than silently changing them.
- Polymarket only for this build. No order placement, cancellation, signing, wallet private keys, autonomous trading or automatic trade execution. Public market data first; private portfolio access is a separate explicit decision.
- Keep Polyberg the source of truth. MCP is a thin adapter over application services, not a replacement database, separate scraper or second research system. Sites, if useful, is an optional adapter/interface, not the core backend.
- Do not make a new graph database, streaming pipeline, AI forecasting engine, calibration platform or full frontend a prerequisite for the first milestone. No unsupported claims about reward earnings, order fills, causality or exact queue position.
- Do not promote tentative macroeconomic links into logical constraints; an exactly-one group must be verified, and an augmented event may only establish at-most-one. Each meeting measures its own scheduled rate change. Expected changes can be summed; joint probabilities require a dependence model.

## 2. Decision register

IDs below are **proposed new planning IDs**, not existing repository decision records. The first task must map them to existing IDs if present, retaining a traceable alias rather than silently replacing records.

| ID | State | Decision / rationale | Source | Affects |
|---|---|---|---|---|
| D-001 | Confirmed | Polymarket-only, manual trading; agent tools must be read-only. Avoid introducing execution and signing risk. | Dec 11 discussion; project brief | All |
| D-002 | Confirmed | Preserve rule-derived constraints separately from hypothesis/evidence links; respect date vintages and provenance. | Project files 01, 04, 00; context dump §§3, 10, 15 | M1–M7 |
| D-003 | Agreed direction | Polyberg is shared research infrastructure; cross-client MCP plus graph/catalysts are central to the desired product. | Dec 11 17:50–17:52 conversation | M2–M6 |
| D-004 | Confirmed preference | Ask for or retrieve reward minimum shares, eligible spread and reward pool; eligibility is an optimization, not a fixed order size or trading rule. | Dec 11 13:19–13:27 conversation | M1, M3 |
| D-005 | Agreed direction | Dates to watch and links from releases/earlier meetings to affected markets; avoid interpreting dates alone as proof of economic causation. | Dec 11 17:52 conversation; project action book | M2, M4 |
| D-006 | Proposed | Retain existing storage and use typed tables/application traversal initially; FastMCP or standard Python MCP SDK as a thin adapter if compatible. No graph DB migration by default. | Brainstorm; repo not inspected | M2, M3 |
| D-007 | Proposed | Use explicit on-demand batched public REST refresh first; stream ingestion and long-term retention deferred. | Scope/complexity recommendation | M1, M7 |
| D-008 | Proposed | Use local stdio first, authenticated remote transport later; separate public and private permissions; Sites adapter only if proven possible. | Brainstorm; client compatibility not verified | M3, M5, M6 |
| D-009 | Proposed | One canonical snapshot contract and one graph service across CLI, MCP and UI. Preserve raw source data within existing storage conventions, do not expose secrets. | Design recommendation | M1–M6 |
| D-010 | Proposed | Illustrative conditional forecasts are versioned hypotheses, not default probabilities; no inference from marginal market prices alone. | Context dump §§10, 11 | M2, M7 |

### Blocking decisions and investigations

| ID | Decision / uncertainty | What resolves it | Blocks |
|---|---|---|---|
| Q-001 | Which checkout, current failure, instructions, backlog format and review settings are authoritative? | M1-001 repo audit; owner identifies intended branch only if local evidence conflicts. | M1-002–006; formal export |
| Q-002 | Does the existing persistence/API shape retain depth and reward metadata? Is a migration necessary? | M1-001 records actual schemas, callers and sample responses; owner approves any breaking migration or destructive retention policy before implementation. | M1-003/004 if breaking changes required |
| Q-003 | Public reward endpoints/units, token identity and API version; rate limits and partial-response semantics? | M1-001 read-only endpoint/client investigation and sanitized fixtures; unavailable fields stay explicitly unknown. | Affected M1 branches if no reliable contract |
| Q-004 | Which catalyst sources and refresh ownership are authoritative? | M2 design spike: official release calendars (BoC/StatsCan for pilot), source URLs, timezone/date precision, correction handling; owner approves ingestion scope. | M2 automated ingestion; not manual verified seed |
| Q-005 | Local graph schema and service compatibility; frontend framework? | M2 schema proposal and M4 framework check against repo; owner approves new dependency or schema migration. | M2 persistence / M4 UI respectively |
| Q-006 | Remote host, authentication, client OAuth compatibility, public reachability, allowed users and exposure of private research/positions? | M5 threat model and connectivity proof; owner explicitly approves exposure and credential strategy. | Remote deployment and external clients; not local MCP |
| Q-007 | Can this account install a Sites-hosted plugin that securely reaches Polyberg? Can Dottie access it? | M6 minimal proof with non-sensitive data; check current official docs and account controls. Owner approves any hosting cost or external exposure. | ChatGPT Web/Dot integration only |
| Q-008 | May agents persist notes/forecasts or access portfolio data? | Owner chooses read-only vs separately authorized research-only writes and privacy model. Until then import manually and keep public read-only tools. | M7 shared writes/private portfolio integration |

No decision is required to start M1-001. If an investigation cannot resolve a blocking fact, document the alternatives, evidence and owner question; do not guess a schema, API field or deployment entitlement.

## 3. Milestone map

Later milestones are intentionally outline-level: create branch-level specs only after earlier interfaces stabilize. IDs are stable even if optional work is deferred.

| Milestone | Prerequisites | Observable outcome and exit check | Owner checkpoint / go-ahead |
|---|---|---|---|
| **M1 — Reliable market evidence** (next) | None | From a clean checkout, offline fixtures reproduce a BoC event refresh and packet containing full Yes/No depth, precise timestamps, reward config/unknown states, and explicit partial/stale status. A live read-only smoke run if available verifies the adapter; otherwise documented blocker, not a claimed live pass. Existing rule/rate-board regressions pass. | Review baseline, approve migrations if needed, review sample packet and test evidence. |
| **M2 — Typed market/catalyst graph** | M1 | Persist/query a pilot graph linking Jan/Mar/Apr meetings, contracts, dated CPI/employment/GDP releases, verified outcome groups and conditional hypotheses. Query March's upstream catalysts with source and date precision; contradictions and unverified dates remain marked; a hypothesis cannot prune payoff scenarios. | Approve ontology, source policy, date correction and storage choices. |
| **M3 — Local MCP vertical slice** | M1, M2 | Standard local MCP server exposes existing services: event/books/rewards, rate board, graph neighborhood and upcoming catalysts. Test from both Claude Code and Codex on the same frozen snapshot; matching IDs/values, stale/error handling, no trading/private-secret tools. | Approve tool schemas, response limits and dependency; inspect client transcripts. |
| **M4 — Graph + dates-to-watch view** | M2 | On a small BoC graph, click March to see January dependencies and direct/indirect catalysts; switch to a date-sorted calendar/list and inspect source/provenance, node status and affected markets. Verify filtering, empty/error states and parity with service queries. | Approve UI scope/framework; no portfolio overlay without permission/data contract. |
| **M5 — Authenticated remote MCP / Claude Web** | M3 | Read-only remote HTTPS endpoint, authenticated allowed-client request succeeds; unauthorized requests fail; Claude Web smoke test retrieves same snapshot/graph results. Verify rate limits, logs without secrets, rollback/disable procedure. | Explicit approval of host, authentication, permitted data, remote exposure. If unsupported, local milestone remains valid. |
| **M6 — ChatGPT Web adapter experiment** | M3, M5 (or owner-approved equivalent secure endpoint) | Prove one public read-only tool (e.g. `get_rate_board`) via current supported account path. If Sites works, expand to the same graph/books tools and verify parity; if it doesn't, produce reproducible limitation and retain markdown/JSON packet fallback. Record Dot support separately as verified/unsupported/unknown. | Decide whether to proceed with Sites, native remote MCP, or fallback; no subscription upgrade assumed. |
| **M7 — Shared research and scenario intelligence** | M2, M3 | Versioned source-linked forecast notes and conditional scenarios, with model/snapshot identity, no accidental promotion to deterministic rules. Demonstrate March scenario payoffs using fixtures; if authorized, compare forecasts and calibration on resolved markets, optionally overlay manually imported portfolio/action book. | Decide writes, private-data access, history retention, analytics scope; calibration/streaming are stretch work. |

M4 and M5 can proceed in parallel after their respective prerequisites, if they share only stable service interfaces. M6 is a feasibility experiment, not a dependency for the rest of Polyberg.

## 4. M1 backlog — branch-sized items

Status terms here are planning readiness, **not** repo workflow statuses. `Ready` means safe to start; `Waiting` means prerequisite or decision must be resolved. Sizes are relative (S = small, M = moderate); a branch should remain independently reviewable. If the audit discovers multiple independent failures, split the repair rather than inflating a branch.

### Model selection and effort policy (owner preference, 2026-12-12)

**Codex/GPT builds; Claude Code/Claude independently reviews.** This explicitly supersedes the original template's suggested Claude-builder/Codex-reviewer pairing. The recommendations below are workload-based defaults, not claims of measured Polyberg performance or account-specific availability.

| Model | Role | When to use |
|---|---|---|
| GPT-6.2 Sol (`gpt-6.2-sol`) | Default builder | Medium for audit, bounded repair and narrow API adapters; high for cross-layer output or difficult debugging. |
| GPT-6.3 Astra (`gpt-6.3-astra`) | Escalated builder | High for persistence/compatibility boundaries and failure-prone orchestration, if available in Codex. |
| Claude Sonnet 5.5 (`claude-sonnet-5-5`) | Routine independent reviewer | High for small, bounded changes with strong regression evidence. |
| Claude Opus 5.5 (`claude-opus-5-5`) | Critical independent reviewer | High for root-cause audits, storage contracts, concurrency/recovery, quantitative correctness and security-sensitive changes. |

Start with the assigned effort. Escalate to high or extra-high (where supported) only for unresolved diagnostic ambiguity, a difficult approved migration or repeated reproducible failures; do not use maximum effort indiscriminately. If Astra is unavailable, use GPT-6.2 Sol at high; if Opus is unavailable, use Sonnet at high and explicitly record the substitution. If the local model picker lacks these IDs, use the closest available model in the same family at the recommended supported effort, recording the actual model and effort. Preserve cross-family independence; never substitute GPT as its own independent reviewer. Record the model/effort actually used for each build and review round. The original acceptance criteria and gates do not change when models change.

Model names and general workload guidance checked against official [OpenAI model selection](https://developers.openai.com/api/docs/guides/model-selection), [OpenAI model catalog](https://developers.openai.com/api/docs/models) and [Anthropic model overview](https://platform.claude.com/docs/en/models/overview) on 2026-12-12. Availability in the owner's Codex/Claude Code sessions and reverse-role support in the installed `llmcrossreview` configuration remain unverified. The first audit must check those capabilities and standing grants; do not invent configuration fields, bypass restrictions or silently revert to the old pairing. If automatic reverse-role review is unsupported, report the blocker and seek approval for a pinned-commit manual independent Claude review or a separate configuration change before claiming completion.

### M1-001 — Establish reproducible baseline and data-contract audit

- **Milestone / priority / size:** M1 / P0 / S–M.
- **Outcome/scope:** One reviewable diagnostic artifact and minimal reproducible fixture/smoke harness if needed. Identify repo conventions, current refresh/packet/rate-board path, failure(s), real storage and data contracts, reward sources, test gates. No production repair, migration, new MCP/graph code or architecture replacement.
- **Dependencies/readiness:** None; **Ready**. Resolves Q-001 and investigates Q-002/003. If actual checkout is missing, record blocker; do not fabricate findings.
- **Acceptance / verification:** (1) Report pins checkout commit/branch and working tree state, links actual instruction/config/spec files or records absence. (2) Run documented gates and representative BoC path where safe; record exact commands, exit codes, expected vs observed behavior, and environment/network requirements. Reproduce failure offline where feasible or provide precise evidence why not. (3) Trace event→market→token/outcome→book→snapshot→packet/board, plus reward-source options and current identity/units/error semantics, with paths and sanitized sample/fixture references. (4) Identify smallest bounded fix or demonstrate baseline is healthy, map existing decisions/backlog, recommend dependency/migration choices, and state blocked items. (5) Changed files limited to diagnostics/docs/tests/fixtures; no secrets, trading or unrelated modifications. A documented failing baseline is a valid diagnostic outcome, not proof the product is repaired.
- **References:** D-001/002/004/007/009; Q-001–003; packet and reading guide.
- **Builder / reviewer:** Codex — **GPT-6.2 Sol (`gpt-6.2-sol`), medium** / Claude Code — **Claude Opus 5.5 (`claude-opus-5-5`), high**. Efficient repo tracing; independent reviewer challenges diagnosis, reproductions and hidden prerequisites.
- **Review focus:** Falsify claimed root cause, verify commands and scope, check that unknowns are labeled and no prior behavior is accidentally changed.

### M1-002 — Restore the minimal BoC evidence path

- **Milestone / priority / size:** M1 / P0 / S–M (bounded by audit).
- **Outcome/scope:** Fix the single blocking defect selected from M1-001 needed for refresh→packet/board smoke path. Include the regression test. If the baseline is already healthy, satisfy this dependency by recorded N/A evidence; no unnecessary branch. If multiple independent defects block the path, stop and split this gate into separately approved stable child IDs before building subsequent items; keep M1-002 as the gate and record child dependencies.
- **Dependencies/readiness:** M1-001; **Waiting**, actual defect and scope unknown. Q-001 and any relevant Q-002/003 decisions.
- **Acceptance / verification:** (1) Named regression reproduces pre-fix failure and passes post-fix. (2) Existing offline BoC refresh and rate-board/packet path passes with correct IDs/rules and valid timestamps; gates run. (3) No unrelated changes; if external outage prevents live validation, show fixture proof and record live limitation. (4) Any changed persistent contract has an approved compatibility and recovery test; otherwise unchanged.
- **References:** D-001/002/009; M1-001 audit.
- **Builder / reviewer:** Codex — **GPT-6.2 Sol, medium** / Claude Code — **Claude Sonnet 5.5 (`claude-sonnet-5-5`), high**. A single bounded fix with regression proof; escalate builder to Sol high and reviewer to Opus 5.5 high if the audit reveals a difficult compatibility boundary.
- **Review focus:** Verify fix addresses root cause rather than swallowing errors or masking stale prices; check backwards compatibility.

### M1-003 — Preserve full order-book depth per snapshot

- **Milestone / priority / size:** M1 / P0 / M.
- **Outcome/scope:** Extend the existing adapter/storage/service to retain full bid/ask ladders for requested outcomes, with price, quantity, token identity, tick size when known, provider and acquisition timestamps. Separate raw response from normalized representation. No new data store or historical streaming.
- **Dependencies/readiness:** M1-001, M1-002; **Waiting**; Q-002/003 must be resolved for book contract, owner approval for breaking migration.
- **Acceptance / verification:** (1) Sanitized fixture with multiple levels per side, empty levels, one-sided book, and non-cent tick if supported round-trips without loss of valid source levels or identity. (2) Bids descending/asks ascending; best quote, spread and midpoint agree with source levels; unavailable side yields null/incomplete state, never a fabricated zero/midpoint. (3) Timestamp and snapshot lineage survive persistence/retrieval; source vs retrieval time not conflated. Decimal precision is preserved; bad/duplicate levels handled by documented policy and tested. (4) Legacy packets/readers work or explicitly report unavailable depth; if migration needed, test upgrade on copy, rollback/recovery and old snapshot handling. (5) Offline tests/gates plus optional public live smoke report.
- **References:** D-001/002/007/009; Dec 11 screenshots and `04-reading-polyberg-output.md`.
- **Builder / reviewer:** Codex — **GPT-6.3 Astra (`gpt-6.3-astra`), high** / Claude Code — **Claude Opus 5.5, high**. Persistence, identity, decimal precision and compatibility deserve stronger reasoning; use Sol high if Astra is not available.
- **Review focus:** Detect reversed sides, lost levels, incorrect token mapping, zero/unknown conflation, rounding and migration data loss.

### M1-004 — Retrieve market-specific liquidity reward configuration

- **Milestone / priority / size:** M1 / P1 / S–M.
- **Outcome/scope:** Add a read-only adapter and service for verified minimum qualifying size, maximum qualifying spread (with units), reward pool/rate and applicable window, market identity, source, retrieval time and explicit unknown/inactive status. Do not promise payout or force share sizing.
- **Dependencies/readiness:** M1-001, M1-002; **Waiting**; Q-002/003 for reward contract. Can parallel M1-003 only if files/schema migrations do not conflict.
- **Acceptance / verification:** (1) Fixtures for distinct minimums (20 vs 50 illustrative), active rewards, confirmed no rewards, and missing/failed/stale response are distinguishable. (2) Values and units map from documented source fields; daily vs other period and midpoint spread units verified, never guessed. (3) Reward metadata tied to correct market/outcome scope and retrieval timestamp; outdated config not treated as current. (4) Existing service behavior and gates pass; absent rewards never break book refresh. (5) No authenticated wallet/reward earnings or trading endpoints added.
- **References:** D-001/004/007/009; Q-002/003; Dec 11 reward discussion.
- **Builder / reviewer:** Codex — **GPT-6.2 Sol, medium** / Claude Code — **Claude Sonnet 5.5, high**. Narrow adapter with source-grounded fixtures; reviewer scrutinizes units, reward scope and unknown states.
- **Review focus:** Verify reward scope, units and unknown/inactive distinctions against source; ensure no false claims that all buys/sells qualify.

### M1-005 — Coherent batched event evidence refresh

- **Milestone / priority / size:** M1 / P0 / M.
- **Outcome/scope:** Refresh the existing event/project selection through the canonical services using bounded batching (native batch if supported, otherwise bounded requests). Associate metadata, outcomes, books and rewards with one evidence refresh ID plus per-component timestamps and completeness. Preserve prior last-good evidence without claiming it is fresh.
- **Dependencies/readiness:** M1-003, M1-004; **Waiting**; Q-003 (batch/limit semantics). No new scheduler or stream.
- **Acceptance / verification:** (1) Fixture with multiple meetings/outcomes produces one refresh manifest listing expected and fetched IDs and all component status/times. (2) Partial success, throttling and malformed response tests demonstrate bounded retry/timeout behavior, missing components, explicit prior-snapshot fallback provenance; no silent partial success. (3) Repeated requests do not duplicate snapshot identity accidentally or overwrite immutable previous evidence; refresh IDs distinguish distinct observations. (4) Test consistency across packet/rate-board selection and existing constraints, including at-most-one April case. (5) Document how to rerun and recover after a failed refresh; gates pass.
- **References:** D-001/002/007/009; `00-SEND-THIS-boc-pre-decision.md`; M1-003/004 contracts.
- **Builder / reviewer:** Codex — **GPT-6.3 Astra, high** / Claude Code — **Claude Opus 5.5, high**. Cross-component consistency, partial failures, retries and recovery are failure-prone; use Sol high if Astra is unavailable.
- **Review focus:** Falsify false atomicity, unbounded retries, mismatched tokens, silent stale fallback and accidental constraint promotion.

### M1-006 — Depth- and reward-aware research packet

- **Milestone / priority / size:** M1 / P0 / M.
- **Outcome/scope:** Add an opt-in/versioned packet view exposing normalized ladders, best bid/ask, cumulative depth/notional, size-specific executable VWAP or insufficient depth, empty tick levels, displayed size ahead at price (not actual queue rank), reward configuration/status and provenance. Preserve prior packet and rate-board semantics. Keep calculations deterministic; no order suggestions/execution or numerical macro forecast engine.
- **Dependencies/readiness:** M1-005; **Waiting**; Q-002 if output schema compatibility needs owner approval.
- **Acceptance / verification:** (1) Golden fixture verifies multi-level buy/sell VWAP, cumulative quantities/notional, insufficient depth, gap ticks, and correct handling of empty side; arithmetic agrees with manually checked examples. (2) Packet identifies all component source/retrieval timestamps, refresh ID, stale/missing states and quote type, and distinguishes raw vs derived values. (3) Reward threshold and max spread displayed with units and unknown cases; any optional eligibility estimate is explicitly conditional and not a payout promise. (4) Existing packet/board regression proves rules, hashes, constraints and expectation semantics unchanged; frozen packet can be regenerated from stored snapshot without live network. (5) Owner can inspect sample BoC packet and independently locate underlying levels without screenshots. Gates pass; live validation noted separately.
- **References:** D-001/002/004/009; reading guide; December 11 screenshots and order-reset discussion.
- **Builder / reviewer:** Codex — **GPT-6.2 Sol, high** / Claude Code — **Claude Opus 5.5, high**. Deterministic calculations, provenance and external output compatibility require careful implementation and independent arithmetic verification.
- **Review focus:** Recalculate arithmetic independently; check no false precision about queue position, freshness, reward eligibility or executable prices.

### Dependency and coordination check

```
M1-001 → M1-002 → M1-003 ─┐
                 └→ M1-004 ─┴→ M1-005 → M1-006
```

All referenced item IDs exist and precede their dependents; no cycles. M1-002 may be N/A only with audit evidence. M1-003 and M1-004 can run in parallel after M1-002 if their shared schema, adapter registry, fixture and export interfaces are agreed; if they touch the same migration or service contract, serialize them and record the dependency before branch creation. M1-005 owns orchestration, not book/reward parsing; M1-006 owns presentation/derived analytics, not storage. Avoid parallel changes to common migrations or golden packet fixtures. A newly discovered prerequisite must be recorded before `next` can select a blocked item.

## 5. Review workflow and checkpoint

For each implementation item: inspect repo instructions and configured gates; build only the approved branch scope; record what shipped, exact checks actually run, deliberate choices, remaining risks, and blocked checks. Use the configured `llmcrossreview` workflow, if present, to prepare a request pinned to the implementation commit and send it to the independent reviewer. Codex/GPT builds and Claude Code/Claude reviews; local configuration and standing grants control actual invocations. Verify reverse-role support during M1-001. Record actual model IDs, effort and review method; if automation cannot invoke Claude independently, report the blocker and use only an owner-approved alternative. Reproduce findings before fixing them and record each disposition. Honor the repository's bounded review contract (broad first review, remediation in round two, stopping rule from round three) and run `merge-check` after approval, as specified in the supplied template. If commands/config differ or are absent, record the discrepancy; do not invent successful review results.

At M1 checkpoint, show item dispositions, test/gate evidence, one frozen packet and one live smoke result or explicit live blocker, old output compatibility, and the graph-facing snapshot contract. Owner approves the next milestone's scope and outstanding decisions.

## 6. Plan review and export (not yet performed)

Suggested independent plan reviewer: Claude Opus 5.5, high effort. Independent plan-review prompt: “Review the Polyberg brief, decision register, milestone map, M1 backlog and M1-001 handoff. Identify missing prerequisites, dependency cycles, overlapping branches, unverifiable acceptance checks, compatibility/rollback gaps, unsupported repo assumptions and unapproved remote/private-data exposure. Distinguish blocking findings from optional suggestions. Do not implement code or rewrite the product scope. Cite IDs and propose minimal fixes.” Resolve findings with the owner before export.

Once agreed, use the repository's actual spec provider, directory, headers, decision IDs, status and dependency separator from M1-001. For a new stock CSV only, use `ID,Task,Description,Acceptance Criteria,Status,Dependency,Reference`, one row per task in dependency order, `Not Started`, semicolons for multiple dependencies. For Markdown provider, use one zero-padded ID file per item and only supported TOML front matter (`title`, `builder`, `reviewer`) if needed; use `builder = "codex"` and `reviewer = "claude"` only after verifying reverse-role support. Keep exact model and effort suggestions in the brief body rather than inventing front-matter keys. Do not export later milestones as executable tasks while their design is unresolved. This draft is not a committed backlog or an independently reviewed plan.

## 7. Source notes and limitations

Basis: supplied `PLANNING(1).md` (workflow/template); this conversation (Dec 11 order-book/reward discussion, MCP/Sites brainstorm, graph and dates-to-watch discussion); project `00-SEND-THIS-boc-pre-decision.md` (Dec 9 snapshot, verified constraints and rate board), `01-boc-market-rules.md` (resolution rules), `04-reading-polyberg-output.md` (packet semantics), and Dec 11 context dump (`Pasted text.txt`, especially §§3, 10–12, 15). Catalyst dates and market IDs are historical examples to verify on ingestion; no live data is represented in this plan. Current repository, `.llmcrossreview.toml`, dependency versions, public API contracts, client entitlement and Sites/Dot support were not verified. Milestone sequencing, estimated sizes, proposed decision IDs and model/effort selections are planner recommendations, not repo-derived facts. The GPT-builder/Claude-reviewer direction is explicitly owner-specified; exact model entitlement and configuration remain to be verified.
