"""Verified relationships and neg-risk events as scenario constraints (M03).

Only logic removes scenarios. A relationship becomes a constraint only when it is of a
deterministic kind, the user has verified it, and both of its markets are plain Yes/No markets.
A neg-risk event the workspace knows completely becomes ``exactly_one`` over its markets; an
incomplete or augmented one becomes ``at_most_one`` with a warning. Everything else is returned
as context and never constrains.
"""

from __future__ import annotations

from collections import Counter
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
    # Markets with a verified link the MAX_LINKED limit left unfollowed. A scenario space that
    # reaches one of them may list scenarios that link rules out.
    cut: set[str] = field(default_factory=set)


def build_constraints(workspace: Workspace, market_ids: Iterable[str]) -> ConstraintSet:
    """Constraints and context relationships among ``market_ids``.

    Constraints are followed beyond the requested markets, breadth first, to a fixed point:
    - a market linked by a verified constraint is added (at most ``MAX_LINKED`` such markets,
      with a warning past that), so A ⇒ B ⇒ C constrains A and C whether or not B was
      requested;
    - the markets of a constraining neg-risk event are added, because "exactly one" is only
      true over the whole event, and links from them are followed too (exactly-one A/B and
      C/D with B ⇒ D make C ⇒ A).
    Callers project the scenarios back onto the contracts they leg (``scenario_space``
    collapses event members nothing else refers to). Context relationships are reported only
    between requested markets.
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
    events: list[Constraint] = []
    seen_events: set[str] = set()
    frontier = list(contracts)
    while frontier:
        market_id = frontier.pop(0)
        event_id = _event_of(workspace, market_id)
        if event_id is not None and event_id not in seen_events:
            seen_events.add(event_id)
            before = set(contracts)
            constraint = _event_constraint(workspace, event_id, result)
            if constraint is not None:
                events.append(constraint)
                for member in contracts:
                    if member not in before:
                        reachable.add(member)
                        frontier.append(member)
        for detail in workspace.relationship_details(market_id):
            if detail.role != "constraint":
                continue
            for other in (detail.from_market, detail.to_market):
                if other in reachable:
                    continue
                if len(linked) >= MAX_LINKED:
                    continue  # an event may still add it; the cut is decided below
                reachable.add(other)
                linked.append(other)
                contracts.append(other)
                frontier.append(other)

    seen: set[int] = set()
    for market_id in dict.fromkeys([*requested, *contracts]):
        for detail in workspace.relationship_details(market_id):
            rid = detail.relationship_id
            ends = {detail.from_market, detail.to_market}
            if detail.role == "constraint" and not ends <= reachable:
                # A verified link whose other end is still unreached after traversal: the
                # MAX_LINKED limit left it unfollowed.
                result.cut.add(market_id)
                continue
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
                        f"relationship {rid} (implication derived by {detail.derived_rule} "
                        f"from specs {', '.join(map(str, detail.derived_specs))})"
                        if detail.derived_rule
                        else f"relationship {rid} ({detail.kind}, verified {detail.verified_at})",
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

    result.constraints.extend(events)
    if result.cut:
        result.warnings.append(
            f"More than {MAX_LINKED} markets are linked by verified constraints; constraints "
            "through further markets are not applied"
        )
    for event_id in sorted(seen_events):
        flags = workspace.event_flags(event_id)
        members = [m for m in result.contracts if _event_of(workspace, m) == event_id]
        if flags is not None and flags.neg_risk is None and len(members) > 1:
            result.warnings.append(
                f"Event {event_id} does not report neg-risk status; its markets are not "
                "treated as exclusive"
            )

    for market_id in result.contracts:
        row = workspace.require(market_id)
        identity = Identification.model_validate_json(row["identification"])
        result.labels[market_id] = identity.question
    return result


def _event_of(workspace: Workspace, market_id: str) -> str | None:
    return workspace.require(market_id)["event_id"]


def _event_constraint(
    workspace: Workspace, event_id: str, result: ConstraintSet
) -> Constraint | None:
    """The event's exclusivity constraint, adding its known markets to ``result.contracts``."""
    flags = workspace.event_flags(event_id)
    if flags is None or not flags.neg_risk:
        return None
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
        return None
    for market_id in known:
        if market_id not in result.contracts:
            result.contracts.append(market_id)
    return Constraint(kind, tuple(known), f"event {event_id} (neg-risk)")


