+++
title = "Shared scenario and payoff engine; legacy hedge calculator on top of it"
+++

## Goal

Add one pure scenario/payoff engine that both arbitrage checks and hedge analysis will use,
and move the legacy hedge calculator (`polyberg legacy hedge`, the HEDGE tab) onto it without
changing its output. Background: "Relationships, scenarios and hedges" in
`docs/RESEARCH_ARCHITECTURE.md`.

## Scope

1. New module `src/polyberg/scenarios.py`.
   - Pure: no network, no disk, no environment.
   - It imports nothing from `polyberg.research`, the legacy loaders, collectors or account
     modules.
   - Frozen dataclasses, following `hedge.py`.
   - Contracts are binary propositions named by string ids. A scenario is the set of contract
     ids that resolve YES; every other contract resolves NO.
2. `Constraint(kind, members, provenance)`:
   - `kind` is one of `exactly_one`, `at_most_one`, `at_least_one`, `implies`.
   - `members` is an ordered tuple of contract ids. For `implies` it is exactly `(a, b)`,
     meaning a YES ⇒ b YES.
   - `provenance` is free text saying where the constraint came from.
   - Invalid constraints raise a `ScenarioError` with a clear message: an unknown member, fewer
     than two members, or `implies` with a member count other than two.
3. `enumerate_scenarios(contracts, constraints, *, labels=None, cap=4096) -> list[Scenario]`.
   It returns every assignment that satisfies all constraints, in deterministic order.
   - **Do not loop over all 2ⁿ assignments.** Contracts covered by an `exactly_one` or
     `at_most_one` group are chosen once per group: a member, or "none" when the group allows
     it. Uncovered contracts are free booleans. Filter by `at_least_one` and `implies`.
   - Contracts in more than one exclusive group must still give correct results. It is
     acceptable to treat the second group as a filter.
   - If the product before filtering would exceed `cap`, raise `ScenarioError` naming the
     count. Do not truncate silently.
   - `Scenario` has `yes: frozenset[str]` and a human `label`. The default label lists the YES
     contracts' labels, or "none of these" when empty.
4. `project(scenarios, keep) -> list[Scenario]` restricts scenarios to the contracts in `keep`.
   Scenarios that become identical are merged; the merged label keeps both labels in order.
5. `Leg(contract_id, side, shares, price, source, label)`:
   - `side` is `YES` or `NO`; `shares ≥ 0`; `0 ≤ price ≤ 1`.
   - `source` is free text (`held`, `what-if`, `primary`, `candidate`, …).
6. `payoff_matrix(legs, scenarios, *, fee_rate=0.0)`. Per scenario, it gives per-leg net P&L
   and the scenario net:
   - a YES leg pays `shares` when its contract is in `yes`; a NO leg pays `shares` when it is
     not;
   - cost is `price × shares × (1 + fee_rate)`.

   `summarize(matrix)` returns worst, best, guaranteed minimum (the worst net), locked profit
   (minimum > 1e-9) and locked loss (maximum < −1e-9).
7. `classify(primary_legs, hedge_legs, scenarios, *, fee_rate=0.0)`:
   - A scenario is *losing* when the primary legs' net is below zero.
   - It is *covered* when the hedge legs' net in it is above zero.
   - The result is `guaranteed_arbitrage` when the combined minimum net is above zero.
     Otherwise it is `full_downside_hedge` when every losing scenario is covered,
     `partial_hedge` when some are, and `no_protection` when none are or there are no losing
     scenarios.
   - It also returns the covered and uncovered losing scenarios and the change in worst case.
8. Reimplement `hedge.compute_group` and `hedge.build_hedge_groups` on the engine:
   - A neg-risk event the registry records completely becomes `exactly_one` over the legged
     markets. Anything else becomes `at_most_one`. This keeps today's "exactly one band YES"
     assumption for unverified and custom groups.
   - The residual "no tracked band resolves YES" row is still always emitted, with
     `feasible = false` when `exactly_one` makes it impossible.
   - Public names, dataclasses, `group_to_dict`, `groups_to_dict` and `render_markdown` keep
     their shapes.
9. Fix the duplicate-winner bug in `build_hedge_groups`. A market whose held and what-if legs
   carry different labels must produce one winner row, not two. Deduplicate on `market_id` and
   keep the first label seen.

## Out of scope

- Any research-workspace change: storage, operations, GUI, packets. That is M03.
- Treating by-date or threshold families as nested in the legacy calculator. That needs
  measurement specs (M04) and is deferred.
- Probabilities, expected values, order-book walking, sizing and fee schedules beyond the plain
  `fee_rate` parameter.
- New dependencies. Standard library only; no numpy, scipy or networkx.

## Acceptance criteria

- `tests/test_hedge.py` passes unchanged.
- New golden tests pin `polyberg legacy hedge --json` and the markdown output for:
  - a complete neg-risk family (locked profit, residual infeasible);
  - an incomplete one;
  - an unverified family;
  - a custom group.

  The goldens are recorded from the pre-change code before refactoring. The output is
  byte-identical afterwards, except for the duplicate-label case, which has its own test.
- Engine tests cover:
  - `exactly_one`, `at_most_one`, `at_least_one`;
  - an `implies` chain (a ⇒ b ⇒ c leaves 4 scenarios out of 8);
  - mutually exclusive plus implication together;
  - the cap error;
  - `project` merging;
  - deterministic ordering;
  - YES and NO leg payoffs;
  - `fee_rate`.
- `classify` tests:
  - **Election alternative-outcome case.** Contracts `third` and `second`, with
    `at_most_one(third, second)`. Primary is YES `third`, 100 @ 0.60. Hedge is YES `second`,
    60 @ 0.05.
    - The scenarios are exactly {third}, {second} and {}.
    - Primary nets are +40 / −60 / −60; combined nets are +37 / −3 / −63.
    - The class is `partial_hedge` with {} uncovered, and the worst case falls by $3.
  - Arbitrage, a full downside hedge, and no protection.
- An import-hygiene test proves `polyberg.scenarios` imports no research, legacy-loader,
  collector or account module, in a fresh interpreter.
- No forbidden identifiers in `src` (`tests/test_no_forbidden_identifiers.py`).
- Lint, the Python tests and the GUI test, typecheck and build all pass. The HEDGE tab is
  unchanged.
