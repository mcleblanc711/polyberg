"""Typed operation boundary shared by CLI and Electron's structured stdin protocol."""

from __future__ import annotations

import difflib
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import Field, model_validator

from polyberg.config import get_max_context_age_hours
from polyberg.research import derive, measurement, studies
from polyberg.research.affected import MAX_DEPTH, affected
from polyberg.research.constraints import build_constraints, scenario_key, scenario_space
from polyberg.research.entry import EntryInputs, entry_study
from polyberg.research.hedging import PrimaryInput, SizingInput, analyze_hedge
from polyberg.research.measurement import SpecFields
from polyberg.research.models import (
    SHARE_PATTERN,
    HistorySpan,
    Orientation,
    RulesVersion,
    Source,
    StrictModel,
    VenueName,
    VenueRelation,
    is_ended,
)
from polyberg.research.observations import portwatch, readout
from polyberg.research.observations import store as observation_store
from polyberg.research.packets import export_packet, freeze, load_frozen, market_warnings, render
from polyberg.research.rates import rate_board
from polyberg.research.venues import links as venue_links
from polyberg.research.workspace import Workspace
from polyberg.scenarios import Leg, ScenarioError, payoff_matrix, summarize

# The same limits as validateResearchRequest in gui/src/shared/research.ts.
MarketId = Annotated[str, Field(min_length=1, max_length=200)]


class LegInput(StrictModel):
    market: str = Field(min_length=1, max_length=200)
    side: Literal["YES", "NO"]
    shares: float = Field(ge=0, le=1e9)
    price: float = Field(ge=0, le=1)


class Request(StrictModel):
    operation: Literal[
        "init",
        "search",
        "inspect",
        "follow",
        "list",
        "show",
        "refresh",
        "refresh_manifest",
        "rewards",
        "unfollow",
        "refollow",
        "status",
        "tags",
        "archive",
        "unarchive",
        "projects",
        "project_create",
        "project_add",
        "project_remove",
        "note",
        "verify",
        "rules",
        "annotate",
        "relate",
        "compare",
        "history",
        "price_history",
        "book",
        "entry_study",
        "packet",
        "render",
        "venue_search",
        "venue_preview",
        "venue_link",
        "venue_unlink",
        "venues",
        "relationship_verify",
        "relationship_unverify",
        "scenarios",
        "hedge",
        "spec_propose",
        "spec_set",
        "spec_verify",
        "spec_reject",
        "specs",
        "observables",
        "hedge_save",
        "hedge_studies",
        "affected",
        "observations_import",
        "observations",
        "rate_board",
    ]
    reference: str | None = Field(default=None, max_length=2000)
    market: str | None = None
    event: str | None = None
    project: str | None = None
    all_markets: bool = False
    include_closed: bool = False
    include_rewards: bool = False
    status: str | None = None
    tags: list[str] = Field(default_factory=list)
    category: str | None = None
    text: str | None = Field(default=None, max_length=200000)
    sources: list[Source] = Field(default_factory=list)
    entry_id: int | None = None
    version_id: int | None = None
    kind: str | None = None
    source_url: str | None = None
    other_market: str | None = None
    packet_id: str | None = None
    depth_shares: str | None = Field(default=None, pattern=SHARE_PATTERN)
    manifest: bool = False
    refresh_id: int | None = Field(default=None, ge=1, le=9223372036854775807)
    span: HistorySpan | None = None
    refetch: bool = False
    venue: VenueName | None = None
    external_id: str | None = Field(default=None, max_length=200, pattern=r"^[A-Za-z0-9._:-]+$")
    external_outcome: str | None = Field(default=None, max_length=200)
    outcome_id: str | None = Field(default=None, max_length=200)
    entry: EntryInputs | None = None
    relation: VenueRelation | None = None
    orientation: Orientation | None = None
    link_id: int | None = Field(default=None, ge=1)
    # Relationships, scenarios and the hedge explorer. Positions here are hypothetical legs the
    # user types in; the names avoid every account-shaped key the isolation tests reject.
    relationship_id: int | None = Field(default=None, ge=1)
    market_ids: list[MarketId] = Field(default_factory=list, max_length=50)
    legs: list[LegInput] = Field(default_factory=list, max_length=50)
    primary: PrimaryInput | None = None
    candidates: list[MarketId] | None = Field(default=None, max_length=100)
    sizing: SizingInput | None = None
    fee_rate: float | None = Field(default=None, ge=0, le=1)
    scenario_probabilities: dict[str, float] | None = Field(default=None, max_length=64)
    reduce_fraction: float = Field(default=0.5, ge=0, le=1)
    # Measurement specs (M04).
    spec_id: int | None = Field(default=None, ge=1)
    spec: SpecFields | None = None
    # Packet v2 and affected contracts (M05).
    context: bool = False
    depth: int | None = Field(default=None, ge=1, le=MAX_DEPTH)
    # Rate-meetings board (RATES-01): compare prices with the latest snapshot at or before this.
    since: str | None = Field(default=None, max_length=40)
    # Observations (M06): a PortWatch file the user downloaded, read as text.
    content: str | None = Field(default=None, max_length=portwatch.MAX_BYTES)
    file_name: str | None = Field(default=None, min_length=1, max_length=200)
    observable_key: str | None = Field(
        default=None, max_length=200, pattern=r"^[a-z0-9_]+(:[a-z0-9_]+)+$"
    )
    date_from: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    date_to: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")

    @model_validator(mode="after")
    def selection(self):
        if (self.entry is not None) != (self.operation == "entry_study"):
            raise ValueError("Entry inputs belong only to an entry study")
        if self.depth_shares is not None and self.operation != "packet":
            raise ValueError("Depth requires a packet build")
        if self.manifest and self.operation != "refresh":
            raise ValueError("Inline manifest requires refresh")
        if self.refresh_id is not None and self.operation not in {
            "refresh_manifest",
            "packet",
            "rate_board",
        }:
            raise ValueError("Refresh ID requires a manifest, packet or rate board")
        if self.include_rewards and self.operation != "refresh":
            raise ValueError("Reward collection requires refresh")
        if (
            self.operation in {"list", "packet", "refresh"}
            and sum(bool(value) for value in [self.market, self.event, self.project]) > 1
        ):
            raise ValueError("Select one market, event, or project")
        # A file travels only with an import, as the desktop validator also requires.
        if self.operation != "observations_import" and (
            self.content is not None or self.file_name is not None
        ):
            raise ValueError("A file is accepted only by observations_import")
        return self


