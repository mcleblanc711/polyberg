# M1-001 — Establish reproducible baseline and data-contract audit

**Standalone implementation handoff · Draft 2026-12-12 · Revision 2: GPT builder / Claude reviewer**

- Milestone: M1 — Reliable market evidence
- Priority: P0 | Size: S–M | Readiness: Ready | Dependencies: none
- Suggested branch: `m1-001-baseline-audit` (use repo naming convention instead if different)
- Suggested builder: **Codex — GPT-6.2 Sol (`gpt-6.2-sol`), medium reasoning effort** — existing-code tracing and reproducible diagnostics; escalate to Sol high if root-cause tracing is ambiguous, or GPT-6.3 Astra (`gpt-6.3-astra`) high if available and the diagnostic boundary is especially complex. Do not expand branch scope.
- Suggested independent reviewer: **Claude Code — Claude Opus 5.5 (`claude-opus-5-5`), high reasoning effort** — challenge root-cause evidence, fixtures, data-contract assumptions and omitted prerequisites. Fallback: Claude Sonnet 5.5 (`claude-sonnet-5-5`), high, if Opus is unavailable; record the substitution. GPT builds and Claude independently reviews, per owner instruction. Model names checked against official [OpenAI model selection](https://developers.openai.com/api/docs/guides/model-selection) and [Anthropic model overview](https://platform.claude.com/docs/en/models/overview) on 2026-12-12; actual local availability and grants are not verified.

## Goal and context

Polyberg is a Polymarket-only research project. A December 9, 2026 research packet for `boc-path` demonstrated market IDs, rules/hash provenance, top-of-book quotes, verified exactly-one/at-most-one constraints and a rate board. The owner reports that Polyberg currently needs fixing; no current repository checkout, defect, storage schema or review configuration was inspected during planning.

The target direction is shared market/catalyst research infrastructure: full depth and reward metadata, typed graph linking markets and dated catalysts, and a read-only MCP interface for Claude Code, Codex, Claude Web and, if feasible, ChatGPT Web via an optional adapter. **This branch is diagnostic only.** Its single outcome is a reproducible baseline audit that tells the owner which narrow repair and data-contract branches can proceed. A reproduced failure can be a successful audit; it is not a successful product smoke test.

## Applicable decisions (planning IDs; reconcile with repo IDs)

- D-001: Polymarket only, manual execution; no signing, trading or cancellation tools, wallet credentials or private data access.
- D-002: Preserve verbatim rule provenance, snapshot freshness, and deterministic vs hypothesis distinction. Jan/March have previously verified exactly-one constraints; April was at-most-one in the Dec 9 packet. Do not assume current verification or extrapolate joint odds.
- D-004: Market-specific reward minimum size, eligible spread and pool are useful but optional optimization data. Do not assume a universal 20-share minimum or that eligibility equals earnings.
- D-007 (proposed): Public REST/batch on demand first; no streaming or new infrastructure in this branch.
- D-009 (proposed): Preserve canonical evidence/snapshot contracts; compatibility over silent replacement.

## First steps in the repo (verify, do not assume)

1. Confirm target repo, branch, HEAD, clean/dirty state and owner changes. Read `AGENTS.md`, `CLAUDE.md`, README, contributing/test docs, `.llmcrossreview.toml`, and backlog/decision docs wherever actually present. Do not overwrite owner work or create an alternative spec format. Record missing files rather than assuming names/paths exist. Follow repo branch and test conventions. Check whether the installed review workflow supports `codex` as builder and `claude` as reviewer, and verify available model/effort settings and standing grants. Do not change configuration or invent keys in this diagnostic branch; report unsupported reverse-role automation as a blocker and propose a separately approved config change or manual independent review pinned to the commit.
2. Locate existing CLI/project refresh, packet export and rate-board entry points. The supplied Dec 9 packet references `research rate-board --project boc-path`; this is a historical clue, **not** a command guaranteed to work in the current checkout. Locate tests, fixtures, adapter code, persistence schema and current data dependencies. Identify actual commands from the repo.
3. Inspect a sanitized fixture/sample and trace public event ID → market/condition → outcome/token/position identity → order-book parse → persistence → export. Trace reward metadata support or lack thereof. Confirm provider endpoint/version, identity mapping, units, failure handling, timestamp semantics and rate limits from existing code and authoritative docs; no assumptions from old SDK versions. For live smoke, use public read-only calls only, bounded timeouts and no credentials; if offline, record precisely what remains unverified.
4. Run repo-configured gates and a minimal representative BoC refresh/packet/board reproduction where safe. Prefer deterministic offline fixtures; don't require a live network response for regression proof. Record command, exit code, expected vs actual, relevant redacted output and prerequisites. Add the smallest fixture/test harness necessary if no reproducible path exists; never weaken gates to make a broken baseline look healthy.

## Deliverable

Produce a single audit note in the repo's existing documentation/planning location (choose a consistent path and report it), plus minimal diagnostic fixtures/tests only if needed. Include:

| Section | Required evidence |
|---|---|
| Baseline | Repo commit/branch, worktree state, environment/dependency versions, instruction/config locations, spec provider/order/status/dependency format, existing decision IDs and mapping to proposed D-IDs. |
| Reproduction | Commands, exit codes, expected/actual results, exact failure locations or evidence that baseline is healthy; identify network vs code vs data issues. |
| Data-contract trace | Actual files/functions/schema fields and representative sanitized fixtures. Record full depth availability, bid/ask orientation, numeric precision/tick size, identity mapping, snapshot timestamps, missing-side behavior, rewards fields/units/scope, batching/partial responses and stale handling. Mark unverified facts. |
| Compatibility | Current packet/board consumers, existing saved snapshots and tests; identify whether M1-003/004 require migration or can extend existing schema; propose upgrade/rollback proof if necessary. |
| Next branch scope | Identify the smallest M1-002 defect with regression proof strategy, or recommend N/A with healthy baseline evidence. If multiple defects, list bounded repairs and dependencies for owner approval. State which later tasks are blocked and exact decisions required. |
| Review notes | Changed files, checks actually run, deliberate choices, limitations and remaining risks. |

## Pass/fail acceptance criteria

| Check | Pass | Fail |
|---|---|---|
| A1 — Repository grounding | Audit pins commit/worktree, actual instructions/config/spec files or explicit absence; links actual paths and maps decisions. | Unverified repo details presented as fact, missing baseline identity, or unrelated owner changes overwritten. |
| A2 — Reproducibility | Exact safe commands and exit codes; deterministic reproduction where feasible, or precise evidence of an external blocker; baseline failure vs audit success distinguished. | “Broken” or “working” without reproducible evidence; skipped or failing gates claimed as passes. |
| A3 — Data-contract evidence | Trace from market identity through book/snapshot/output with actual code/fixture refs; rewards/source/units and missing states verified or explicitly unknown. | Invented endpoint/fields, wrong identity mapping, guessed eligibility, missing stale/error behavior. |
| A4 — Bounded follow-up | Narrow M1-002 proposal or N/A evidence; Q-001–003 answered or explicitly blocked, compatibility and repair dependencies recorded. | Broad “fix everything” task, hidden prerequisite, unapproved migration or unresolved failure treated as repaired. |
| A5 — Scope and security | Diff limited to diagnostic note/tests/fixtures, no production repair or new service, no secrets or private data, existing gates unmodified. | New trading/credential access, unrelated refactor, schema changes, suppressed gates or accidental secret inclusion. |

The audit can pass with a red product smoke test if the failure is faithfully reproduced and documented. If required local tools or repo access prevent even the audit, do not mark the task complete; surface the missing prerequisite. A live source failure must never be represented as a successful live verification.

## Reviewer brief

Review the implementation commit independently with Claude Code using Claude Opus 5.5 at high effort (or the documented Claude fallback). Start from the pinned commit, acceptance criteria and actual repository evidence, not the builder’s conclusions. Read repo instructions and compare actual diff to A1–A5. Attempt to falsify the claimed root cause by running the documented reproduction and checking whether the fixture reflects real provider semantics. Check whether the reported code/schema locations, reward units and snapshot identity exist, whether one-sided/partial/stale responses are handled or correctly identified as gaps, and whether the suggested M1-002 branch is genuinely bounded. Look for missed prerequisites, misleading pass/fail claims, secret leakage and scope creep. Verify that no rule-derived constraint is conflated with an economic hypothesis and no source/quote semantics are silently changed. Return findings with severity, concrete path/line and reproduction evidence; distinguish blockers from optional suggestions.

## Completion protocol

Record shipped files, exact test commands and results, decisions and risks, plus actual builder/reviewer model IDs, reasoning effort and review method for each round. Use the repository's configured gates and `llmcrossreview` workflow if present: request pinned to implementation commit, independent review, reproduce findings before fixing and record dispositions; broad first review, remediation in round two, stopping rule from round three. Run `merge-check` after approval as specified by the supplied planning template. If local configuration or grants do not permit an invocation, report the blocker; do not bypass controls or claim approval. Do not automatically begin M1-002 or export a backlog before scope and plan are agreed.

## Reference material

Source context is the Dec 11–12 Polyberg discussion and supplied planning template. Historical project reference files (may be outside the repo; locate or request if needed): `00-SEND-THIS-boc-pre-decision.md`, `01-boc-market-rules.md`, `04-reading-polyberg-output.md`, and Dec 11 BoC context dump (`Pasted text.txt`). The previous packet's BoC event IDs were January `1280517`, March `1280528`, April `1495537`; verify identities and current API availability before any live use. The companion draft build plan defines later milestones and items. No current repo path, framework, schema or API response is assumed here. Suggested model versions are advisory; actual access, effort controls and reverse-role review support must be verified locally.
