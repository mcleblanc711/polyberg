# Polyberg build blueprint

> **M1 status · 21 December 2026**
> M1-001 through M1-005 landed in [#26](https://github.com/mcleblanc711/polyberg/pull/26), [#28](https://github.com/mcleblanc711/polyberg/pull/28), [#27](https://github.com/mcleblanc711/polyberg/pull/27), [#29](https://github.com/mcleblanc711/polyberg/pull/29) and [#30](https://github.com/mcleblanc711/polyberg/pull/30), respectively. The [baseline audit](M1-001-baseline-audit.md) records the M1-001 result.
> M1-006 landed in [#31](https://github.com/mcleblanc711/polyberg/pull/31) on 21 December 2026. The implementation at `89b58c2` passed local review and merge-check. The December 13 local sample covered 15 markets and 30 books with partial rewards. Its generated files live under the gitignored `reports/research/m1-boc-20261213T205205Z/` directory.
> The original M1 readiness labels and launch instructions below are historical. Review the M1 evidence before moving on to catalyst design.

12 December 2026 · Planning draft · [Archived audit launch prompt](../prompts/M1-001-start.md)

**First deliverable — a reproducible diagnosis.** Use the [M1-001 handoff](../polyberg-M1-001-handoff-v2.md) for A1–A5 and the [v2 plan](../polyberg-build-plan-v2.md) for decision IDs, later acceptance criteria and model preferences. Only M1-001 is ready. The reported failure is still unidentified. This document adds repository findings and a build sequence. It does not change the review queue or authorize the backlog.

## What the pilot must answer

For the March 2027 Bank of Canada meeting, show what could invalidate a thesis, when the evidence arrives, and what size the displayed book supports at a stated time. A reader must be able to trace each figure to a frozen observation and each catalyst to a dated source. Start with January, March and April 2027. Keep meeting-specific reasoning out of generic book and graph storage.

Polymarket public research only. Follow [CLAUDE.md](../CLAUDE.md) throughout. Keep execution_allowed false, decisions manual and credentials, private data, browser automation and trading outside the build. Preserve the [interface contracts](INTERFACE_CONTRACT.md). Polygraph owns fills and the decision ledger. Prophet owns scoring. Neither becomes a dependency.

## Where to start in this checkout

Static inspection at `bd728462b8e0dec7ef17467c1cc4fd316bc46982` on main, equal to the local origin/main ref. No remote freshness or runtime claim. Root CLAUDE.md exists, root AGENTS.md was absent. TODO.md had owner edits and uv.lock and both v2 inputs were untracked. Recheck in the build chat.

| Surface | Evidence in this checkout | Consequence |
|---|---|---|
| Public path | [CLI](../src/polyberg/cli.py) → [service](../src/polyberg/research/service.py) → [workspace](../src/polyberg/research/workspace.py) → [public client](../src/polyberg/research/public.py) | Trace project selection, refresh and event membership here. Keep the legacy portfolio pipeline separate. |
| Quotes | PublicClient.collect_quotes uses outcome asset IDs for /book, selects max bid and min ask, records book timestamp and retrieval time, then requests separate price data. | Verify each field's origin. A quoted midpoint and a midpoint computed from two levels may differ. |
| Viewer | PublicClient.order_book sorts sized levels, accumulates up to BOOK_DEPTH = 10 per side and writes nothing. [Viewer tests](../tests/test_research_viewer.py) enforce that behavior. | Full stored depth needs an acquisition path before truncation. Raising a display limit alone cannot make a packet reproducible. |
| Persistence | Workspace._save_market writes market_snapshots and outcome_quotes. [Storage policy](RESEARCH_STORAGE.md) uses numbered SQLite migrations, allowlisted objects and immutable histories. | Trace [models](../src/polyberg/research/models.py) and [storage](../src/polyberg/research/storage.py) before proposing schema changes. Preserve source precision before float conversion. Avoid wholesale payload retention. |
| Outputs | [Packet export and load_frozen](../src/polyberg/research/packets.py), [rate_board](../src/polyberg/research/rates.py), [RATES-01](briefs/RATES-01-meeting-board.md) | Compare selected IDs and observation times across both. Test existing v1 and opt-in context v2 readers. A board read later may see a different refresh. |
| Relationships | [Constraints](../src/polyberg/research/constraints.py), [affected markets](../src/polyberg/research/affected.py), [RATES-00 assessment](briefs/RATES-00-assessment.md) | Reconcile existing relationship types, verification and traversal before M2. Keep older milestone IDs intact. |

## M1-001 audit protocol

Produce **docs/M1-001-baseline-audit.md** and only indispensable diagnostic tests or sanitized fixtures. Record the original checkout and the isolated build baseline separately. Use a fresh temporary database and output directory. Opening an existing database may migrate it. Never use owner overlays, .env, private reports or the default database.

1. **A1 / Q-001.** Pin branch, SHA, status, tool and dependency versions, instructions, review policy, available grants and missing prerequisites. Map D-001–010 to any existing decisions or mark them as planning aliases. Preserve distinctions between confirmed decisions, directions and proposals.
2. **A2.** Start with [refresh tests](../tests/test_research.py), [board fixtures](../tests/test_research_rates.py), viewer tests and [packet context tests](../tests/test_research_context.py). Trace a seeded project through refresh, export, frozen reload and board from the same evidence. Prove membership and nonempty expected outcomes. An empty project is inconclusive. Freeze time and stub public responses for offline tests. Record command, expected result, exit code, actual redacted result, failure location and prerequisites. Separate fixture, setup, network, provider and code failures.
3. **A3 / Q-002–003.** Follow one sanitized event through market, condition, outcome, token, book, persisted quote, packet and board. Show actual IDs, fields, units, ordering, missing sides, precision, tick, stale fallback, raw versus retrieved times and what gets discarded. Check authoritative public provider docs against code and fixtures for versions, rewards, batching, limits and partial results. Cite sources and access dates. Mark unknowns explicitly. Historical IDs and reward sizes need fresh verification.
4. **A4.** Record reader compatibility and upgrade, recovery and rollback tests needed for any proposed migration. Name one failing regression and smallest repair, split independent failures for approval, or justify N/A with healthy evidence. An external blocker alone cannot justify N/A. List exactly which branches each unanswered question blocks.
5. **A5.** Inspect the diff for unrelated files, sensitive material, changed behavior or weakened checks. Report product smoke, configured gates and independent review separately. A faithfully reproduced red smoke can satisfy the audit. A red required gate still blocks normal review.

CLI shapes from the parser, **not executed results**. Confirm with help. Set DB and OUT to disposable paths and seed boc-path first. The refresh command contacts public providers unless intercepted by a test harness. Use only bounded credential-free calls for an optional live check. Keep live and fixture runs separate.

```bash
.venv/bin/python -m polyberg.cli --db "${DB:?}" research refresh --project boc-path
.venv/bin/python -m polyberg.cli --db "${DB:?}" packet build --project boc-path --output-dir "${OUT:?}"
.venv/bin/python -m polyberg.cli --db "${DB:?}" research rate-board --project boc-path
```

## Proposed evidence flow after the audit

One on-demand refresh links the requested identities to immutable component observations. Packet, board, later graph queries and clients should resolve the same evidence through Python services. Keep the existing viewer read-only. These are logical requirements pending Q-002/003, with no table or endpoint names prescribed.

| Item | Depends on | Reviewable outcome and falsification test |
|---|---|---|
| M1-002 · repair gate | 001 | Reproduce one selected defect before the fix and pass the same test afterward. Require a working offline path or documented healthy N/A. If split, all approved children must clear the gate. |
| M1-003 · depth | 001, 002 and verified book contract | Round-trip both outcomes, more than ten levels, price/size precision, tick, source and acquisition times. Test swapped assets, unsorted, duplicate, malformed, crossed, empty and one-sided books. Legacy absence stays unavailable. |
| M1-004 · rewards | 001, 002 and verified reward contract | Bind minimum size, spread units, pool/rate, period and window to verified scope and source time. Distinguish active, confirmed inactive, missing, failed and stale. Vary example thresholds. A reward failure leaves valid books usable. |
| M1-005 · refresh | 003 and 004 | Manifest records expected and returned IDs, observation references, statuses and times. Bound retries. Simulate throttling, malformed and partial returns. A fallback retains its original ID and age. Replaying a write must not duplicate it. A new observation has new identity. |
| M1-006 · packet | 005 and approved compatibility path | Opt-in versioned view with raw levels, derived totals, tick gaps, depth-weighted prices, insufficient size, reward status and provenance. Regenerate offline. Compare rules, hashes, constraints, quotes and board expectations to existing goldens. |

Serialize 003 and 004 by default if they share migrations, adapters or fixtures. Parallel work is possible once ownership and interfaces are disjoint. Require owner approval and a copy-based upgrade and recovery demonstration for breaking changes. Keep stored evidence allowlisted. Any broader raw retention needs a separate decision.

**Arithmetic check for 006.** With asks of 10 shares at 0.40 and 20 at 0.43, a 15-share observation consumes 10 and 5 for 6.15 total and 0.41 VWAP. With bids of 5 at 0.39 and 10 at 0.36, 15 shares yield 5.55 and 0.37 VWAP. At a 0.01 tick, 0.41 and 0.42 are absent on the ask side. A request for 31 shares exceeds displayed asks. Report insufficient depth. Displayed size proves neither queue rank nor fills. Reward eligibility gives no assurance of earnings.

**M1 exit.** Present item dispositions, gates, a reproducible frozen BoC packet, legacy regression results, the graph-facing identity contract and live evidence or an explicit blocker. In the historical fixture keep January and March exactly-one and April at-most-one only where verified. Recheck current rules. Expected changes may sum across meetings. Marginals alone cannot establish joint odds. Obtain owner review before M2.

## Later milestones and decision points

| Stage | Requires | Demonstration and owner decision |
|---|---|---|
| M2 · catalysts | M1 | Trace March to January and dated CPI, jobs and GDP releases with source, timezone, precision, vintage and corrections. Test conflicting dates and cycles. Hypotheses never prune outcomes. Approve ontology, storage and ingestion sources under Q-004/005. |
| M3 · local MCP | M1, M2 | Thin read-only local adapter. Compare Codex and Claude Code answers on one frozen ID including stale and missing cases. Approve SDK, tool schemas and limits. |
| M4 · visual view | M2 | Compare March neighborhood and date-sorted watch list with service results, including empty/error states. Approve framework and scope under Q-005. |
| M5 · Claude Web | M3 | Q-006 requires explicit hosting, authentication and exposure approval. Demonstrate authorized parity, denied access, rate limits, redacted logs and disable procedure. |
| M6 · ChatGPT Web | M3 plus M5 or approved secure equivalent | Q-007 tests one public tool first. Record Sites and Dot feasibility separately. Keep packet fallback if unsupported. No other stage depends on this experiment. |
| M7 · scenarios | M2, M3 | Reproduce source-linked conditional scenarios against frozen evidence. Q-008 reserves writes, private overlays and retention for owner decisions. Keep forecasts distinct from verified constraints. |

## Independent review and handoff

[Policy](../.llmcrossreview.toml) at the planning SHA uses llmcrossreview 0.1.0, bounded-rounds@1, origin/main, Markdown briefs under docs/briefs, Codex building and Claude reviewing. Same-model review is refused. The resolved alias was opus with high effort. Two standing grants listed claude-opus-5-5 high, rounds 3/5, expiring 13 and 14 December 2026 UTC. Recheck coverage for the actual request. Sandbox preflight returned Operation not permitted. Run `llmcrossreview roles --check` in the owner's terminal to verify access. No review has been sent.

**Bootstrap.** At inspection, `next` selected RATES-00-assessment. `roles show M1-001` expected a committed docs/briefs/M1-001.md. For this audit use the existing standalone handoff as an external brief from a separate clean worktree. The installed prepare command supports `--brief PATH`. An inside-worktree path is read at HEAD, so an untracked file there will fail. Verify the external brief hash in the prepared request. Keep planning files outside the implementation diff.

**Before formal export.** Use the independent plan-review prompt in section 6 of the v2 plan. Resolve prerequisite, compatibility and exposure findings with the owner and review Q-001–003. Then reconcile the audit record with the same ID and publish only agreed briefs. Use filename order and existing title front matter. Track readiness and dependencies explicitly in the text and verify them before selection. Do not rely on filename order to enforce a dependency. Leave later milestones at outline level.

**Per implementation commit.** Follow the installed milestone-review skill and the [launch prompt](../prompts/M1-001-start.md). Gates cover Python lint and tests plus GUI tests, typecheck and build. Record actual builder and reviewer IDs, effort when observable, review method, commit, gate evidence and dispositions per round in review artifacts and the final report. Avoid changing an approved commit to add its own verdict. Approval requires a separate merge-check. Landing remains an owner decision.