def required(value):
    if value is None or value == "":
        raise ValueError("Required research parameter missing")
    return value


_RULES_FIELDS = ("api_url", "page_url", "resolution_source", "resolution_status")


def rules_changes(versions: list[RulesVersion]) -> dict[str, dict]:
    """Per version: verbatim text diff and changed public fields against its predecessor."""
    changes = {}
    for before, after in zip(versions, versions[1:], strict=False):
        changes[str(after.rules_version_id)] = {
            "previous_version_id": before.rules_version_id,
            "text_diff": list(
                difflib.unified_diff(
                    before.text.splitlines(),
                    after.text.splitlines(),
                    f"v{before.rules_version_id}",
                    f"v{after.rules_version_id}",
                    lineterm="",
                )
            ),
            "fields": {
                field: [getattr(before, field), getattr(after, field)]
                for field in _RULES_FIELDS
                if getattr(before, field) != getattr(after, field)
            },
        }
    return changes


def dispatch(workspace: Workspace, request: Request, *, output_dir=None) -> dict:
    r = Request.model_validate(request.model_dump())
    op = r.operation
    mid = r.market
    if op == "init":
        return {"schema_version": 1, "projects": workspace.projects()}
    if op == "search":
        return _search(workspace, required(r.reference), r.include_closed)
    if op == "inspect":
        return workspace.public.resolve(required(r.reference)).model_dump()
    if op == "follow":
        return {"market_ids": workspace.follow(required(r.reference), r.project or "default")}
    if op == "list":
        now, threshold = datetime.now(UTC), get_max_context_age_hours()
        ids = workspace.select(
            market=mid, event=r.event, project=r.project, all_markets=r.all_markets
        )
        markets = [workspace.show(m) for m in ids]
        # Ended markets are hidden unless asked for, or unless one market was named. Only the
        # listing changes: project membership, refresh and packets still see every market.
        hidden_closed = 0
        if not r.include_closed and not mid:
            shown = [m for m in markets if not is_ended(m.identification, now)]
            hidden_closed = len(markets) - len(shown)
            markets = shown
            ids = [m.identification.market_id for m in markets]
        for market in markets:
            market.warnings = market_warnings(market, now, threshold)
        event_ids = {m.identification.event_id for m in markets}
        # Viewer context travels beside the packet-shaped markets, never inside them.
        activity = {m: workspace.activity(m) for m in ids}
        venues = {m: venue_links.summary(workspace, m) for m in ids}
        return {
            "markets": [_with_details(workspace, m) for m in markets],
            "hidden_closed": hidden_closed,
            "projects": workspace.projects(),
            "activity": {m: a.model_dump() for m, a in activity.items() if a},
            "venues": {m: [s.model_dump() for s in v] for m, v in venues.items() if v},
            "events": {
                e.event_id: {
                    "title": e.title,
                    "description": e.description,
                    "page_url": e.page_url,
                    "retrieved_at": e.retrieved_at,
                }
                for e in workspace.events()
                if e.event_id in event_ids
            },
        }
    if op == "show":
        market = workspace.show(required(mid))
        market.warnings = market_warnings(market, datetime.now(UTC), get_max_context_age_hours())
        return _with_details(workspace, market)
    if op == "entry_study":
        entry = required(r.entry)
        return entry_study(workspace.snapshot_depth(entry.snapshot_id), entry)
    if op == "scenarios":
        return scenarios(workspace, r.market_ids, r.legs)
    if op == "hedge":
        return analyze_hedge(
            workspace,
            required(r.primary),
            candidates=r.candidates,
            sizing=required(r.sizing),
            fee_rate=r.fee_rate,
            scenario_probabilities=r.scenario_probabilities,
            reduce_fraction=r.reduce_fraction,
        ).model_dump()
    if op in _SPEC_OPERATIONS:
        return spec_operation(workspace, r)
    if op == "hedge_save":
        return studies.save(
            workspace,
            required(r.primary),
            candidates=r.candidates,
            sizing=required(r.sizing),
            fee_rate=r.fee_rate,
            scenario_probabilities=r.scenario_probabilities,
            reduce_fraction=r.reduce_fraction,
            note=r.text,
        )
    if op == "hedge_studies":
        return {"studies": studies.studies(workspace, required(mid))}
    if op == "rate_board":
        return rate_board(workspace, r.project, r.since, refresh_id=r.refresh_id)
    if op == "affected":
        return affected(workspace, required(mid), r.depth)
    if op == "observations_import":
        return observation_store.import_file(
            workspace, required(r.content), required(r.file_name), start=r.date_from,
            end=r.date_to,
        )  # fmt: skip
    if op == "observations":
        if mid is not None:
            return {**readout.for_market(workspace, mid),
                    "imports": observation_store.imports(workspace)[:10]}  # fmt: skip
        return observation_store.observable(
            workspace, required(r.observable_key), r.date_from, r.date_to
        )
    if op == "price_history":
        return workspace.price_history(required(mid), r.span or "1w", r.refetch).model_dump()
    if op == "book":
        return workspace.book(required(mid)).model_dump()
    if op == "venue_search":
        return venue_links.search(
            workspace, required(mid), required(r.venue), r.reference, r.include_closed
        )
    if op == "venue_preview":
        return venue_links.preview(workspace, required(r.venue), required(r.external_id))
    if op == "venues":
        return venue_links.compare(workspace, required(mid), r.refetch)
    if op == "rewards":
        snapshot = workspace.show(required(mid)).snapshot
        if snapshot is None:
            raise ValueError("No market snapshot")
        return workspace.snapshot_rewards(snapshot.snapshot_id)
    if op == "refresh_manifest":
        return workspace.refresh_manifest(r.refresh_id)
    if op == "refresh":
        if r.event:
            return workspace.refresh_event(
                r.event, include_rewards=r.include_rewards, manifest=r.manifest
            )
        return workspace.refresh(
            workspace.select(market=mid, project=r.project),
            include_rewards=r.include_rewards,
            manifest=r.manifest,
            project=r.project,
        )
    if op in {"unfollow", "refollow"}:
        workspace.set_followed(required(mid), op == "refollow")
    elif op == "status":
        workspace.set_status(required(mid), required(r.status))
    elif op == "archive":
        workspace.set_status(required(mid), "archived")
    elif op == "unarchive":
        workspace.unarchive(required(mid))
    elif op == "tags":
        workspace.tags(required(mid), r.tags)
    elif op == "projects":
        return {"projects": workspace.projects()}
    elif op == "project_create":
        workspace.create_project(required(r.project))
    elif op in {"project_add", "project_remove"}:
        workspace.membership(required(mid), required(r.project), op == "project_add")
    elif op == "note":
        return {
            "entry_id": workspace.add_entry(
                required(mid), required(r.category), required(r.text), r.sources
            )
        }
    elif op == "verify":
        workspace.verify_entry(required(r.entry_id))
    elif op == "rules":
        versions = workspace.rules_history(required(mid))
        return {
            "versions": [v.model_dump() for v in versions],
            "changes": rules_changes(versions),
            "observations": workspace.store.all(
                "SELECT rules_version_id,retrieved_at FROM rules_observations WHERE market_id=? "
                "ORDER BY observation_id",
                (required(mid),),
            ),
        }
    elif op == "annotate":
        workspace.annotate(
            required(mid),
            required(r.version_id),
            required(r.kind),
            required(r.text),
            required(r.source_url),
        )
    elif op == "relate":
        workspace.relate(
            required(mid),
            required(r.other_market),
            required(r.kind),
            required(r.text),
            r.source_url,
        )
    elif op == "venue_link":
        return {
            "link_id": venue_links.link(
                workspace,
                required(mid),
                required(r.venue),
                required(r.external_id),
                relation=required(r.relation),
                orientation=required(r.orientation),
                outcome_id=r.outcome_id,
                external_outcome=r.external_outcome,
                note=r.text or "",
            )
        }
    elif op in {"relationship_verify", "relationship_unverify"}:
        workspace.set_relationship_verified(
            required(r.relationship_id), op == "relationship_verify"
        )
    elif op == "venue_unlink":
        venue_links.unlink(workspace, required(mid), required(r.link_id))
    elif op == "history":
        workspace.require(required(mid))
        return {
            "history": workspace.store.all(
                "SELECT action,detail,created_at FROM workspace_history WHERE "
                "market_id=? ORDER BY history_id",
                (mid,),
            )
        }
    elif op in {"packet", "render", "compare"}:
        if op == "render":
            frozen = load_frozen(workspace, required(r.packet_id))
        else:
            ids = [required(mid), required(r.other_market)] if op == "compare" else None
            frozen = freeze(
                workspace,
                market=mid,
                event=r.event,
                project=r.project,
                market_ids=ids,
                refresh_id=r.refresh_id,
                context=r.context,
                depth_shares=r.depth_shares,
            )
        result = frozen.model_dump()
        result["contents"] = render(frozen)
        if op != "compare":
            result["export"] = export_packet(workspace, frozen, output_dir)
        return result
    else:
        raise ValueError("Unsupported research operation")
    return {"ok": True}