def _collapse(
    order: list[str], constraints: list[Constraint], keep: Sequence[str]
) -> tuple[list[str], list[Constraint]]:
    """Merge, within each exclusivity group, the members nothing else refers to.

    A market that is not kept and appears in only one ``exactly_one`` / ``at_most_one``
    constraint is interchangeable with every other such member of it: the projection onto
    the remaining contracts is the same whichever of them is YES. In an ``exactly_one`` they
    become one stand-in ("one of the others"), so a 17-market event costs two options, not
    17. In an ``at_most_one`` they are dropped: they can always be NO, and any of them being
    YES projects like all of them being NO. A constraint left with one member is dropped.
    """
    counts = Counter(m for c in constraints for m in c.members)
    kept = set(keep)
    removed: set[str] = set()
    stand_ins: list[str] = []
    collapsed: list[Constraint] = []
    for i, constraint in enumerate(constraints):
        loose = [m for m in constraint.members if m not in kept and counts[m] == 1]
        if constraint.kind == "at_most_one" and loose:
            members = tuple(m for m in constraint.members if m not in loose)
            removed.update(loose)
            if len(members) > 1:
                collapsed.append(Constraint(constraint.kind, members, constraint.provenance))
        elif constraint.kind == "exactly_one" and len(loose) > 1:
            stand_in = f"~others-of-constraint-{i}"
            members = (*[m for m in constraint.members if m not in loose], stand_in)
            collapsed.append(Constraint(constraint.kind, members, constraint.provenance))
            removed.update(loose)
            stand_ins.append(stand_in)
        else:
            collapsed.append(constraint)
    return [m for m in order if m not in removed] + stand_ins, collapsed


@dataclass(frozen=True)
class ScenarioSpace:
    scenarios: list[Scenario]
    constraints: list[Constraint]  # the constraints that shaped this space
    warnings: list[str]
    # False when the cap forced a fallback: the list may then include impossible scenarios,
    # so nothing that weighs scenarios (probabilities) may be computed over it.
    complete: bool = True
    incomplete_reason: str | None = None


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
    warnings: list[str] = []
    complete, reason = True, None
    if component & constraint_set.cut:
        complete = False
        reason = (
            f"the linked-market limit ({MAX_LINKED}) left verified links unfollowed, so "
            "feasibility is unresolved"
        )
        warnings.append(
            f"The linked-market limit ({MAX_LINKED}) left verified links of "
            f"{len(component & constraint_set.cut)} of these markets unfollowed; some listed "
            "scenarios may be impossible"
        )
    try:
        full = enumerate_scenarios(*_collapse(order, used, keep), cap=cap)
    except ScenarioError:
        # Last resort: the linked markets make too many combinations even after collapsing.
        local = [c for c in used if set(c.members) <= set(keep)]
        full = enumerate_scenarios(keep, local, cap=cap)
        warnings.append(
            f"Constraints through {len(order) - len(keep)} linked markets exceed the "
            f"enumeration cap of {cap}; only constraints among these contracts are applied, "
            "so some listed scenarios may be impossible"
        )
        used = local
        complete = False
        reason = reason or ("the enumeration cap forced a fallback, so feasibility is unresolved")
    if not full:
        # Verified constraints (user-entered or derived from measurement specs) that no
        # assignment satisfies: report them instead of computing over an empty set.
        named = sorted({c.provenance for c in used if c.provenance}) or ["(unnamed)"]
        raise ScenarioError(
            "The verified constraints among these markets contradict each other: no scenario "
            f"satisfies all of them ({'; '.join(named)}). Unverify a relationship or reject a "
            "measurement spec to resolve it"
        )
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
    free = 2 ** len(keep)
    if len(seen) == free and len(keep) > 1:
        warnings.append(
            f"No verified constraint links these contracts; all {free} combinations are "
            "treated as possible"
        )
    return ScenarioSpace(ordered, used, warnings, complete, reason)
