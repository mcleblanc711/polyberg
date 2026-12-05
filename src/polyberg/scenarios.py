"""Scenario and payoff engine shared by arbitrage checks and hedge analysis.

Contracts are binary propositions named by string ids. A *scenario* is the set of
contract ids that resolve YES; every other contract resolves NO. Constraints say
which combinations the resolution rules make impossible:

- ``exactly_one``: exactly one member resolves YES (a complete neg-risk event).
- ``at_most_one``: no two members both resolve YES (mutually exclusive).
- ``at_least_one``: some member resolves YES (exhaustive).
- ``implies``: ``(a, b)`` — if a resolves YES then b resolves YES.

Only logic removes scenarios. Nothing here estimates a probability; payoffs are
computed from legs and prices, never labelled by hand.

Pure: no network, no disk, no environment, standard library only. It must not
import ``polyberg.research``, the legacy loaders, collectors or account modules
(``tests/test_scenarios.py`` checks this in a fresh interpreter).
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

CONSTRAINT_KINDS = ("exactly_one", "at_most_one", "at_least_one", "implies")
SIDES = ("YES", "NO")
CLASSES = ("guaranteed_arbitrage", "full_downside_hedge", "partial_hedge", "no_protection")
NONE_LABEL = "none of these"
EPS = 1e-9
DEFAULT_CAP = 4096  # candidate scenarios before filtering


class ScenarioError(ValueError):
    """Invalid contracts, constraints or legs, or a scenario space over the cap."""


@dataclass(frozen=True)
class Constraint:
    kind: str
    members: tuple[str, ...]
    provenance: str = ""


@dataclass(frozen=True)
class Scenario:
    yes: frozenset[str]
    label: str


@dataclass(frozen=True)
class Leg:
    contract_id: str
    side: str  # "YES" | "NO"
    shares: float
    price: float  # per share, 0..1
    source: str = ""  # free text: "held", "what-if", "primary", "candidate", ...
    label: str = ""

    def __post_init__(self) -> None:
        if self.side not in SIDES:
            raise ScenarioError(f"leg {self.contract_id!r}: side must be YES or NO")
        if not (self.shares >= 0):
            raise ScenarioError(f"leg {self.contract_id!r}: shares must be ≥ 0")
        if not (0.0 <= self.price <= 1.0):
            raise ScenarioError(f"leg {self.contract_id!r}: price must be between 0 and 1")

    def pays(self, scenario: Scenario) -> bool:
        held_yes = self.contract_id in scenario.yes
        return held_yes if self.side == "YES" else not held_yes

    def cost(self, fee_rate: float = 0.0) -> float:
        return self.price * self.shares * (1 + fee_rate)

    def net(self, scenario: Scenario, fee_rate: float = 0.0) -> float:
        payout = self.shares if self.pays(scenario) else 0.0
        return payout - self.cost(fee_rate)


@dataclass(frozen=True)
class PayoffRow:
    scenario: Scenario
    leg_nets: tuple[float, ...]  # aligned to PayoffMatrix.legs
    net: float


@dataclass(frozen=True)
class PayoffMatrix:
    legs: tuple[Leg, ...]
    rows: tuple[PayoffRow, ...]
    fee_rate: float
    total_cost: float


@dataclass(frozen=True)
class Summary:
    worst: PayoffRow | None
    best: PayoffRow | None
    guaranteed_min: float | None
    locked_profit: bool
    locked_loss: bool


@dataclass(frozen=True)
class Classification:
    kind: str  # one of CLASSES
    primary: PayoffMatrix
    hedge: PayoffMatrix
    combined: PayoffMatrix
    losing: tuple[Scenario, ...]  # primary net < 0
    covered: tuple[Scenario, ...]  # losing, and the hedge legs net > 0
    uncovered: tuple[Scenario, ...]  # losing, and the hedge legs do not net > 0
    primary_worst: float | None
    combined_worst: float | None
    worst_case_change: float | None  # combined_worst - primary_worst (< 0: worse)


# --- constraints and enumeration --------------------------------------------


def _validate(contracts: Sequence[str], constraints: Sequence[Constraint]) -> None:
    seen: set[str] = set()
    for cid in contracts:
        if not isinstance(cid, str) or not cid:
            raise ScenarioError("contract ids must be non-empty strings")
        if cid in seen:
            raise ScenarioError(f"duplicate contract id {cid!r}")
        seen.add(cid)
    for c in constraints:
        if c.kind not in CONSTRAINT_KINDS:
            raise ScenarioError(f"unknown constraint kind {c.kind!r}")
        members = tuple(c.members)
        if len(members) < 2:
            raise ScenarioError(f"{c.kind} constraint needs at least two members")
        if c.kind == "implies" and len(members) != 2:
            raise ScenarioError("implies constraint needs exactly two members (a, b)")
        if len(set(members)) != len(members):
            raise ScenarioError(f"{c.kind} constraint repeats a member")
        unknown = [m for m in members if m not in seen]
        if unknown:
            raise ScenarioError(f"{c.kind} constraint names unknown contract {unknown[0]!r}")


def satisfies(yes: frozenset[str], constraint: Constraint) -> bool:
    count = sum(1 for m in constraint.members if m in yes)
    if constraint.kind == "exactly_one":
        return count == 1
    if constraint.kind == "at_most_one":
        return count <= 1
    if constraint.kind == "at_least_one":
        return count >= 1
    a, b = constraint.members
    return a not in yes or b in yes


def default_label(yes: Iterable[str], contracts: Sequence[str], labels: Mapping[str, str]) -> str:
    yes = frozenset(yes)  # once: ``yes`` may be a one-shot iterator
    chosen = [cid for cid in contracts if cid in yes]
    if not chosen:
        return NONE_LABEL
    return " + ".join(labels.get(cid, cid) for cid in chosen)


def enumerate_scenarios(
    contracts: Sequence[str],
    constraints: Sequence[Constraint] = (),
    *,
    labels: Mapping[str, str] | None = None,
    cap: int = DEFAULT_CAP,
) -> list[Scenario]:
    """Every YES-set over ``contracts`` that satisfies all ``constraints``.

    Contracts in an exclusive group (``exactly_one`` / ``at_most_one``) are chosen
    once per group — one member, or none where the group allows it — rather than
    looping over all 2ⁿ assignments. A contract already placed by an earlier group
    is not chosen again; every constraint is then re-checked as a filter, so
    overlapping groups stay correct. Remaining contracts are free booleans.

    Order is deterministic: dimensions follow the first contract they cover in
    ``contracts`` order; within a group, members in constraint order and then
    "none"; a free contract YES before NO. Raises ``ScenarioError`` when the
    product before filtering exceeds ``cap`` — never truncates.
    """
    contracts = list(contracts)
    constraints = list(constraints)
    _validate(contracts, constraints)
    labels = dict(labels or {})
    position = {cid: i for i, cid in enumerate(contracts)}

    # (sort position, options) — each option is the tuple of contracts set YES.
    dimensions: list[tuple[int, list[tuple[str, ...]]]] = []
    placed: set[str] = set()
    for c in constraints:
        if c.kind not in ("exactly_one", "at_most_one"):
            continue
        fresh = [m for m in c.members if m not in placed]
        if not fresh:
            continue
        options: list[tuple[str, ...]] = [(m,) for m in fresh]
        # "none of the fresh members" is possible unless this is an exactly_one whose
        # members are all fresh (then one of them must be YES). Filters decide the rest.
        if c.kind == "at_most_one" or len(fresh) < len(c.members):
            options.append(())
        placed.update(fresh)
        dimensions.append((min(position[m] for m in fresh), options))
    for cid in contracts:
        if cid not in placed:
            dimensions.append((position[cid], [(cid,), ()]))
    dimensions.sort(key=lambda d: d[0])

    total = math.prod(len(opts) for _, opts in dimensions)
    if total > cap:
        # Decimal formats any int exactly; f"{total}" hits the interpreter's 4300-digit
        # str limit for a few thousand free contracts and raises a plain ValueError.
        raise ScenarioError(
            f"{Decimal(total)} candidate scenarios exceed the cap of {cap}; "
            "narrow the contracts or add constraints"
        )

    scenarios: list[Scenario] = []
    for combo in itertools.product(*(opts for _, opts in dimensions)):
        yes = frozenset(cid for option in combo for cid in option)
        if all(satisfies(yes, c) for c in constraints):
            scenarios.append(Scenario(yes, default_label(yes, contracts, labels)))
    return scenarios


def project(scenarios: Iterable[Scenario], keep: Iterable[str]) -> list[Scenario]:
    """Restrict scenarios to the contracts in ``keep``.

    Scenarios that become identical are merged in first-seen order; the merged
    label joins the distinct original labels with " or ", each once, in first-seen
    order (labels ``A``, ``B``, ``A`` merge to ``"A or B"``).
    """
    keep_set = frozenset(keep)
    merged: dict[frozenset[str], list[str]] = {}
    for scenario in scenarios:
        yes = scenario.yes & keep_set
        names = merged.setdefault(yes, [])
        if scenario.label not in names:
            names.append(scenario.label)
    return [Scenario(yes, " or ".join(names)) for yes, names in merged.items()]


# --- payoffs -----------------------------------------------------------------


def payoff_matrix(
    legs: Sequence[Leg], scenarios: Sequence[Scenario], *, fee_rate: float = 0.0
) -> PayoffMatrix:
    """Per-scenario, per-leg net P&L.

    A YES leg pays ``shares`` when its contract is in the scenario's YES set; a NO
    leg pays ``shares`` when it is not (a contract the scenario does not mention
    resolves NO). Cost is ``price × shares × (1 + fee_rate)``. Values are not
    rounded here; presentation layers round.
    """
    # A Decimal NaN raises InvalidOperation on comparison; report it like any other bad fee.
    if (isinstance(fee_rate, Decimal) and fee_rate.is_nan()) or not (fee_rate >= 0):
        raise ScenarioError("fee_rate must be ≥ 0")
    legs = tuple(legs)
    rows = []
    for scenario in scenarios:
        nets = tuple(leg.net(scenario, fee_rate) for leg in legs)
        rows.append(PayoffRow(scenario, nets, sum(nets)))
    return PayoffMatrix(
        legs=legs,
        rows=tuple(rows),
        fee_rate=fee_rate,
        total_cost=sum(leg.cost(fee_rate) for leg in legs),
    )


def summarize(matrix: PayoffMatrix) -> Summary:
    """Worst, best and guaranteed minimum over the matrix's scenarios.

    The first row wins ties, so the result follows scenario order.
    """
    rows = matrix.rows
    if not rows:
        return Summary(None, None, None, False, False)
    worst = min(rows, key=lambda r: r.net)
    best = max(rows, key=lambda r: r.net)
    return Summary(
        worst=worst,
        best=best,
        guaranteed_min=worst.net,
        locked_profit=worst.net > EPS,
        locked_loss=best.net < -EPS,
    )


def classify(
    primary_legs: Sequence[Leg],
    hedge_legs: Sequence[Leg],
    scenarios: Sequence[Scenario],
    *,
    fee_rate: float = 0.0,
) -> Classification:
    """Classify what ``hedge_legs`` do for ``primary_legs`` over ``scenarios``.

    A scenario is *losing* when the primary legs net below zero, and *covered*
    when the hedge legs net above zero in it. The result is
    ``guaranteed_arbitrage`` when the combined minimum is above zero; otherwise
    ``full_downside_hedge`` when every losing scenario is covered,
    ``partial_hedge`` when some are, and ``no_protection`` when none are or
    nothing loses.

    Every figure here is computed in exact rational arithmetic on the decimal
    values the inputs print as (``0.3`` is 3/10) and converted to float only at
    the end: the signs that decide the class, and the returned matrices, worst
    cases and change in worst case. So a net of ``5e-10`` counts, float dust such
    as ``3 − 0.3·3 − 0.7·3 = 4.4e-16`` does not, and the class can never disagree
    with the returned figures (``guaranteed_arbitrage`` always comes with a
    positive ``combined_worst``). ``payoff_matrix`` itself stays plain float, as
    the legacy calculator needs.
    """
    scenarios = list(scenarios)
    primary_legs, hedge_legs = list(primary_legs), list(hedge_legs)
    payoff_matrix([], [], fee_rate=fee_rate)  # the same fee validation as payoff_matrix
    fee = _exact(fee_rate, "fee_rate")
    primary, primary_exact = _exact_matrix(primary_legs, scenarios, fee)
    hedge, hedge_exact = _exact_matrix(hedge_legs, scenarios, fee)
    combined, combined_exact = _exact_matrix([*primary_legs, *hedge_legs], scenarios, fee)

    losing, covered, uncovered = [], [], []
    for scenario, p_net, h_net in zip(scenarios, primary_exact, hedge_exact, strict=True):
        if p_net < 0:
            losing.append(scenario)
            (covered if h_net > 0 else uncovered).append(scenario)

    p_min = min(primary_exact) if primary_exact else None
    c_min = min(combined_exact) if combined_exact else None
    if c_min is not None and c_min > 0:
        kind = "guaranteed_arbitrage"
    elif losing and not uncovered:
        kind = "full_downside_hedge"
    elif covered:
        kind = "partial_hedge"
    else:
        kind = "no_protection"

    change = None if p_min is None or c_min is None else float(c_min - p_min)
    return Classification(
        kind=kind,
        primary=primary,
        hedge=hedge,
        combined=combined,
        losing=tuple(losing),
        covered=tuple(covered),
        uncovered=tuple(uncovered),
        primary_worst=None if p_min is None else float(p_min),
        combined_worst=None if c_min is None else float(c_min),
        worst_case_change=change,
    )


def _exact(value: float, what: str) -> Fraction:
    """``value`` as the decimal it prints as, exactly (``0.1`` is 1/10).

    Integers (and int subclasses) convert exactly; ``Fraction`` and ``Decimal`` as they
    are; any other real number, including float subclasses such as a float-backed
    ``Enum`` preset, through its plain ``float`` value.
    """
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(int(value))
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ScenarioError(f"{what} must be finite to classify")
        return Fraction(value)
    number = float(value)
    if not math.isfinite(number):
        raise ScenarioError(f"{what} must be finite to classify")
    return Fraction(repr(number))


def _exact_matrix(
    legs: Sequence[Leg], scenarios: Sequence[Scenario], fee: Fraction
) -> tuple[PayoffMatrix, list[Fraction]]:
    """``payoff_matrix`` computed exactly; floats only at the output boundary."""
    costs = []
    for leg in legs:
        shares = _exact(leg.shares, f"leg {leg.contract_id!r} shares")
        price = _exact(leg.price, f"leg {leg.contract_id!r} price")
        costs.append((shares, price * shares * (1 + fee)))
    rows, nets = [], []
    for scenario in scenarios:
        leg_nets = [
            (shares if leg.pays(scenario) else 0) - cost
            for leg, (shares, cost) in zip(legs, costs, strict=True)
        ]
        net = sum(leg_nets, Fraction(0))
        nets.append(net)
        rows.append(PayoffRow(scenario, tuple(float(n) for n in leg_nets), float(net)))
    matrix = PayoffMatrix(
        legs=tuple(legs),
        rows=tuple(rows),
        fee_rate=float(fee),
        total_cost=float(sum((cost for _, cost in costs), Fraction(0))),
    )
    return matrix, nets