_SPEC_OPERATIONS = {"spec_propose", "spec_set", "spec_verify", "spec_reject", "specs",
                    "observables"}  # fmt: skip


def spec_operation(workspace: Workspace, r: Request) -> dict:
    """Measurement specs. Every change re-derives implications and reports what changed."""
    op = r.operation
    if op == "observables":
        return {"observables": measurement.observables(workspace)}
    if op == "specs":
        ids = list(r.market_ids) or [required(r.market)]
        pairs = [p.dump() for p in derive.analyse(measurement.verified_specs(workspace))]
        result = measurement.specs(workspace, ids)
        for entry in result:
            entry["derivations"] = [
                p for p in pairs if entry["market_id"] in (p["from_market"], p["to_market"])
            ]
        return {"specs": result}
    if op == "spec_propose":
        if bool(r.market) == bool(r.event):
            raise ValueError("Select one market or one event")
        ids = [r.market] if r.market else measurement.event_markets(workspace, r.event)
        if not ids:
            raise ValueError("No stored markets in that event")
        proposals, report = measurement.propose(workspace, ids)
        return {"proposals": proposals, "derivations": report}
    if op == "spec_set":
        spec_id, report = measurement.set_spec(workspace, required(r.market), required(r.spec))
    else:
        spec_id, report = measurement.review(workspace, required(r.spec_id), op == "spec_verify")
    return {"spec_id": spec_id, "derivations": report}


