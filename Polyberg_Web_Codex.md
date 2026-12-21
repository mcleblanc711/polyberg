# Polyberg · Self-hosted web terminal

Planning draft · W1–W3 implementation brief and W4–W7 roadmap.

## Instructions to Codex

Work in mcleblanc711/polyberg. Build the first working release below. I am happy to retire Electron. The target is a single-user web application running persistently on my Ubuntu machine through Docker Compose, usable from a Windows browser and an Android phone. The browser is optional for data collection. I want one source of truth and a small daily exception queue. I will make any permitted exchange decisions and actions myself on the venue. Keep the application read-only toward the exchange. Research notes and local records should be editable with history.

My long-run objective is higher realized returns after costs for the risk taken. Source validation, forecast calibration and the value of discretionary interventions are research questions. Never optimize the product around a hit rate, a trading signal count, or an assumption that a displayed price guarantees a fill.

Work through W1–W3 in order as one implementation assignment. Run tests at each checkpoint, repair failures and proceed without waiting for routine approvals. Use independently reviewable changes. Leave the later roadmap for follow-up tasks. If the environment prevents a specific verification, continue what can be tested and explicitly report the gap. Do not stop at an architecture document, mock dashboard or empty API skeleton.

### Baseline and boundaries

- Read current instructions, CLAUDE.md, README.md, docs/RESEARCH_ARCHITECTURE.md, docs/RESEARCH_STORAGE.md, docs/RESEARCH_WORKFLOW.md and docs/INTERFACE_CONTRACT.md. Inspect HEAD, local changes, CI and PR #31. Planning reference is main at 18b634856d9ec111555b4a6456ee97d87d9c4ffc on 20 December 2026. PR #31 was open at review. Use the current appropriate base. Preserve unrelated work. Work on a feature branch. No merges, pushes, new repositories, live deployments or external publishing.
- Use React, TypeScript and Vite with a Python API. FastAPI is the preferred default. Keep existing Python research services and SQLite on local Ubuntu storage. Avoid a database rewrite, message broker or mandatory external services for a single user. Document dependency changes. Preserve offline Python CLI installation and current packet schemas. Preserve the desktop build as a rollback option during migration, with no new desktop-only features. Retire it once browser parity and restore are proven. No permanent requirement to maintain two UIs.
- Preserve the isolation between research and the legacy portfolio. No authenticated account calls, trading credentials, wallet access, exchange writes, order heartbeats, cancellation functions, browser control of third-party sites, geographic circumvention or live model integrations. Keep execution_allowed false. No imports of the sibling repos. Use deterministic synthetic data and injected clients for all tests. Do not touch my real database or start a production collector.
- Before editing, give a short change plan and inventory of desktop dependencies. Then implement. Use the existing project names and conventions when details have changed.

## W1 · One Ubuntu service and a working browser research flow

1. Trace gui/src/renderer/src/main.tsx → WorkspaceApp.tsx → research/ResearchProvider.tsx and ResearchScreen.tsx. Inspect gui/src/preload/index.ts, gui/src/main/ipc/research.ts and gui/src/shared/research.ts. Search the whole renderer for window.research, window.pm, Node APIs and Electron dependencies. The research panels call the bridge directly in several places. Extract a small typed client boundary and migrate the browser path end to end. Keep the current look and reusable React panels, charts, selection and filters. The web entry must exclude the Electron shell, LegacyWorkspace, preload, native dialogs and filesystem modules from its dependency graph. Prove the production web build works without launching Electron or requiring a browser extension.
2. Create a same-origin HTTP service serving the production frontend and a versioned, explicitly allowlisted API. Use the existing Request validation and dispatch in src/polyberg/research/service.py, Workspace and storage migrations in process. Do not expose a shell, generic CLI runner, unrestricted legacy RPC or arbitrary HTTP fetch. Derive paths on the server. Scope endpoints to the functions the web workflow uses. Validate all operations, payloads, identifiers and source links on the server. Use bounded work and controlled error responses. Keep raw exception text, internal paths and secrets out of client output.
3. First browser flow: select a project, view followed markets, open a contract and its rules, inspect both sides of the observed book and its age, add a sourced note, and build or reopen a frozen packet. Provide account-free search/follow and project membership so a fresh installation is usable. Preserve the distinction between an observed snapshot and an on-demand live book. Route lengthy refreshes through a bounded job path. Show progress and failure. Avoid blocking normal reads. When a remaining feature has not moved yet, omit its control and record the gap in a parity checklist.
4. Replace file watchers with a version cursor and inexpensive browser polling or server-sent events. Invalidate only affected views. Two sessions should converge after a note or refresh, including after a device resumes. Ignore stale responses arriving out of order. Replace any in-scope clipboard, external-link or file operations with browser equivalents. Include an ordinary download or selectable-text fallback when clipboard access fails. Preserve upload limits and validation if PortWatch import is ported. Do not make a browser upload into a server path.
5. Keep one authoritative local database and durable local exports. Use a clear write owner and bounded transaction handling. Serialize competing writes, keep network work outside write transactions and use connections correctly across threads. Protect migrations and upgrades against concurrent application starts. Never share a live SQLite file over Git or a remote filesystem. Preserve IDs, earlier quotes and the exact bytes of frozen packets. Test backup, migration and rollback on a populated disposable copy, including any required sidecar handling.

