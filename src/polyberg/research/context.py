"""The ``context`` of research packet v2 (M05), built from stored records only.

Nothing here fetches: freeze calls it inside its read transaction. Constraints come from
``build_constraints`` over the selected Yes/No markets. Every other relationship touching a
selected market is context, grouped by class, and never becomes a number.
"""

from __future__ import annotations

from collections.abc import Sequence

from polyberg.research import measurement, studies
from polyberg.research.constraints import build_constraints
from polyberg.research.models import (
    Catalyst,
    ContextConstraint,
    ContextObservable,
    ContextRelationshipItem,
    ContextRelationships,
    ContextSpec,
    ContextVenue,
    ObservableMember,
    PacketContext,
    RelatedLink,
    RelatedMarket,
)
from polyberg.research.venues import links as venue_links
from polyberg.research.workspace import Workspace

_SPEC_FIELDS = set(ContextSpec.model_fields) - {"market_id"}


def _withdrawn(detail) -> bool:
    """A derived implication whose specs no longer hold: kept for history, not context."""
    return detail.derived_rule is not None and detail.verified_at is None


def _reason(detail) -> str:
    if detail.relationship_class != "deterministic":
        return f"{detail.relationship_class} relationships never constrain"
    if detail.verified_at is None:
        return "unverified"
    return "involves a market that is not a Yes/No market"


def build_context(workspace: Workspace, market_ids: Sequence[str]) -> PacketContext:
    selected = list(dict.fromkeys(market_ids))
    chosen = set(selected)
    warnings: list[str] = []

    yes_no = [m for m in selected if workspace.yes_no(m) is not None]
    constraint_set = build_constraints(workspace, yes_no) if yes_no else None
    constraints = [
        ContextConstraint(kind=c.kind, members=list(c.members), provenance=c.provenance)
        for c in (constraint_set.constraints if constraint_set else [])
    ]
    if constraint_set:
        warnings.extend(constraint_set.warnings)

    groups: dict[str, list[ContextRelationshipItem]] = {
        name: [] for name in ("deterministic", "probabilistic", "hypothesis", "context")
    }
    related: dict[str, list[RelatedLink]] = {}
    seen: set[int] = set()
    for market_id in selected:
        for detail in workspace.relationship_details(market_id):
            if _withdrawn(detail):
                continue
            other = detail.to_market if detail.from_market == market_id else detail.from_market
            if other not in chosen:
                related.setdefault(other, []).append(
                    RelatedLink(
                        selected_market=market_id,
                        kind=detail.kind,
                        relationship_class=detail.relationship_class,
                        relationship_id=detail.relationship_id,
                        verified=detail.verified_at is not None,
                    )
                )
            if detail.relationship_id in seen or detail.role == "constraint":
                continue
            seen.add(detail.relationship_id)
            groups[detail.relationship_class].append(
                ContextRelationshipItem(
                    relationship_id=detail.relationship_id,
                    from_market=detail.from_market,
                    to_market=detail.to_market,
                    kind=detail.kind,
                    relationship_class=detail.relationship_class,
                    verified=detail.verified_at is not None,
                    explanation=detail.explanation,
                    source_url=detail.source_url,
                    reason=_reason(detail),
                )
            )

    specs: list[ContextSpec] = []
    observables: dict[str, list[ObservableMember]] = {}
    for market_id in selected:
        spec = measurement.current(workspace, market_id)
        if spec is None:
            continue
        view = measurement.view(workspace, spec)
        specs.append(ContextSpec(market_id=market_id, **view.model_dump(include=_SPEC_FIELDS)))
        if view.status == "rejected":
            continue
        members = observables.setdefault(view.observable_key, [])
        if all(m.market_id != market_id for m in members):
            members.append(
                ObservableMember(market_id=market_id,
                                 question=measurement._question(workspace, market_id),
                                 spec_id=view.spec_id, effective=view.effective, selected=True)
            )  # fmt: skip
        for sibling in measurement.siblings(workspace, market_id, view.observable_key):
            if sibling["effective"] == "rejected":
                continue
            if all(m.market_id != sibling["market_id"] for m in members):
                members.append(ObservableMember(**sibling, selected=sibling["market_id"] in chosen))
            if sibling["market_id"] not in chosen:
                links = related.setdefault(sibling["market_id"], [])
                if not any(
                    lk.kind == "shared_observable" and lk.selected_market == market_id
                    for lk in links
                ):
                    links.append(
                        RelatedLink(selected_market=market_id, kind="shared_observable",
                                    relationship_class="observable", verified=False)
                    )  # fmt: skip

    related_markets = []
    for market_id in sorted(related):
        market = workspace.show(market_id)
        related_markets.append(
            RelatedMarket(
                market_id=market_id,
                question=market.identification.question,
                links=sorted(
                    related[market_id],
                    key=lambda lk: (lk.selected_market, lk.kind, lk.relationship_id or 0),
                ),
                retrieved_at=market.snapshot.retrieved_at if market.snapshot else None,
                quotes=list(market.snapshot.quotes) if market.snapshot else [],
            )
        )

    catalysts = []
    for market_id in sorted(chosen | set(related)):
        for entry in workspace.show(market_id).entries:
            if entry.category == "catalyst":
                catalysts.append(
                    Catalyst(
                        market_id=market_id,
                        entry_id=entry.entry_id,
                        text=entry.text,
                        created_at=entry.created_at,
                        verified_at=entry.verified_at,
                        sources=list(entry.sources),
                    )
                )

    venues = []
    for market_id in sorted(chosen):
        confirmed = {lk.link_id: lk for lk in venue_links.links(workspace, market_id)}
        for summary in venue_links.summary(workspace, market_id):
            link = confirmed[summary.link_id]
            venues.append(
                ContextVenue(
                    market_id=market_id,
                    link_id=summary.link_id,
                    outcome_id=link.outcome_id,
                    venue=summary.venue,
                    relation=summary.relation,
                    orientation=link.orientation,
                    title=summary.title,
                    money_kind=summary.money_kind,
                    price_kind=summary.price_kind,
                    effective_probability=summary.effective_probability,
                    gap_pp=summary.gap_pp,
                    retrieved_at=summary.retrieved_at,
                )
            )

    return PacketContext(
        constraints=constraints,
        relationships=ContextRelationships(**groups),
        specs=specs,
        observables=[
            ContextObservable(
                observable_key=key, markets=sorted(members, key=lambda m: m.market_id)
            )
            for key, members in sorted(observables.items())
        ],
        related_markets=related_markets,
        catalysts=catalysts,
        hedge_studies=studies.summaries(workspace, sorted(chosen)),
        venues=venues,
        warnings=sorted(set(warnings)),
    )
