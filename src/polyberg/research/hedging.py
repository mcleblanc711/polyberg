"""Hedge explorer over a hypothetical primary position (M03). Analysis only.

Given a primary leg the user types in (never read from an account), each candidate contract
and side is priced against the live public book, sized by one of four modes, and evaluated
over the feasible scenarios that verified relationships and neg-risk events allow. Classes
come from ``scenarios.classify``. Expected values appear only when the user supplies scenario
probabilities. Nothing is stored and nothing is placed.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from fractions import Fraction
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
_FEE_MARGIN = Fraction(1, 10**9)  # relative bound on an approximate fee power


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
    available: bool  # False when there is no visible bid to sell into
    pnl_by_scenario: dict[str, float]
    min_pnl: float | None
    max_pnl: float | None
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


def _smallest(predicate: Callable[[float], bool], high: float, low: float = 0.0) -> float:
    """Smallest q in [low, high] with predicate(q), for a predicate that turns true and stays."""
    while high - low > 1e-6:
        mid = (low + high) / 2
        if predicate(mid):
            high = mid
        else:
            low = mid
    return high


def _largest(predicate: Callable[[float], bool], high: float, low: float = 0.0) -> float:
    """Largest q in [low, high] with predicate(q), for a predicate that is true then false."""
    while high - low > 1e-6:
        mid = (low + high) / 2
        if predicate(mid):
            low = mid
        else:
            high = mid
    return low


def _bounds(asks: Sequence[BookLevel]) -> list[float]:
    """Share counts at which each visible ask level starts and ends: [0, s1, s1+s2, ...].

    Within one level the cost is linear in the shares bought, so every P&L figure is linear
    (or, for a minimum over scenarios, concave) between consecutive bounds. Across levels it
    need not be monotone: a level whose price plus fee exceeds $1 reverses the improvement.
    """
    bounds, total = [0.0], Fraction(0)
    for level in asks:
        if level.size > 0:
            total += Fraction(repr(float(level.size)))  # exact, as the fill walks them
            bounds.append(float(total))
    return bounds


def _concave_peak(g: Callable[[float], float], low: float, high: float) -> float:
    """Where a concave ``g`` is highest on [low, high] (ternary search)."""
    for _ in range(200):
        if high - low <= 1e-9:
            break
        a, b = low + (high - low) / 3, high - (high - low) / 3
        if g(a) < g(b):
            low = a
        else:
            high = b
    return (low + high) / 2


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

    # Excluded candidates still go in, so their relationships are returned as context; the
    # constraint set never makes them contracts.
    constraint_set = build_constraints(workspace, [*markets, *(e.market_id for e in excluded)])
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
            "the incremental view counts the unfilled shares at 0"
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
            rank[r.kind],
            -(r.capital_efficiency if r.capital_efficiency is not None else float("-inf")),
            r.insufficient_depth,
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

            def target_pnl(q: float) -> float:
                return base + q - cost(q)

            def reaches(q: float) -> bool:
                return target_pnl(q) >= limit - _EPS

            # Level by level: the first level whose end reaches the limit holds the smallest
            # size, and the target P&L is linear inside it.
            bounds = _bounds(asks)
            found = None
            if reaches(0):
                found = 0.0
            for low, high in zip(bounds, bounds[1:], strict=False):
                if found is None and reaches(high):
                    found = _smallest(reaches, high, low)
            if found is not None:
                q = found
            elif not asks:
                q, insufficient = 0.0, True
                warnings.append(
                    f"No visible asks; the target scenario loss cannot be brought within "
                    f"{sizing.value:g}"
                )
            else:
                q = max(bounds, key=target_pnl)  # the closest the visible book gets
                last = asks[-1].price
                more_helps = q == bounds[-1] and last + fee.per_share(last) < 1
                insufficient = more_helps
                warnings.append(
                    f"Visible asks ({depth:g} shares) cannot bring the target scenario loss "
                    f"within {sizing.value:g}; sized at {q:g} shares, the closest they get"
                    + ("" if more_helps else " (each further share costs more than it pays)")
                )
            fill = vwap_for_shares(asks, q, fee)
    else:  # min_retained_profit
        if not wins:
            warnings.append("The primary never pays in a feasible scenario; not sized")
            fill = vwap_for_shares(asks, 0, fee)
        else:

            def retained(q: float) -> float:
                c = cost(q)
                return min(primary_net[s] + (q if probe.pays(s) else 0) - c for s in wins)

            def keeps(q: float) -> bool:
                return retained(q) >= sizing.value - _EPS

            # Largest q: walk the levels from the top. ``retained`` is concave inside a level
            # (a minimum of linear functions), so from its peak to the level's end it only
            # falls, and bisection there is exact.
            bounds = _bounds(asks)
            found = None
            if len(bounds) > 1 and keeps(bounds[-1]):
                found = bounds[-1]
                warnings.append("Sized to all visible asks; a larger hedge may also fit")
            for low, high in reversed(list(zip(bounds, bounds[1:], strict=False))):
                if found is not None:
                    break
                peak = _concave_peak(retained, low, high)
                if keeps(peak):
                    found = _largest(keeps, high, peak)
            if found is None and keeps(0):
                found = 0.0
            if found is None:
                found = 0.0
                warnings.append(
                    f"The primary's win P&L is below {sizing.value:g} at every visible hedge "
                    "size; no hedge fits"
                )
            q = found
            fill = vwap_for_shares(asks, q, fee)
    if not asks:
        warnings.append("No visible asks for this side")

    shares = fill.shares
    result = classify([primary_leg], _hedge_legs(market_id, side, fill), scenarios)
    guarded_kind = result.kind
    if result.kind == "guaranteed_arbitrage" and fill.fees_approximate:
        # A fee power with no rational value is only approximated: arbitrage must survive a
        # fee bound above any rounding in that approximation.
        bound = fill.exact_fees * (1 + _FEE_MARGIN) + Fraction(1, 10**12)
        upper = classify([primary_leg], _hedge_legs(market_id, side, fill, bound), scenarios)
        if upper.kind != "guaranteed_arbitrage":
            # Only the class changes: every figure still reconciles with the displayed fill.
            guarded_kind = upper.kind
            warnings.append(
                "Not reported as arbitrage: the combined minimum is positive only by less "
                "than the rounding of an approximate fee power"
            )
    kind = _downgrade(guarded_kind, bool(result.losing)) if insufficient else guarded_kind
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
    if probs is not None and not space.complete:
        probs, prob_status = (
            None,
            (
                "not applied: the feasible scenarios are unresolved (the enumeration cap forced a "
                "fallback), so expected values are unavailable"
            ),
        )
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
        target_pnl=next(
            (r.combined_lifetime for r in rows if target and r.key == keys[target]), None
        ),  # fmt: skip
        primary_win_pnl=min(
            (
                r.combined_lifetime
                for r, s in zip(rows, scenarios, strict=True)
                if primary_leg.pays(s)
            ),
            default=None,
        ),  # fmt: skip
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


def _hedge_legs(market_id: str, side: Side, fill: Fill, fees: Fraction | None = None) -> list[Leg]:
    """The fill as exact legs: the shares at their fee-free VWAP, plus the taker fees as a
    leg that never pays (``price`` 1, ``shares`` = the fee in dollars).

    So the class is decided on the exact executable cost: never a unit price rebuilt from a
    float total, and never clamped when price plus fee exceeds $1 a share.
    """
    if fill.exact_shares <= 0:
        return [Leg(market_id, side, 0, 0)]
    legs = [Leg(market_id, side, fill.exact_shares, fill.exact_notional / fill.exact_shares)]
    fees = fill.exact_fees if fees is None else fees
    if fees > 0:
        legs.append(Leg(f"taker-fee:{market_id}", "YES", fees, Fraction(1)))
    return legs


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

    def baseline(name, description, values: dict[Scenario, float], warnings) -> Baseline:
        by_key = {keys[s]: v for s, v in values.items()}
        return Baseline(
            name=name,
            description=description,
            available=True,
            pnl_by_scenario=by_key,
            min_pnl=min(by_key.values()),
            max_pnl=max(by_key.values()),
            warnings=warnings,
        )

    def held(sold: Fill, scenario: Scenario) -> float:
        """Sell what the bids fill, hold the rest to resolution."""
        kept = primary.shares - sold.shares
        pays = 1.0 if primary_leg.pays(scenario) else 0.0
        return (
            sold.proceeds - sold.shares * primary.entry_price + kept * (pays - primary.entry_price)
        )

    def unavailable(name, description) -> Baseline:
        return Baseline(
            name=name,
            description=description,
            available=False,
            pnl_by_scenario={},
            min_pnl=None,
            max_pnl=None,
            warnings=["No visible bids for the primary side; selling now is unavailable"],
        )

    unchanged = {s: primary_leg.net(s) for s in space.scenarios}
    result = [baseline("unchanged", "Hold the primary as entered", unchanged, [])]
    exit_text = "Sell the whole primary now at the visible bid VWAP, after taker fees"
    reduce_text = f"Sell {reduce_fraction:.0%} now at the visible bid VWAP and hold the rest"
    if exit_fill is None or exit_fill.shares <= _EPS:
        return [*result, unavailable("exit", exit_text), unavailable("reduce", reduce_text)]
    for name, text, sold in (
        ("exit", exit_text, exit_fill),
        ("reduce", reduce_text, vwap_for_shares(bids, primary.shares * reduce_fraction, fee)),
    ):
        notes = []
        if sold.insufficient_depth:
            notes.append(
                f"Visible bids fill only {sold.shares:g} of {sold.requested:g} shares; the "
                f"other {primary.shares - sold.shares:g} are held to resolution"
            )
        result.append(baseline(name, text, {s: held(sold, s) for s in space.scenarios}, notes))
    return result


__all__ = ["HedgeAnalysis", "PrimaryInput", "SizingInput", "analyze_hedge"]
