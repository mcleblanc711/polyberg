+++
title = "Verified relationships as constraints, and a research hedge explorer"
+++

## Goal

Let the research workspace turn verified relationships and neg-risk events into scenario
constraints. Given a hypothetical primary position, show which related contracts pay where it
loses, what that protection costs at executable prices, and what stays unprotected. It uses the
M02 engine (`polyberg/scenarios.py`). Research stays account-free: every position is typed in by
the user. Background: "Relationships, scenarios and hedges" in `docs/RESEARCH_ARCHITECTURE.md`.

## Scope

1. **Storage schema 4.** Add the next numbered migration in `research/storage.py`, with
   rollback and reopen tests as `docs/RESEARCH_STORAGE.md` requires.
   - `relationships.verified_at TEXT NULL`.
   - `events.neg_risk INTEGER NULL` and `events.neg_risk_augmented INTEGER NULL`, filled from
     Gamma `negRisk` / `negRiskAugmented` when an event is refreshed; null when absent.
   - These are columns, not fields in the stored `Event` JSON, so
     `polyberg_research_packet_v1` output does not change.
2. **Relationship verification.**
   - New operations `relationship-verify` and `relationship-unverify`, keyed by
     `relationship_id`. Each writes a `workspace_history` row.
   - Re-relating an existing pair (the upsert in `Workspace.relate`) clears `verified_at`.
   - `Relationship` gains `verified_at: str | None` and a derived
     `relationship_class: deterministic | probabilistic | hypothesis | context`, using the
     table in the architecture doc. Expose both in research responses, but keep both out of
     packet v1. Packet v1 renders `Relationship` today, so either strip the new fields when
     building the packet or put them in a separate response model. The packet bytes must not
     change.
3. **`research/constraints.py`**, `build_constraints(workspace, market_ids)`, returns the
   constraints plus the context relationships.
   - A market becomes a contract only if it has exactly two outcomes labelled Yes and No (case
     insensitive). Any other market is listed with the reason "not a Yes/No market", and its
     relationships never become constraints.
   - Verified `mutually_exclusive` → `at_most_one`; verified `exhaustive` → `at_least_one`;
     verified `implication` → `implies(from, to)`.
   - A neg-risk event (`events.neg_risk = 1`) whose `expected_market_ids` are all known
     markets → `exactly_one` over them. If some are unknown → `at_most_one` over the known ones,
     with a warning naming the missing count. If the event is augmented → `at_most_one`, with a
     warning that outcomes can still be added.
   - Every other relationship, and any unverified one, is returned as context with its class,
     explanation and source, and never constrains.
   - Each constraint's `provenance` names the relationship ID or event ID.
4. **`research/execution.py`**, over the live public book that `Workspace.book()` already
   fetches. Nothing new is stored.
   - `vwap_for_shares(levels, shares)` returns the average price, the shares fillable and an
     `insufficient_depth` flag.
   - `shares_for_budget(levels, budget)`.
   - Both state that only the top 10 levels are visible.
5. **`research/hedging.py`**, `analyze_hedge(...)`. Inputs:
   - a primary hypothetical leg: market, YES/NO, shares, entry price;
   - an optional list of candidate markets. The default is markets linked to the primary by
     any relationship, plus markets in the primary's event, capped at 20 with a warning;
   - a sizing mode: `shares N` | `budget B` | `max_loss_in_target L` | `min_retained_profit R`.
     `max_loss_in_target` starts from the closed form `q = max(0, (C − L) / (1 − p))` and is
     then solved against the book's VWAP and fee by bisection;
   - `fee_rate` (default 0);
   - optional `scenario_probabilities` from the user;
   - optional `reduce_fraction` (default 0.5).

   For each candidate contract and side, take the scenarios from the constraints, projected
   onto the legged contracts, and compute:
   - **Cost:** hedge cost at the executable ask VWAP, and the fillable size.
   - **P&L by scenario:** primary-win P&L; target-scenario P&L; per-scenario P&L both
     *lifetime* (from the entered entry price) and *incremental* (from today's exit value at
     the bid VWAP); min and max; change in worst case.
   - **Coverage:** covered and uncovered losing scenarios; capital efficiency, defined as the
     reduction in loss in covered scenarios per dollar spent.
   - **Class:** from `scenarios.classify`. A candidate the visible depth cannot fill is
     downgraded, marked `insufficient_depth`, and never reported as arbitrage.
   - **Probabilities:** expected P&L, probability of loss and expected shortfall are computed
     only from `scenario_probabilities` (which must sum to 1 ± 1e-6 over feasible scenarios).
     Otherwise they are null, with `probabilities: "not provided"`.

   Baselines in the same output:
   - unchanged;
   - exit at the bid VWAP;
   - reduce by `reduce_fraction`.

   The output always includes:
   - the constraints used, with provenance;
   - the context relationships;
   - a `fees` line (for example `fees: assumed 0%`);
   - limitations text.

   Before coding the default, check Polymarket's current fee documentation. If the market
   payload carries a fee rate, use it and show the source.