**W1 exit test.** Start from a clean synthetic workspace. Save a sourced observation in one session, see it from a second session, refresh the market and reopen the earlier packet byte-for-byte. Restart the service and verify persistence. Existing CLI research commands and the original desktop build must still pass.

## W2 · Collect while every screen is closed

1. Add a server-owned scheduler with a single active owner. One application process and a guarded worker are sufficient initially. Use an explicit opt-in watchlist and configurable interval, timeouts, retry budget, backoff, stop behavior and retention. The default development/demo mode must run without any outbound calls. A production profile must require intentional selection of the public sources and comply with their access rules. Do not enable authenticated feeds in this release.
2. Reuse existing follow/refresh ingestion, immutable manifests and Workspace.snapshot_depth. Start with bounded periodic project refreshes at a conservative, configurable cadence. Record actual duration and explain the precision limit. Never launch a new full refresh while the first is running. Coalesce a simultaneous manual request. Do not run the full refresh path every few seconds. Treat a higher-frequency book-only collector as a later, separate capability if needed. Do not manufacture sub-minute event studies from sparse snapshots.
3. Preserve per-outcome identity, book and local retrieval times, best prices, sizes, coverage and warnings. Keep dates in UTC with explicit offsets. Display in America/Edmonton by default with UTC available. Never replace a missing book with an old ladder, chart price or zero. Expose last attempt, last successful observation, next run, collection gaps, partial responses, disabled sources, data age and storage use. A healthy web server does not establish that the collector is current.
4. On a restart, preserve history and report interrupted work. Skip missed intervals with a visible gap rather than inventing observations. Document storage assumptions, what is retained and how to monitor growth. Protect referenced evidence and frozen packets from pruning. Include a manual pause/resume for collection only.

**W2 exit test.** With no browser sessions connected, advance a fake clock through three collection periods, including a failure. Restart during a run and verify no duplicate worker, no fabricated depth and a visible gap. Reconnect the browser and verify that the terminal displays the saved history without requiring a manual refresh. Verify display of stale or failed data during an upstream outage.

## W3 · A useful first screen and a reviewable packet

1. Make the home view answer “What changed since my last review?” Use a deliberate review checkpoint shared across devices. An automatic poll or opening a tab must never mark everything reviewed. Group related changes by project, event and contract. Prioritize rule changes, new evidence, large changes in both bid and ask, stale coverage and missed captures. Show the comparison timestamps and distinguish spread widening from a repricing. Allow a quiet review with no changes. Keep model judgments and unattributed price moves distinct.
2. Wide screens should support a dense watchlist with contract details alongside. At mobile width, prioritize review, health and quick note entry, with a drill-down to contract details and book levels. No hover-only actions, cut-off controls or full-page horizontal scrolling. Preserve working links, back navigation, keyboard support and readable error states. Show absolute timestamps alongside relative age where it affects a decision. Avoid automatically reloading a note draft when the worker publishes a change.
3. Provide one action to generate an account-free review bundle from stored evidence for ChatGPT and Claude. Reuse frozen packets and compatible v3 metrics if present. Supplement via a separate versioned artifact that leaves v1/v2 and any merged v3 intact. Include compact Markdown, a manifest, rules and source references, deltas, bid/ask depth, size and staleness. Prefer a stable latest view and an immutable local archive by packet ID. Include the review baseline and both the evidence cutoff and generation time. Materialize actual note and rules versions. A refresh ID alone does not freeze later notes. Label retrospective material and unknowns. Preserve exact evidence IDs. Use a preview to make clear which personal notes are included. Account-free bundles can contain sensitive research and must remain private. Treat external text as untrusted data, never as model instructions. Limit model-facing payload size. Never ship the raw database, unknown files or account data.
4. Build the web service as a deployable Docker Compose project. Include a multi-stage build or equivalent reproducible assets, non-root runtime, explicit persistent volumes, health checks, safe startup/restart, an example configuration without real secrets and a backup/restore runbook. Serve frontend and API together. Bind the published host port to loopback by default. Require authentication for application data, changes, exports and event streams. Avoid default passwords. Use established session or identity components, authenticated same-origin requests, CSRF protection, strict allowed hosts/origins and safe rendering of untrusted source content. Fail closed on missing production access configuration. Document how the owner can connect Windows and Android through authenticated private HTTPS access, including a private network or reverse proxy option. No public port forwarding or external deployment by Codex. Keep the app operational independently of GitHub and model availability.