def _search(workspace: Workspace, reference: str, include_closed: bool) -> dict:
    """Public search. Gamma filters closed *events*; the ended child contracts of an open event
    are dropped here unless asked for. An event's ``expected_market_ids`` stays its full child
    set, since following an event follows every child (a neg-risk event needs all of them), and
    ``open_market_ids`` lists its children that have not ended, whatever ``include_closed``."""
    result = workspace.public.search(reference, include_closed)
    now = datetime.now(UTC)
    # Counted on the full event before filtering, so the open count is the same in both modes.
    open_ids = {
        e.event_id: sorted(c.market_id for c in e.contracts if not is_ended(c, now))
        for e in result.events
    }
    hidden = 0
    if not include_closed:
        shown = [m for m in result.markets if not is_ended(m.identification, now)]
        hidden = len(result.markets) - len(shown)
        result.markets = shown
        for event in result.events:
            event.contracts = [c for c in event.contracts if not is_ended(c, now)]
    out = result.model_dump()
    for event in out["events"]:
        event["open_market_ids"] = open_ids[event["event_id"]]
    return {**out, "hidden_closed": hidden}


def _with_details(workspace: Workspace, market) -> dict:
    """A market as research responses show it: relationships carry verification, class and
    constraint role. Packets render ``ResearchMarket`` itself, which has none of these."""
    data = market.model_dump()
    data["relationships"] = [
        d.model_dump() for d in workspace.relationship_details(market.identification.market_id)
    ]
    return data


