"""Hedge explorer over a hypothetical primary position (M03). Analysis only.

Given a primary leg the user types in (never read from an account), each candidate contract
and side is priced against the live public book, sized by one of four modes, and evaluated
over the feasible scenarios that verified relationships and neg-risk events allow. Classes
come from ``scenarios.classify``. Expected values appear only when the user supplies scenario
probabilities. Nothing is stored and nothing is placed.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from polyberg.research.constraints import (
    ConstraintSet,
    build_constraints,
    scenario_key,
    scenario_space,
)
from polyberg.research.execution import (
    DEPTH_NOTE,
    FeeTerms,
    Fill,
    shares_for_budget,
    visible_shares,
    vwap_for_shares,
)
from polyberg.research.models import BookLevel, FeeSchedule, MarketBook, StrictModel
from polyberg.research.public import PublicDataError
from polyberg.research.workspace import Workspace
from polyberg.scenarios import CLASSES, Leg, Scenario, classify

Side = Literal["YES", "NO"]
SizingMode = Literal["shares", "budget", "max_loss_in_target", "min_retained_profit"]
MAX_CANDIDATES = 20
PROBABILITY_TOLERANCE = 1e-6
NOT_PROVIDED = "not provided"
_EPS = 1e-9


class PrimaryInput(StrictModel):
    market: str = Field(min_length=1, max_length=200)
    side: Side
    shares: float = Field(gt=0, le=1e9)
    entry_price: float = Field(ge=0, le=1)


class SizingInput(StrictModel):
    mode: SizingMode
    value: float = Field(ge=0, le=1e9)


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FillOut(_Out):
    requested: float | None
    shares: float
    average_price: float | None
    notional: float
    fees: float
    levels_used: int
    insufficient_depth: bool


class ConstraintOut(_Out):
    kind: str
    members: list[str]
    provenance: str


class ContextOut(_Out):
    relationship_id: int
    from_market: str
    to_market: str
    kind: str
    relationship_class: str
    verified: bool
    explanation: str
    source_url: str | None
    reason: str


class ExcludedOut(_Out):
    market_id: str
    reason: str


class FeeOut(_Out):
    market_id: str
    rate: float
    exponent: float
    source: str


class ScenarioRow(_Out):
    key: str
    label: str
    primary_lifetime: float
    hedge: float
    combined_lifetime: float
    primary_incremental: float | None
    combined_incremental: float | None
    losing: bool
    covered: bool
    probability: float | None


class CandidateResult(_Out):
    market: str
    side: Side
    label: str
    kind: str  # a scenarios.CLASSES value, never guaranteed_arbitrage when depth is short
    insufficient_depth: bool
    hedge_shares: float
    hedge_cost: float
    fill: FillOut | None
    closed_form_estimate: float | None = None
    scenarios: list[ScenarioRow]
    target_scenario: str | None
    target_pnl: float | None
    primary_win_pnl: float | None
    min_pnl: float
    max_pnl: float
    worst_case_change: float | None
    incremental_min: float | None
    incremental_max: float | None
    covered: list[str]
    uncovered: list[str]
    capital_efficiency: float | None
    probabilities: str
    expected_pnl: float | None
    probability_of_loss: float | None
    expected_shortfall: float | None
    constraints: list[ConstraintOut]
    warnings: list[str]


class Baseline(_Out):
    name: Literal["unchanged", "exit", "reduce"]
    description: str
    pnl_by_scenario: dict[str, float]
    min_pnl: float
    max_pnl: float
    warnings: list[str]


class HedgeAnalysis(_Out):
    primary: PrimaryInput
    primary_label: str
    sizing: SizingInput
    reduce_fraction: float
    fees: str
    fee_terms: list[FeeOut]
    exit: FillOut | None
    baselines: list[Baseline]
    candidates: list[CandidateResult]
    excluded: list[ExcludedOut]
    constraints: list[ConstraintOut]
    context: list[ContextOut]
    probabilities: str
    warnings: list[str]
    limitations: list[str]


def _fill_out(fill: Fill) -> FillOut:
    return FillOut(
        requested=fill.requested,
        shares=fill.shares,
        average_price=fill.average_price,
        notional=fill.notional,
        fees=fill.fees,
        levels_used=fill.levels_used,
        insufficient_depth=fill.insufficient_depth,
    )


def _side_book(book: MarketBook, workspace: Workspace, side: str) -> tuple[list, list, list[str]]:
    """(asks, bids, warnings) for the Yes or No outcome of a Yes/No market."""
    pair = workspace.yes_no(book.market_id)
    assert pair is not None
    outcome = pair[0] if side == "YES" else pair[1]
    for ob in book.outcomes:
        if ob.outcome_id == outcome.outcome_id:
            # "Incomplete order book" means one side is empty; the explorer says so itself for
            # the side it needs ("No visible asks", "No visible bids"), so it is not repeated.
            notes = [w for w in ob.warnings if w != "Incomplete order book"]
            return ob.asks, ob.bids, [f"{book.market_id} {side}: {w}" for w in notes]
    return [], [], [f"{book.market_id} {side}: order book unavailable"]


def _fee_terms(
    schedule: FeeSchedule | None, override: float | None, error: str | None
) -> tuple[FeeTerms, list[str]]:
    warnings: list[str] = []
    exponent = 1.0
    if schedule is not None and schedule.exponent is not None:
        exponent = schedule.exponent
    if override is not None:
        return FeeTerms(override, exponent, f"user-entered taker rate {override:.2%}"), warnings
    if error:
        warnings.append(f"Fee schedule unavailable ({error}); fees assumed 0%")
        return FeeTerms(source="assumed 0% (fee schedule unavailable)"), warnings
    assert schedule is not None
    warnings.extend(schedule.warnings)
    if schedule.fees_enabled is False:
        return FeeTerms(source=f"market reports fees disabled ({schedule.source_url})"), warnings
    if schedule.rate is None:
        return FeeTerms(source="assumed 0% (market payload carries no fee schedule)"), warnings
    if exponent != 1:
        warnings.append(
            f"Fee exponent {exponent:g} applied as (p × (1 − p)) ** {exponent:g}; verify against "
            "Polymarket's fee documentation"
        )
    source = f"market fee schedule, taker rate {schedule.rate:.2%} ({schedule.source_url})"
    return FeeTerms(schedule.rate, exponent, source), warnings


def _default_candidates(workspace: Workspace, primary: str) -> list[str]:
    linked = [
        r.to_market if r.from_market == primary else r.from_market
        for r in workspace.relationship_details(primary)
    ]
    event_id = workspace.require(primary)["event_id"]
    siblings = (
        [
            r["market_id"]
            for r in workspace.store.all(
                "SELECT market_id FROM markets WHERE event_id=? ORDER BY market_id", (event_id,)
            )
        ]
        if event_id
        else []
    )
    return [m for m in dict.fromkeys(linked + siblings) if m != primary]


def _smallest(predicate: Callable[[float], bool], high: float) -> float:
    """Smallest q in [0, high] with predicate(q), for a predicate that turns true and stays."""
    low = 0.0
    while high - low > 1e-6:
        mid = (low + high) / 2
        if predicate(mid):
            high = mid
        else:
            low = mid
    return high


def _largest(predicate: Callable[[float], bool], high: float) -> float:
    """Largest q in [0, high] with predicate(q), for a predicate that is true then false."""
    low = 0.0
    while high - low > 1e-6:
        mid = (low + high) / 2
        if predicate(mid):
            low = mid
        else:
            high = mid
    return low


def analyze_hedge(
    workspace: Workspace,
    primary: PrimaryInput,
    *,
    candidates: Sequence[str] | None = None,
    sizing: SizingInput,
    fee_rate: float | None = None,
    scenario_probabilities: dict[str, float] | None = None,
    reduce_fraction: float = 0.5,
) -> HedgeAnalysis:
    if fee_rate is not None and not 0 <= fee_rate <= 1:
        raise ValueError("fee_rate must be between 0 and 1")
    if not 0 <= reduce_fraction <= 1:
        raise ValueError("reduce_fraction must be between 0 and 1")
    workspace.require(primary.market)
    if workspace.yes_no(primary.market) is None:
        raise ValueError("The primary market must be a Yes/No market")
    warnings: list[str] = []
    if candidates is None:
        candidate_ids = _default_candidates(workspace, primary.market)
    else:
        candidate_ids = [c for c in dict.fromkeys(candidates) if c != primary.market]
        for market_id in candidate_ids:
            workspace.require(market_id)
    excluded = [
        ExcludedOut(market_id=m, reason="not a Yes/No market")
        for m in candidate_ids
        if workspace.yes_no(m) is None
    ]
    candidate_ids = [m for m in candidate_ids if workspace.yes_no(m) is not None]
    if len(candidate_ids) > MAX_CANDIDATES:
        warnings.append(
            f"{len(candidate_ids)} candidate markets; only the first {MAX_CANDIDATES} are analysed"
        )
        candidate_ids = candidate_ids[:MAX_CANDIDATES]

    # Every network read happens before anything is computed or returned.
    markets = [primary.market, *candidate_ids]
    books = {m: workspace.book(m) for m in markets}
    schedules: dict[str, tuple[FeeSchedule | None, str | None]] = {}
    for market_id in markets:
        try:
            schedules[market_id] = (workspace.fee_schedule(market_id), None)
        except PublicDataError as exc:
            schedules[market_id] = (None, str(exc))

    fees: dict[str, FeeTerms] = {}
    for market_id in markets:
        schedule, error = schedules[market_id]
        terms, fee_warnings = _fee_terms(schedule, fee_rate, error)
        fees[market_id] = terms
        warnings.extend(f"{market_id}: {w}" for w in fee_warnings)

    constraint_set = build_constraints(workspace, markets)
    warnings.extend(constraint_set.warnings)
    labels = constraint_set.labels

    primary_leg = Leg(primary.market, primary.side, primary.shares, primary.entry_price)
    _, primary_bids, book_warnings = _side_book(books[primary.market], workspace, primary.side)
    warnings.extend(book_warnings)
    exit_fill = (
        vwap_for_shares(primary_bids, primary.shares, fees[primary.market])
        if primary_bids
        else None
    )
    if exit_fill and exit_fill.insufficient_depth:
        warnings.append(
            f"Visible bids fill only {exit_fill.shares:g} of {primary.shares:g} primary shares; "
            "exit value counts the unfilled shares at 0"
        )
    if exit_fill is None:
        warnings.append("No visible bids for the primary side; exit value is unavailable")

    results = [
        _candidate(
            workspace,
            constraint_set,
            primary,
            primary_leg,
            exit_fill,
            market_id,
            side,
            books[market_id],
            fees[market_id],
            sizing,
            scenario_probabilities,
        )
        for market_id in candidate_ids
        for side in ("YES", "NO")
    ]
    rank = {kind: i for i, kind in enumerate(CLASSES)}
    results.sort(
        key=lambda r: (
            r.insufficient_depth,
            rank[r.kind],
            -(r.capital_efficiency if r.capital_efficiency is not None else float("-inf")),
        )
    )

    baselines = _baselines(constraint_set, primary, primary_leg, exit_fill, primary_bids,
                           fees[primary.market], reduce_fraction)  # fmt: skip
    sources = list(dict.fromkeys(f.source for f in fees.values()))
    fee_line = "fees: " + "; ".join(sources)
    probabilities = "provided" if scenario_probabilities else NOT_PROVIDED
    limitations = [
        "Hypothetical analysis of positions you typed in; nothing is read from an account and "
        "nothing is placed.",
        "Each candidate is a single contract and side; combinations are not optimised.",
        "Only verified mutually_exclusive, exhaustive and implication relationships between "
        "Yes/No markets, and neg-risk events, remove scenarios. Everything else is context.",
        DEPTH_NOTE,
        fee_line,
        "The primary entry price is taken as all-in (any fee already paid).",
        f"probabilities: {probabilities}"
        + ("" if scenario_probabilities else " — expected values are not computed"),
    ]
    return HedgeAnalysis(
        primary=primary,
        primary_label=labels.get(primary.market, primary.market),
        sizing=sizing,
        reduce_fraction=reduce_fraction,
        fees=fee_line,
        fee_terms=[
            FeeOut(market_id=m, rate=t.rate, exponent=t.exponent, source=t.source)
            for m, t in fees.items()
        ],
        exit=_fill_out(exit_fill) if exit_fill else None,
        baselines=baselines,
        candidates=results,
        excluded=excluded,
        constraints=[
            ConstraintOut(kind=c.kind, members=list(c.members), provenance=c.provenance)
            for c in constraint_set.constraints
        ],
        context=[ContextOut(**c.__dict__) for c in constraint_set.context],
        probabilities=probabilities,
        warnings=warnings,
        limitations=limitations,
    )


def _downgrade(kind: str, losing: bool) -> str:
    if kind != "guaranteed_arbitrage":
        return kind
    return "full_downside_hedge" if losing else "no_protection"


def _candidate(
    workspace: Workspace,
    constraint_set: ConstraintSet,
    primary: PrimaryInput,
    primary_leg: Leg,
    exit_fill: Fill | None,
    market_id: str,
    side: Side,
    book: MarketBook,
    fee: FeeTerms,
    sizing: SizingInput,
    probabilities: dict[str, float] | None,
) -> CandidateResult:
    warnings: list[str] = []
    keep = [primary.market, market_id]
    space = scenario_space(constraint_set, keep)
    warnings.extend(space.warnings)
    scenarios = space.scenarios
    asks, _, book_warnings = _side_book(book, workspace, side)
    warnings.extend(book_warnings)
    probe = Leg(market_id, side, 1, 0)

    primary_net = {s: primary_leg.net(s) for s in scenarios}
    losing_paid = [s for s in scenarios if primary_net[s] < 0 and probe.pays(s)]
    target = min(losing_paid, key=lambda s: primary_net[s]) if losing_paid else None
    wins = [s for s in scenarios if primary_leg.pays(s)]

    def cost(q: float) -> float:
        return vwap_for_shares(asks, q, fee).cost

    depth = visible_shares(asks)
    closed_form = None
    insufficient = False
    if sizing.mode == "shares":
        fill = vwap_for_shares(asks, sizing.value, fee)
        insufficient = fill.insufficient_depth
    elif sizing.mode == "budget":
        fill = shares_for_budget(asks, sizing.value, fee)
        insufficient = fill.insufficient_depth
    elif sizing.mode == "max_loss_in_target":
        limit = -sizing.value
        if target is None:
            warnings.append("No losing scenario in which this candidate pays; not sized")
            fill = vwap_for_shares(asks, 0, fee)
        else:
            base = primary_net[target]
            best = asks[0].price if asks else None
            if best is not None and best < 1:
                closed_form = max(0.0, (-base - sizing.value) / (1 - best))

            def reaches(q: float) -> bool:
                return base + q - cost(q) >= limit - _EPS

            if reaches(0):
                q = 0.0
            elif not reaches(depth):
                q, insufficient = depth, True
                warnings.append(
                    f"Visible asks ({depth:g} shares) cannot bring the target scenario loss "
                    f"within {sizing.value:g}"
                )
            else:
                q = _smallest(reaches, depth)
            fill = vwap_for_shares(asks, q, fee)
    else:  # min_retained_profit
        if not wins:
            warnings.append("The primary never pays in a feasible scenario; not sized")
            fill = vwap_for_shares(asks, 0, fee)
        else:

            def retained(q: float) -> float:
                c = cost(q)
                return min(primary_net[s] + (q if probe.pays(s) else 0) - c for s in wins)

            if retained(0) < sizing.value - _EPS:
                q = 0.0
                warnings.append(
                    f"The primary's win P&L is already below {sizing.value:g}; no hedge fits"
                )
            elif retained(depth) >= sizing.value - _EPS:
                q = depth
                warnings.append("Sized to all visible asks; a larger hedge may also fit")
            else:
                q = _largest(lambda x: retained(x) >= sizing.value - _EPS, depth)
            fill = vwap_for_shares(asks, q, fee)
    if not asks:
        warnings.append("No visible asks for this side")

    shares = fill.shares
    price = min(1.0, fill.cost / shares) if shares > _EPS else 0.0
    hedge_leg = Leg(market_id, side, shares, price)
    result = classify([primary_leg], [hedge_leg], scenarios)
    kind = _downgrade(result.kind, bool(result.losing)) if insufficient else result.kind
    if insufficient:
        warnings.append(
            f"insufficient_depth: evaluated at the {shares:g} shares the visible book fills"
        )

    exit_value = exit_fill.proceeds if exit_fill else None
    rows: list[ScenarioRow] = []
    covered = {s for s in result.covered}
    losing = {s for s in result.losing}
    keys = {s: scenario_key(s, keep) for s in scenarios}
    probs, prob_status = _probabilities(probabilities, list(keys.values()))
    for i, scenario in enumerate(scenarios):
        p_row, h_row, c_row = result.primary.rows[i], result.hedge.rows[i], result.combined.rows[i]
        pays = primary.shares if primary_leg.pays(scenario) else 0.0
        incremental = None if exit_value is None else pays - exit_value
        rows.append(
            ScenarioRow(
                key=keys[scenario],
                label=scenario.label,
                primary_lifetime=p_row.net,
                hedge=h_row.net,
                combined_lifetime=c_row.net,
                primary_incremental=incremental,
                combined_incremental=None if incremental is None else incremental + h_row.net,
                losing=scenario in losing,
                covered=scenario in covered,
                probability=None if probs is None else probs[keys[scenario]],
            )
        )
    combined = [r.combined_lifetime for r in rows]
    incremental_values = [
        r.combined_incremental for r in rows if r.combined_incremental is not None
    ]
    spent = fill.cost
    reduction = sum(
        max(0.0, -r.primary_lifetime) - max(0.0, -r.combined_lifetime) for r in rows if r.covered
    )
    expected = loss_probability = shortfall = None
    if probs is not None:
        expected = sum(probs[r.key] * r.combined_lifetime for r in rows)
        loss_probability = sum(probs[r.key] for r in rows if r.combined_lifetime < 0)
        tail = sum(probs[r.key] * -r.combined_lifetime for r in rows if r.combined_lifetime < 0)
        shortfall = tail / loss_probability if loss_probability > 0 else None
    return CandidateResult(
        market=market_id,
        side=side,
        label=constraint_set.labels.get(market_id, market_id),
        kind=kind,
        insufficient_depth=insufficient,
        hedge_shares=shares,
        hedge_cost=spent,
        fill=_fill_out(fill),
        closed_form_estimate=closed_form,
        scenarios=rows,
        target_scenario=keys[target] if target is not None else None,
        target_pnl=next((r.combined_lifetime for r in rows if target and r.key == keys[target]),
                        None),  # fmt: skip
        primary_win_pnl=min((r.combined_lifetime for r, s in zip(rows, scenarios, strict=True)
                             if primary_leg.pays(s)), default=None),  # fmt: skip
        min_pnl=min(combined),
        max_pnl=max(combined),
        worst_case_change=result.worst_case_change,
        incremental_min=min(incremental_values) if incremental_values else None,
        incremental_max=max(incremental_values) if incremental_values else None,
        covered=[keys[s] for s in result.covered],
        uncovered=[keys[s] for s in result.uncovered],
        capital_efficiency=reduction / spent if spent > _EPS else None,
        probabilities=prob_status,
        expected_pnl=expected,
        probability_of_loss=loss_probability,
        expected_shortfall=shortfall,
        constraints=[
            ConstraintOut(kind=c.kind, members=list(c.members), provenance=c.provenance)
            for c in space.constraints
        ],
        warnings=warnings,
    )


def _probabilities(
    given: dict[str, float] | None, keys: list[str]
) -> tuple[dict[str, float] | None, str]:
    if not given:
        return None, NOT_PROVIDED
    if set(given) != set(keys):
        return None, (
            "not applied: the probabilities must name exactly this candidate's scenarios ("
            + ", ".join(keys)
            + ")"
        )
    if any(not 0 <= p <= 1 for p in given.values()):
        return None, "not applied: each probability must be between 0 and 1"
    total = sum(given.values())
    if abs(total - 1) > PROBABILITY_TOLERANCE:
        return None, f"not applied: probabilities sum to {total:g}, not 1"
    return dict(given), "provided"


def _baselines(
    constraint_set: ConstraintSet,
    primary: PrimaryInput,
    primary_leg: Leg,
    exit_fill: Fill | None,
    bids: list[BookLevel],
    fee: FeeTerms,
    reduce_fraction: float,
) -> list[Baseline]:
    space = scenario_space(constraint_set, [primary.market])
    keys = {s: scenario_key(s, [primary.market]) for s in space.scenarios}
    entry = primary.shares * primary.entry_price

    def baseline(name, description, values: dict[Scenario, float], warnings) -> Baseline:
        by_key = {keys[s]: v for s, v in values.items()}
        return Baseline(
            name=name,
            description=description,
            pnl_by_scenario=by_key,
            min_pnl=min(by_key.values()),
            max_pnl=max(by_key.values()),
            warnings=warnings,
        )

    unchanged = {s: primary_leg.net(s) for s in space.scenarios}
    result = [baseline("unchanged", "Hold the primary as entered", unchanged, [])]
    if exit_fill is not None:
        realised = exit_fill.proceeds - entry
        result.append(
            baseline(
                "exit",
                "Sell the whole primary now at the visible bid VWAP, after taker fees",
                {s: realised for s in space.scenarios},
                ["visible bids do not fill the whole position"]
                if exit_fill.insufficient_depth
                else [],
            )
        )
        sold = primary.shares * reduce_fraction
        partial = vwap_for_shares(bids, sold, fee)
        kept = primary.shares - sold
        result.append(
            baseline(
                "reduce",
                f"Sell {reduce_fraction:.0%} now at the visible bid VWAP and hold the rest",
                {
                    s: partial.proceeds
                    - sold * primary.entry_price
                    + kept * ((1.0 if primary_leg.pays(s) else 0.0) - primary.entry_price)
                    for s in space.scenarios
                },
                ["visible bids do not fill the reduction"] if partial.insufficient_depth else [],
            )
        )
    return result


__all__ = ["HedgeAnalysis", "PrimaryInput", "SizingInput", "analyze_hedge"]