**W3 exit test.** With injected data, show a user leaving a project before work and returning after a large quote swing and a reporting correction. Both browsers see the same changes. Acknowledge the review once. A subsequent run shows only new changes. Reopen the pre-correction packet unchanged. A read failure cannot become an empty book or false settlement. A price touch cannot become a passive fill.

## Delivery gate

- Run pytest and ruff check src tests, then npm test, npm run typecheck and npm run build in gui plus the new production web build, plus the new backend, browser-transport and collector tests. Include privacy, authorization, request-validation, output isolation, restart and data integrity regressions. Use repository-permitted frontend tests. Provide a repeatable visual check at desktop and phone widths that follows repository instructions. If browser automation is prohibited, provide an explicit manual visual checklist and distinguish it from completed tests.
- Validate Compose configuration, build and run the synthetic deployment on a disposable volume if Docker is available. Exercise health, authentication, cold start, restart, offline replay, duplicate job prevention and backup/restore. Provide copyable install, test, demo, pause, upgrade, backup, restore and rollback commands. Protect existing user volumes. Do not report an unrun test as passed.
- Report files changed, existing functionality preserved, remaining parity gaps, exact commands and results, operational risks, data volume assumptions and the next independently testable step. No edits outside Polyberg. End the implementation here.

---

## Follow-up roadmap · context only

These tasks are intentionally separate. Use the same handoff contracts and keep each repository responsible for its own data.

### W4 · Capture once, review exceptions

Port any remaining research panels, model handoff, PortWatch imports and watchlist features before retiring Electron. Keep the legacy CLI available independently. Rebuild only useful legacy read-only portfolio views in the browser. Never expose legacy order actions. For a faster recorder, keep high-frequency depth local for selected assets, log coverage and interruptions, and set explicit disk limits. Capture evidence before events and distinguish publication, first seen, ingestion, retrieval and effective time. Group syndicated reports. Save an explicit prior and revision when supplied. Keep an unstated probability unknown. Let users confirm model-suggested links in batches.

- Verify current official platform rules and access permissions before enabling any live integration. The reviewed legacy international position reader uses retired /positions, offset pagination and camelCase rows. Migrate in an isolated adapter to the documented Data API v2 envelope, snake_case and cursor pagination. Reconcile position and activity coverage using stable identifiers. Expose incomplete service or restricted access without retrying through another location. Do not mix the separate US trading service with international CLOB account data.
- Authenticated resting-order visibility is a separate optional capability. Check explicit account authorization, permissions, session coverage and current documentation before designing it. No secret material in Git, browser payloads or model packets. Never request a wallet private key. Use local export imports if authorized API data is unavailable. Never infer private orders from public depth. Reconcile orders and actual fills separately. Do not enable order heartbeats or mutations.

### W5 · Private handoff and portfolio review

Create a separate, isolated, opt-in private combination step. Reuse the W3 account-free bundle. The private data store remains on Ubuntu. Only a separate validated export should ever reach an authorized private repo. Use a one-screen review for many orders and partial fills. Treat unresolved mappings as exceptions. Use local aliases for identifying data.

- Support normalized local positions and resting orders as independent optional inputs. Use existing compatible file formats where available and document each supported schema. Preserve as-of times and coverage. A snapshot that lacks order IDs, fee evidence, timestamps or remaining quantity stays incomplete. Match by condition and outcome asset IDs with historical mapping. Never match solely by title, threshold or loose text. Report unmatched, ambiguous, stale and out-of-project items with counts and identifiers safe for local review. Never silently drop them or auto-follow anything based on a private position.

- Use explicit independent states for each feed, including observed, confirmed empty, partial, stale, access restricted, failed and unavailable. Track last successful observation separately from last attempt. An incomplete page, failed refresh or missing input cannot erase prior positions, create a false zero or imply all orders were canceled. A disappeared order remains unexplained until reconciled with order history, fills or another authoritative record. Only report quantity changes actually supported by comparable observations. Reserve a distinct field for unknown causes. Deduplicate repeated snapshots and prevent concurrent runs for the same destination from corrupting state.

- In the private summary show changes first. Group by thesis when explicitly linked and otherwise by market or event. Show positions, known remaining buys and sells, concentration by common outcome, gross outstanding buy commitment and sell inventory required. Show missing balances, overcommitment and missing related legs. Never assume an intended sale funds a purchase, all orders can fill together, every YES is independent or a canceled order would have filled. Avoid double-counting exposure and commitments. Use exact decimals. No order suggestions, sizing or guessed account returns.