6. **Operations.**
   - Add `relationship-verify`, `relationship-unverify`, `scenarios` (market IDs plus optional
     legs → constraints, scenarios and payoff matrix) and `hedge` to the `Request` literal and
     `dispatch` (`research/service.py`), the CLI operation list (`cli.py`), and
     `RESEARCH_OPERATIONS` / `validateResearchRequest` (`gui/src/shared/research.ts`).
   - Use strict field allowlists, and use the names `legs`, `primary`, `candidates`. Never use
     `positions`, `wallet`, `balance` or `open_orders`: the existing isolation tests reject
     those keys.
   - `hedge` and `scenarios` write nothing. All network reads (books) finish before any
     response is built.
7. **GUI.**
   - **Relationships sub-tab:** each relationship shows its class badge, and "constraint" or
     "context". Deterministic kinds get Verify / Unverify buttons.
   - **New Hedge sub-tab** in `MarketDetail` (`research/ResearchScreen.tsx`):
     - a primary-position form (side, shares, entry price);
     - a sizing-mode picker and fee field;
     - optional probability inputs per scenario;
     - a candidate table sorted by class, then capital efficiency;
     - for the selected candidate, a scenario matrix with columns Primary / Hedge / Combined,
       lifetime and incremental;
     - a baselines strip.
   - A **Limitations** block is always visible next to the result: uncovered scenarios, any
     worst-case increase, depth warnings, the fee assumption, and the probability status. It is
     as prominent as the benefit figures.
   - Hand-written SVG or plain tables only; no new GUI dependency.
   - Research components must not import legacy modules (`startup.test.tsx`).
8. **Docs.**
   - `docs/RESEARCH_STORAGE.md`: schema 4.
   - `docs/RESEARCH_WORKFLOW.md`: the new operations.
   - README: a feature bullet and a screenshot of the Hedge sub-tab, taken on a scratch DB
     with synthetic markets.

## Out of scope

- Measurement specs, observables and derived implications (M04).
- Any packet change, saved hedge studies and packet v2 (M05).
- Reading account holdings into research. The legacy HEDGE tab is untouched beyond M02.
- Proxy or correlation-based hedges, "relative value", and optimizing across several hedge
  contracts at once. Each candidate is a single contract and side.
- Order placement of any kind. Output is analysis only.

## Acceptance criteria

- **Election alternative-outcome fixture** (synthetic, invented IDs). Two Yes/No markets, "Party
  finishes 3rd" and "Party finishes 2nd", in different events, with a *verified*
  `mutually_exclusive`. Primary is YES 3rd, 100 @ 0.60. Sizing is `shares 60`, and the fake book
  fills 60 at 0.05.
  - Scenarios are exactly {3rd}, {2nd} and neither.
  - Lifetime combined P&L is +37 / −3 / −63; the class is `partial_hedge`.
  - "Neither" is listed as uncovered, and the worst case increases by $3.
  - The same fixture with the relationship *unverified* gives four scenarios, and the output
    says so.
- **Missing probabilities.** Without probabilities, all expected-value fields are null and
  labelled. With probabilities 0.5 / 0.3 / 0.2, expected P&L equals the hand-computed value.
- **Thin book.** A candidate whose visible asks cannot fill the size is `insufficient_depth`
  and never `guaranteed_arbitrage`, even if the headline price would imply arbitrage.
- **Sizing.** `max_loss_in_target L` returns the smallest size whose target-scenario P&L is
  ≥ −L, within one share, for a multi-level book with a fee.
- Neg-risk events: a complete event yields `exactly_one`; a missing market yields
  `at_most_one` plus a warning; an augmented event yields `at_most_one` plus a warning.
- Non-Yes/No markets are excluded from constraints, with a reason.
- Migration 4 rollback and reopen tests pass. Packet v1 renders byte-identically before and
  after for the same database content. The fresh-process account-import test and the
  injected-account-field test still pass.
- GUI tests:
  - `validateResearchRequest` accepts the new operations and rejects unknown fields;
  - the Hedge sub-tab renders the Victorian fixture's matrix and limitations with
    `renderToString`;
  - `startup.test.tsx` still passes.
- Lint, the Python tests and the GUI test, typecheck and build all pass.