def scenarios(workspace: Workspace, market_ids: list[str], legs: list[LegInput]) -> dict:
    """Constraints, feasible scenarios and, given legs, the payoff matrix. Writes nothing."""
    ids = list(dict.fromkeys(market_ids))
    if not ids:
        raise ValueError("Required research parameter missing")
    constraint_set = build_constraints(workspace, ids)
    keep = [m for m in ids if m in constraint_set.contracts]
    unknown = [leg.market for leg in legs if leg.market not in keep]
    if unknown:
        raise ValueError(f"Leg market {unknown[0]} is not one of the selected Yes/No markets")
    try:
        space = scenario_space(constraint_set, keep) if keep else None
        engine_legs = [Leg(leg.market, leg.side, leg.shares, leg.price) for leg in legs]
    except ScenarioError as exc:
        raise ValueError(str(exc)) from None
    rows = space.scenarios if space else []
    result: dict = {
        "contracts": keep,
        "labels": {m: constraint_set.labels[m] for m in keep},
        "constraints": [
            {"kind": c.kind, "members": list(c.members), "provenance": c.provenance}
            for c in (space.constraints if space else [])
        ],
        "context": [c.__dict__ for c in constraint_set.context],
        "excluded": [e.__dict__ for e in constraint_set.excluded],
        "warnings": [*constraint_set.warnings, *(space.warnings if space else [])],
        "scenarios": [{"key": scenario_key(s, keep), "label": s.label} for s in rows],
        "matrix": None,
    }
    if engine_legs and rows:
        matrix = payoff_matrix(engine_legs, rows)
        summary = summarize(matrix)
        result["matrix"] = {
            "legs": [leg.model_dump() for leg in legs],
            "rows": [
                {
                    "key": scenario_key(row.scenario, keep),
                    "leg_nets": list(row.leg_nets),
                    "net": row.net,
                }
                for row in matrix.rows
            ],
            "total_cost": matrix.total_cost,
            "guaranteed_min": summary.guaranteed_min,
            "locked_profit": summary.locked_profit,
            "locked_loss": summary.locked_loss,
        }
    return result
