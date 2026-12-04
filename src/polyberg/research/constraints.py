"""Verified relationships and neg-risk events as scenario constraints (M03).

Only logic removes scenarios. A relationship becomes a constraint only when it is of a
deterministic kind, the user has verified it, and both of its markets are plain Yes/No markets.
A neg-risk event the workspace knows completely becomes ``exactly_one`` over its markets; an
incomplete or augmented one becomes ``at_most_one`` with a warning. Everything else is returned
as context and never constrains.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from polyberg.research.models import RELATIONSHIP_CLASSES, Event, Identification
from polyberg.research.workspace import Workspace
from polyberg.scenarios import (
    DEFAULT_CAP,
    NONE_LABEL,
    Constraint,
    Scenario,
    ScenarioError,
    enumerate_scenarios,
)

NOT_YES_NO = "not a Yes/No market"
# Markets a chain of verified constraints may add beyond the requested ones. Implication
# chains enumerate as free booleans, so the scenario count can double with each one.
MAX_LINKED = 8
UNIDENTIFIED = "A child contract could not be identified"
_KINDS = {
    "mutually_exclusive": "at_most_one",
    "exhaustive": "at_least_one",
    "implication": "implies",
}


@dataclass(frozen=True)
class ContextRelationship:
    relationship_id: int
    from_market: str
    to_market: str
    kind: str
    relationship_class: str
    verified: bool
    explanation: str
    source_url: str | None
    reason: str  # why it does not constrain


@dataclass(frozen=True)
class ExcludedMarket:
    market_id: str
    reason: str


@dataclass
class ConstraintSet:
    contracts: list[str]  # Yes/No market IDs: the requested ones, then event members added
    constraints: list[Constraint]
    context: list[ContextRelationship]
    excluded: list[ExcludedMarket]
    labels: dict[str, str]
    warnings: list[str] = field(default_factory=list)


def build_constraints(workspace: Workspace, market_ids: Iterable[str]) -> ConstraintSet:
    """Constraints and context relationships among ``market_ids``.

    Verified constraints are followed beyond the requested markets: a market linked to the
    set by a chain of them is added to ``contracts`` (at most ``MAX_LINKED``, with a warning
    past that), so A ⇒ B ⇒ C constrains A and C whether or not B was requested. Markets of a
    constraining neg-risk event that were not requested are added too, because "exactly one"
    is only true over the whole event. Callers project the scenarios back onto the contracts
    they leg. Context relationships are reported only between requested markets.
    """
    requested = list(dict.fromkeys(market_ids))
    contracts: list[str] = []
    excluded: list[ExcludedMarket] = []
    for market_id in requested:
        workspace.require(market_id)
        if workspace.yes_no(market_id) is None:
            excluded.append(ExcludedMarket(market_id, NOT_YES_NO))
        else:
            contracts.append(market_id)
    result = ConstraintSet(contracts, [], [], excluded, {}, [])
    asked = set(requested)
    reachable = set(requested)
    linked: list[str] = []
    frontier = list(contracts)
    while frontier:
        for detail in workspace.relationship_details(frontier.pop(0)):
            if detail.role != "constraint":
                continue
            for other in (detail.from_market, detail.to_market):
                if other in reachable:
                    continue
                if len(linked) >= MAX_LINKED:
                    warning = (
                        f"More than {MAX_LINKED} markets are linked by verified constraints; "
                        "constraints through further markets are not applied"
                    )
                    if warning not in result.warnings:
                        result.warnings.append(warning)
                    continue
                reachable.add(other)
                linked.append(other)
                frontier.append(other)
    contracts.extend(linked)

    seen: set[int] = set()
    for market_id in [*requested, *linked]:
        for detail in workspace.relationship_details(market_id):
            rid = detail.relationship_id
            ends = {detail.from_market, detail.to_market}
            if rid in seen or not ends <= reachable:
                continue
            if detail.role != "constraint" and not ends <= asked:
                continue
            seen.add(rid)
            if detail.role == "constraint":
                result.constraints.append(
                    Constraint(
                        _KINDS[detail.kind],
                        (detail.from_market, detail.to_market),
                        f"relationship {rid} ({detail.kind}, verified {detail.verified_at})",
                    )
                )
                continue
            if detail.relationship_class != "deterministic":
                reason = f"{detail.relationship_class} relationships never constrain"
            elif detail.verified_at is None:
                reason = "unverified"
            else:
                reason = f"involves a market that is {NOT_YES_NO}"
            result.context.append(
                ContextRelationship(
                    relationship_id=rid,
                    from_market=detail.from_market,
                    to_market=detail.to_market,
                    kind=detail.kind,
                    relationship_class=RELATIONSHIP_CLASSES[detail.kind],
                    verified=detail.verified_at is not None,
                    explanation=detail.explanation,
                    source_url=detail.source_url,
                    reason=reason,
                )
            )

    for event_id in dict.fromkeys(_event_of(workspace, m) for m in list(result.contracts)):
        if event_id is not None:
            _event_constraint(workspace, event_id, result)

    for market_id in result.contracts:
        row = workspace.require(market_id)
        identity = Identification.model_validate_json(row["identification"])
        result.labels[market_id] = identity.question
    return result


def _event_of(workspace: Workspace, market_id: str) -> str | None:
    return workspace.require(market_id)["event_id"]


def _event_constraint(workspace: Workspace, event_id: str, result: ConstraintSet) -> None:
    flags = workspace.event_flags(event_id)
    if flags is None or not flags.neg_risk:
        if flags is not None and flags.neg_risk is None:
            members = [m for m in result.contracts if _event_of(workspace, m) == event_id]
            if len(members) > 1:
                result.warnings.append(
                    f"Event {event_id} does not report neg-risk status; its markets are not "
                    "treated as exclusive"
                )
        return
    row = workspace.store.one("SELECT data FROM events WHERE event_id=?", (event_id,))
    event = Event.model_validate_json(row["data"])
    expected = list(event.expected_market_ids)
    known = [
        m
        for m in expected
        if workspace.store.one("SELECT 1 FROM markets WHERE market_id=?", (m,))
        and workspace.yes_no(m) is not None
    ]
    # Children the public response carried without an ID are recorded only as warnings; they
    # are outcomes too, so they count as missing.
    unidentified = sum(1 for w in event.warnings if w.startswith(UNIDENTIFIED))
    missing = len(expected) - len(known) + unidentified
    total = len(expected) + unidentified
    kind = "exactly_one"
    if flags.neg_risk_augmented:
        kind = "at_most_one"
        result.warnings.append(
            f"Event {event_id} is augmented neg-risk: outcomes can still be added, so its "
            "markets are treated as at most one YES"
        )
    if missing:
        kind = "at_most_one"
        detail = (
            f" ({unidentified} could not be identified in the public event response)"
            if unidentified
            else ""
        )
        result.warnings.append(
            f"Event {event_id} is neg-risk but {missing} of its {total} markets are not known "
            f"Yes/No markets in the workspace{detail}; treated as at most one YES"
        )
    if len(known) < 2:
        if known:
            result.warnings.append(
                f"Event {event_id} has one known market; no event constraint applied"
            )
        return
    for market_id in known:
        if market_id not in result.contracts:
            result.contracts.append(market_id)
    result.constraints.append(Constraint(kind, tuple(known), f"event {event_id} (neg-risk)"))


@dataclass(frozen=True)
class ScenarioSpace:
    scenarios: list[Scenario]
    constraints: list[Constraint]  # the constraints that shaped this space
    warnings: list[str]


def scenario_key(scenario: Scenario, order: Sequence[str]) -> str:
    """A stable name for a scenario: its YES contracts in ``order``, or "none"."""
    names = [c for c in order if c in scenario.yes]
    return "+".join(names) if names else "none"


def scenario_space(
    constraint_set: ConstraintSet, keep: Sequence[str], *, cap: int = DEFAULT_CAP
) -> ScenarioSpace:
    """Feasible scenarios over the contracts in ``keep``.

    Enumerates the connected component of ``keep`` in the constraint graph (so a chain of
    constraints through markets that are not legged still applies), then projects onto
    ``keep``. Labels are rebuilt from ``keep``'s market labels.
    """
    keep = [c for c in dict.fromkeys(keep)]
    unknown = [c for c in keep if c not in constraint_set.contracts]
    if unknown:
        raise ScenarioError(f"{unknown[0]} is not a Yes/No contract in this constraint set")
    component = set(keep)
    used: list[Constraint] = []
    changed = True
    while changed:
        changed = False
        for constraint in constraint_set.constraints:
            if constraint in used or not component & set(constraint.members):
                continue
            used.append(constraint)
            component |= set(constraint.members)
            changed = True
    order = keep + [c for c in constraint_set.contracts if c in component and c not in keep]
    full = enumerate_scenarios(order, used, cap=cap)
    labels = constraint_set.labels
    seen: dict[frozenset[str], Scenario] = {}
    for scenario in full:
        yes = scenario.yes & frozenset(keep)
        if yes not in seen:
            names = [labels.get(c, c) for c in keep if c in yes]
            seen[yes] = Scenario(yes, " + ".join(names) if names else NONE_LABEL)
    # Order like the engine orders free contracts, following ``keep``: YES before NO for the
    # first contract, then the next. So the primary's YES scenarios come first.
    ordered = sorted(seen.values(), key=lambda s: tuple(c not in s.yes for c in keep))
    warnings = []
    free = 2 ** len(keep)
    if len(seen) == free and len(keep) > 1:
        warnings.append(
            f"No verified constraint links these contracts; all {free} combinations are "
            "treated as possible"
        )
    return ScenarioSpace(ordered, used, warnings)