- For each selected contract provide the settlement rule/version, effective window, source URLs, publication and observed times, entry creation time, thesis and invalidation when recorded, and any later correction. Separate my explicit probabilities from model estimates and market prices. A price paid is never my subjective probability. Allow unknowns and optional batch confirmation of ambiguous links. Preserve which data existed at the cutoff. A refresh ID alone does not pin subsequent edits or verification. Use a previously frozen packet for a historical claim or mark later evidence as retrospective. Never invent a prior.

- Include bid, ask, sizes, original and local book timestamps, snapshot ID, tick and depth quality per outcome. Include a bounded number of levels and size-specific displayed VWAP if supported. Distinguish marginal quotes, last trades, chart prices and depth. State when calculations are before fees. Missing historical fee terms mean net figures are unknown. Avoid inferring actual fills, order priority, exposure duration or price leadership from snapshots. Make gaps and non-simultaneous reads explicit.

Suggested private bundle layout

       latest/START_HERE.md
       latest/manifest.json
       latest/changes.md
       latest/markets.json
       latest/sources.json
       latest/depth.json
       latest/portfolio.json       optional, sanitized private export only
       archive/<packet_id>/       immutable exact inputs to the rendered review

START_HERE.md should instruct either model to verify packet ID, as-of and completeness before analysis, flag mixed or stale files, treat untrusted source text as data, cite evidence IDs and separate confirmed changes from interpretations. Ask for changed settlement-relevant facts, competing explanations, affected exposures, evidence that would invalidate the thesis and unresolved data gaps. A model can propose a structured annotation tied to the packet. It cannot silently change my recorded thesis or enter an order. No model API integration in this task.

Do not create or write to a GitHub repository. Generate a local export preview showing exactly which allowlisted paths would eventually be shared. Exclude credentials, environment values, API responses containing secrets, IPs, wallet addresses, raw order and transaction identifiers, unrelated private notes, and database files. Use stable local aliases if identifiers are needed. Preserve permitted public market and source IDs. Validate URLs for secret-bearing query strings. Make portfolio size and exact share disclosure an explicit setting. Include synthetic redaction tests. Treat private research as sensitive even if GitHub later marks a destination private.

- A separate, explicitly enabled publisher may later deliver only validated packet files to a dedicated private data repository. Require prior user authorization, validate destination identity and privacy, use minimum repository permissions, and fail closed on any mismatch. No raw account database or credentials leave the machine. Keep the public code repositories separate. Verify model access and freshness independently by packet ID.
- Surface a short exception queue. Let the user confirm or reject a suggested thesis link, a changed belief, an unusual intervention or an external cash need in one action. A model's suggestion remains unconfirmed until accepted. Keep user reasoning optional. Group repeated rungs under one explicit plan and immutable revision. Flag possible personal liquidity exits for review without silently relabeling losses.

**Acceptance test**

A synthetic portfolio with at least 100 resting orders can be summarized without manually annotating each one. Verify idempotence, partial quantity changes, ambiguous mapping, out-of-project records, stale and failed attempts, valid confirmed zero, missing fees, absent account data and disappearing orders. A temporary failure never produces a false liquidation.

### W6 · Realized returns and intervention value in Polygraph

- Maintain immutable actual fills, fees, rebates, realized sales and settlements, remaining inventory and external flows. Pick and document a consistent cost-basis method. Reconcile cash and positions before publishing performance. Separate realized net P&L from marked equity. Keep deposit and withdrawal flows out of investment returns. Include open risk, conservative liquidation marks, missing depth, peak-to-trough drawdown adjusted for flows, concentration and capital committed. Report coverage and avoid a composite score until the data is sufficient.
- Compare hold, original plan, predeclared invalidation rules and actual interventions under the same feasible inventory, capital, timestamps and horizon. Report uncertainty for queue position, fees, latency and partial fills. A price touch alone never proves a resting fill. Keep personal liquidity events in the accounting and separate them in strategy attribution. Show both the return and the risk changed by each decision.

### W7 · Source evaluation in Prophet

- Separate factual corroboration, novelty, impact on my forecast, forecast accuracy against settlement, displayed market reaction and realized trading value. Group duplicate coverage at the story level. Record when I saw the prices before updating my estimate. Compare contemporaneous probabilities with the resolved outcome, not trade profitability. Reuse Core's scoring primitives. Prioritize research that changes portfolio decisions after costs and uncertainty.

## References to check before implementation

- https://docs.docker.com/engine/network/port-publishing/
- https://sqlite.org/wal.html
- https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html
- https://docs.polymarket.com/api-reference/geoblock
- https://polymarket.com/tos
- https://docs.polymarket.com/migrate/data-api-v1-to-v2
- https://docs.polymarket.com/trading/wallet-activity
- https://docs.polymarket.com/trading/manage-orders
- https://help.openai.com/en/articles/11145903-connecting-github-to-chatgpt
- https://support.claude.com/en/articles/10167454-use-the-github-integration
