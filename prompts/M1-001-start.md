# New Codex chat · M1-001 only

Historical launch prompt. M1-001 landed in [PR #26](https://github.com/mcleblanc711/polyberg/pull/26). See the [baseline audit](../docs/M1-001-baseline-audit.md) for the outcome.

```text
Build M1-001 only, the reproducible Polyberg baseline and data-contract audit. Use the milestone-review skill. Codex builds, Claude independently reviews through llmcrossreview. Prefer GPT-6.2 Sol medium for the audit and Claude Opus 5.5 high for review where available and authorized. Record actual settings or unknowns. Never override review policy to match a preference.

Start in the original Polyberg checkout. Read CLAUDE.md, any applicable AGENTS.md, README, .llmcrossreview.toml, docs/POLYBERG_BLUEPRINT.md, polyberg-M1-001-handoff-v2.md and polyberg-build-plan-v2.md. The standalone handoff defines A1–A5. The blueprint identifies the research path and tests. Use the plan for D-001–010 and Q-001–003. Do not pick the unrelated item returned by next.

Pin original HEAD, branch, origin/main and status. Preserve all owner changes, especially TODO.md, uv.lock and untracked planning files. Create a clean, separate linked worktree outside this checkout on feat/m1-001-baseline-audit at the verified baseline. Do not stash, reset, switch or commit in the owner's checkout. Verify the worktree's Python imports and GUI dependencies resolve to this build. Keep credentials, .env, private account data and the original research database out of it.

Run llmcrossreview commands individually from the build worktree root without a TTY. Recheck version, items, roles show and grant list. Use M1-001 explicitly. If a committed brief now exists, verify it against A1–A5 and run llmcrossreview roles show M1-001. Otherwise use project roles and the external brief below. Item-specific roles show requires a committed brief. Check resolved roles and any lock again at prepare and dry-run. Follow skill stops for LOCKED, NOT SET or other refusals. Sandbox preflight previously failed with Operation not permitted. If still blocked, report the exact terminal check needed from the owner, llmcrossreview roles --check. Do not bypass it.

Produce docs/M1-001-baseline-audit.md plus minimal diagnostic tests or sanitized fixtures only if needed. Trace public identity, books, rewards, persistence, frozen packets and the board. Reproduce the BoC path offline with an isolated seeded database. Verify public provider semantics against authoritative docs. Optional live smoke must be bounded, public and credential-free. Record exact commands, exits, expected and observed results, safe evidence, limitations, compatibility, unresolved questions and the narrowest M1-002 proposal or justified N/A. Do not repair production code, change schema, add services, export backlog items or modify review settings.

Run the five configured checks for baseline evidence. Commit only the diagnostic changes locally on the feature branch. Verify a clean tree and run llmcrossreview gates run on the implementation commit. Distinguish a reproduced product failure from a failing required gate. Never suppress a gate. Stop and report persistent out-of-scope gate failures.

Use llmcrossreview author init M1-001, fill every required section, and run llmcrossreview author check <file>. Replace placeholders with actual paths or IDs. For the unregistered audit run this command from the separate worktree, keeping the original handoff external to it.

llmcrossreview review prepare M1-001 --author <file> --brief <absolute-path-to-original-checkout>/polyberg-M1-001-handoff-v2.md

If a matching committed docs/briefs/M1-001.md exists, omit --brief. Check the request against the handoff, its SHA-256, implementation HEAD, base, scope and Claude reviewer. The original handoff digest was 140c603b7217771acbecd125cb0d3baccd6991da87aa8c8db4ae8dd71c88ccac. Resolve discrepancies before sending. Include A1–A5 falsification and independent reproduction in reviewer focus.

Run llmcrossreview review run <request> --dry-run. Read the actual grant and round limits. For an authorized send use llmcrossreview review run <request> --detach, then llmcrossreview jobs wait <job> and inspect the accepted reply. Follow the skill for missing approval, terminal-only actions and round confirmations. Never grant or approve on my behalf, invoke a reviewer directly, bypass checks or resend a failed job blindly.

Round one is broad. Reproduce each finding before fixing, record dispositions, commit and rerun gates and preparation for remediation. For insufficient evidence supply proof in the same round. Apply bounded-rounds@1 stopping rules from round three and respect the separate grant limits. After accepted APPROVE run llmcrossreview merge-check M1-001.

Report worktree, branch, SHA, files, tests and gates, smoke results, schema impact, Q-001–003, review rounds and merge-check status, remaining risks and next decision. Stop there. No push, PR, merge, M1-002 or formal backlog export.
```
