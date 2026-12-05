"""Measurement specs: machine-readable readings of a market's resolution rule (M04).

A spec says what the market measures: an observable series (``observable_key``), how the rule
aggregates it over which window, and the condition that makes the market resolve YES. It quotes
the exact span of rule text it reads and is bound to that rules version. Specs are append-only:
every proposal, edit, verification or rejection is a new row, and the latest row per market is
current. A spec whose rules text hash no longer matches the market's latest rules is *stale* and
never counts as verified, whatever its status says.

Only verified, non-stale specs feed derivations (``research/derive.py``). Nothing here reads an
account, and no spec is part of research packet v1.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from typing import Literal

from pydantic import Field, model_validator

from polyberg.research.models import Identification, RulesInput, StrictModel, utcnow
from polyberg.research.workspace import Workspace

Aggregation = Literal[
    "SUM", "MAX", "MIN", "MEAN", "ROLLING_MEAN_ON", "MAX_ROLLING_MEAN", "FIRST_PASSAGE_BY"
]
Operator = Literal[">=", ">", "<=", "<", "between"]
RevisionPolicy = Literal["final_published", "sticky_first_qualifying", "unknown"]
SpecStatus = Literal["proposed", "verified", "rejected"]
ROLLING = ("ROLLING_MEAN_ON", "MAX_ROLLING_MEAN")
MEAN_TYPES = ("MEAN", "ROLLING_MEAN_ON", "MAX_ROLLING_MEAN")
_DATE = r"^\d{4}-\d{2}-\d{2}$"
_COLUMNS = (
    "observable_key,aggregation,window_start,window_end,rolling_days,operator,threshold,"
    "band_low,band_high,rounding,revision_policy,vessel_scope,rule_quote,note"
)


class SpecFields(StrictModel):
    """What a spec says. ``spec-set`` takes exactly these; everything else is recorded."""

    observable_key: str = Field(min_length=3, max_length=200, pattern=r"^[a-z0-9_]+(:[a-z0-9_]+)+$")
    aggregation: Aggregation
    window_start: str | None = Field(default=None, pattern=_DATE)  # None: unknown
    window_end: str = Field(pattern=_DATE)
    rolling_days: int | None = Field(default=None, ge=1, le=366)
    operator: Operator
    threshold: float | None = Field(default=None, ge=0, le=1e12)
    band_low: float | None = Field(default=None, ge=0, le=1e12)
    band_high: float | None = Field(default=None, ge=0, le=1e12)
    rounding: str | None = Field(default=None, min_length=1, max_length=100)
    revision_policy: RevisionPolicy
    vessel_scope: str = Field(min_length=1, max_length=500)
    rule_quote: str = Field(min_length=1, max_length=5000)
    note: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def consistent(self):
        if self.operator == "between":
            if self.band_low is None or self.band_high is None or self.threshold is not None:
                raise ValueError("A band needs band_low and band_high and no threshold")
            if self.band_low > self.band_high:
                raise ValueError("band_low must not exceed band_high")
        elif self.threshold is None or self.band_low is not None or self.band_high is not None:
            raise ValueError("A threshold operator needs a threshold and no band")
        for value in (self.window_start, self.window_end):
            if value is not None:
                date.fromisoformat(value)
        if self.window_start is not None and self.window_start > self.window_end:
            raise ValueError("window_start must not be after window_end")
        if (self.aggregation in ROLLING) != (self.rolling_days is not None):
            raise ValueError("rolling_days is required for, and only for, rolling means")
        if self.aggregation == "ROLLING_MEAN_ON" and self.window_start != self.window_end:
            raise ValueError("ROLLING_MEAN_ON reads one date: window_start equals window_end")
        return self


class Spec(SpecFields):
    spec_id: int
    market_id: str
    rules_version_id: int
    rules_sha256: str
    identity_sha256: str  # the market question and trading start the spec was written against
    status: SpecStatus
    source: str
    created_at: str


class SpecView(Spec):
    stale: bool  # the rules text, question or trading start changed since this spec was written
    stale_reason: str | None
    identity_stale: bool  # the question or trading start changed: re-verifying cannot rebind it
    effective: Literal["proposed", "verified", "rejected", "stale"]


def identity_hash(workspace: Workspace, market_id: str) -> str:
    """Hash of the market metadata a spec is read from besides its rules text: the question
    (thresholds, dates and subject come from the title) and the trading start (windows that
    run from market creation start there)."""
    identity = Identification.model_validate_json(workspace.require(market_id)["identification"])
    # The parser reads only the date of the trading start (its first ten characters).
    start = identity.trading_start[:10] if identity.trading_start else None
    key = json.dumps([identity.question, start])
    return hashlib.sha256(key.encode()).hexdigest()


def current_rules(workspace: Workspace, market_id: str) -> tuple[int, RulesInput] | None:
    """The market's latest observed rules version, or None when the latest refresh had none."""
    row = workspace.store.one(
        "SELECT rules_version_id FROM rules_observations WHERE market_id=? "
        "ORDER BY observation_id DESC LIMIT 1",
        (market_id,),
    )
    if row is None or row["rules_version_id"] is None:
        return None
    data = workspace.store.one(
        "SELECT data FROM rules_versions WHERE rules_version_id=?", (row["rules_version_id"],)
    )
    return row["rules_version_id"], RulesInput.model_validate_json(data["data"])


def _spec(row: dict) -> Spec:
    return Spec.model_validate(dict(row))


def view(workspace: Workspace, spec: Spec) -> SpecView:
    rules = current_rules(workspace, spec.market_id)
    reasons = []
    if rules is None or rules[1].text_sha256 != spec.rules_sha256:
        reasons.append("the rules text changed")
    identity_stale = identity_hash(workspace, spec.market_id) != spec.identity_sha256
    if identity_stale:
        reasons.append("the market's title or trading start changed")
    stale = bool(reasons)
    effective = "stale" if stale and spec.status != "rejected" else spec.status
    return SpecView(**spec.model_dump(), stale=stale, effective=effective,
                    stale_reason=" and ".join(reasons) or None,
                    identity_stale=identity_stale)  # fmt: skip


def history(workspace: Workspace, market_id: str) -> list[Spec]:
    rows = workspace.store.all(
        "SELECT * FROM measurement_specs WHERE market_id=? ORDER BY spec_id", (market_id,)
    )
    return [_spec(r) for r in rows]


def current(workspace: Workspace, market_id: str) -> Spec | None:
    row = workspace.store.one(
        "SELECT * FROM measurement_specs WHERE market_id=? ORDER BY spec_id DESC LIMIT 1",
        (market_id,),
    )
    return _spec(row) if row else None


def verified_specs(workspace: Workspace) -> list[Spec]:
    """Every market's current spec when it is verified and not stale: what derivations read."""
    rows = workspace.store.all(
        "SELECT s.* FROM measurement_specs s JOIN (SELECT market_id, MAX(spec_id) AS spec_id "
        "FROM measurement_specs GROUP BY market_id) latest USING (market_id, spec_id) "
        "WHERE s.status='verified' ORDER BY s.spec_id"
    )
    return [s for s in map(_spec, rows) if not view(workspace, s).stale]


def _insert(
    workspace: Workspace,
    market_id: str,
    fields: SpecFields,
    *,
    status: SpecStatus,
    source: str,
    rules: tuple[int, RulesInput],
    action: str,
    identity: str | None = None,
) -> int:
    """Write one spec row and its history. Runs inside the caller's transaction."""
    assert workspace.db.in_transaction, "spec writes commit with their derivations"
    version_id, text = rules
    if fields.rule_quote not in text.text:
        raise ValueError("rule_quote must be an exact span of the market's current rules text")
    values = fields.model_dump()
    spec_id = workspace.db.execute(
        f"INSERT INTO measurement_specs({_COLUMNS},market_id,rules_version_id,rules_sha256,"
        "identity_sha256,status,source,created_at) VALUES (" + ",".join("?" * 21) + ")",
        (
            *(values[c] for c in _COLUMNS.split(",")),
            market_id,
            version_id,
            text.text_sha256,
            identity or identity_hash(workspace, market_id),
            status,
            source,
            utcnow(),
        ),
    ).lastrowid
    workspace.store.history(market_id, action, f"spec {spec_id} {status} ({source})")
    return spec_id


def _derive(workspace: Workspace) -> dict:
    from polyberg.research.derive import apply  # derive imports this module

    return apply(workspace)


def _require_rules(workspace: Workspace, market_id: str) -> tuple[int, RulesInput]:
    workspace.require(market_id)
    rules = current_rules(workspace, market_id)
    if rules is None:
        raise ValueError("The market has no current rules text; refresh it first")
    return rules


def set_spec(workspace: Workspace, market_id: str, fields: SpecFields) -> tuple[int, dict]:
    """A manual spec (or an edit): a new proposed row against the current rules.

    Returns the spec ID and the derivation report; the row and the derivation updates commit
    in one transaction.
    """
    with workspace.store.transaction():
        rules = _require_rules(workspace, market_id)
        spec_id = _insert(workspace, market_id, fields, status="proposed", source="manual",
                          rules=rules, action="spec_set")  # fmt: skip
        return spec_id, _derive(workspace)


def _fields(spec: Spec) -> SpecFields:
    return SpecFields.model_validate(spec.model_dump(include=set(SpecFields.model_fields)))


def _propose_one(workspace: Workspace, market_id: str) -> dict:
    from polyberg.research.specs.portwatch import parse

    result = {"market_id": market_id, "spec_id": None, "reason": None, "warnings": []}
    rules = current_rules(workspace, market_id)
    if rules is None:
        return {**result, "reason": "the market has no current rules text; refresh it first"}
    identity = Identification.model_validate_json(workspace.require(market_id)["identification"])
    proposal = parse(identity.question, rules[1].text, identity.trading_start)
    result["warnings"] = proposal.warnings
    if proposal.fields is None:
        return {**result, "reason": proposal.reason}
    existing = current(workspace, market_id)
    if (
        existing is not None
        and existing.status in ("proposed", "verified")
        and existing.source == proposal.source
        and existing.rules_version_id == rules[0]
        and _fields(existing) == proposal.fields
        and existing.identity_sha256 == identity_hash(workspace, market_id)
    ):
        return {**result, "spec_id": existing.spec_id}  # the same reading again: keep it
    kept = existing is not None and existing.status == "verified"
    if kept and not view(workspace, existing).stale:
        # A verified, current spec is the user's decision; a proposal never replaces it.
        return {**result, "reason": f"kept the verified spec {existing.spec_id}; edit or reject "
                                    "it to replace it"}  # fmt: skip
    spec_id = _insert(workspace, market_id, proposal.fields, status="proposed",
                      source=proposal.source, rules=rules, action="spec_proposed")  # fmt: skip
    return {**result, "spec_id": spec_id}


def propose(workspace: Workspace, market_ids: list[str]) -> tuple[list[dict], dict]:
    """Run the PortWatch parser on each market's current rules, all in one transaction.

    A market the parser declines, or one without rules, gets a reason and stores nothing; it
    never stops the others. Returns the proposals and the derivation report.
    """
    for market_id in market_ids:
        workspace.require(market_id)
    with workspace.store.transaction():
        proposals = [_propose_one(workspace, m) for m in market_ids]
        return proposals, _derive(workspace)


def review(workspace: Workspace, spec_id: int, verified: bool) -> tuple[int, dict]:
    """Verify or reject the market's current spec, as a new row, with its derivations.

    Verifying a stale spec re-binds it to the current rules, but only when its quote is still an
    exact span of the new text; otherwise it must be proposed or set again.
    """
    with workspace.store.transaction():
        row = workspace.store.one("SELECT * FROM measurement_specs WHERE spec_id=?", (spec_id,))
        if row is None:
            raise ValueError("Unknown spec")
        spec = _spec(row)
        latest = current(workspace, spec.market_id)
        if latest is None or latest.spec_id != spec_id:
            raise ValueError(f"Spec {spec_id} is not the market's current spec")
        if verified and identity_hash(workspace, spec.market_id) != spec.identity_sha256:
            raise ValueError(
                "The market's title or trading start changed since this spec was written, and "
                "its threshold or window may come from them; propose or set the spec again"
            )
        rules = current_rules(workspace, spec.market_id)
        if rules is None or spec.rule_quote not in rules[1].text:
            if verified:
                raise ValueError(
                    "The rules changed (or are unavailable) and the spec's quote is not in the "
                    "current text; propose or set the spec again"
                )
            # A rejection stays bound to the rules version it quoted.
            own = workspace.store.one(
                "SELECT data FROM rules_versions WHERE rules_version_id=?",
                (spec.rules_version_id,),
            )
            rules = (spec.rules_version_id, RulesInput.model_validate_json(own["data"]))
        new_id = _insert(
            workspace,
            spec.market_id,
            _fields(spec),
            status="verified" if verified else "rejected",
            source=spec.source,
            rules=rules,
            action="spec_verified" if verified else "spec_rejected",
            # A review row keeps the identity it reviewed: rejecting a spec whose title or start
            # moved must not make its old reading verifiable against the new metadata.
            identity=spec.identity_sha256,
        )
        return new_id, _derive(workspace)


def _question(workspace: Workspace, market_id: str) -> str:
    return Identification.model_validate_json(
        workspace.require(market_id)["identification"]
    ).question


def siblings(workspace: Workspace, market_id: str, key: str) -> list[dict]:
    """Other markets whose current spec reads the same observable."""
    out = []
    for row in workspace.store.all(
        "SELECT s.* FROM measurement_specs s JOIN (SELECT market_id, MAX(spec_id) AS spec_id "
        "FROM measurement_specs GROUP BY market_id) latest USING (market_id, spec_id) "
        "WHERE s.observable_key=? AND s.market_id<>? ORDER BY s.market_id",
        (key, market_id),
    ):
        v = view(workspace, _spec(row))
        out.append({"market_id": v.market_id, "question": _question(workspace, v.market_id),
                    "spec_id": v.spec_id, "effective": v.effective})  # fmt: skip
    return out


def specs(workspace: Workspace, market_ids: list[str]) -> list[dict]:
    result = []
    for market_id in dict.fromkeys(market_ids):
        workspace.require(market_id)
        spec = current(workspace, market_id)
        result.append(
            {
                "market_id": market_id,
                "current": view(workspace, spec).model_dump() if spec else None,
                "history": [view(workspace, s).model_dump() for s in history(workspace, market_id)],
                "siblings": siblings(workspace, market_id, spec.observable_key) if spec else [],
            }
        )
    return result


def observables(workspace: Workspace) -> list[dict]:
    """Markets grouped by the observable their current (not rejected) spec reads."""
    groups: dict[str, list[dict]] = {}
    for row in workspace.store.all(
        "SELECT s.* FROM measurement_specs s JOIN (SELECT market_id, MAX(spec_id) AS spec_id "
        "FROM measurement_specs GROUP BY market_id) latest USING (market_id, spec_id) "
        "WHERE s.status<>'rejected' ORDER BY s.observable_key, s.market_id"
    ):
        v = view(workspace, _spec(row))
        groups.setdefault(v.observable_key, []).append(
            {"market_id": v.market_id, "question": _question(workspace, v.market_id),
             "spec_id": v.spec_id, "aggregation": v.aggregation, "effective": v.effective}
        )  # fmt: skip
    return [{"observable_key": k, "markets": m} for k, m in groups.items()]


def event_markets(workspace: Workspace, event_id: str) -> list[str]:
    return [
        r["market_id"]
        for r in workspace.store.all(
            "SELECT market_id FROM markets WHERE event_id=? ORDER BY market_id", (event_id,)
        )
    ]


_WS = re.compile(r"\s+")


def normal_scope(text: str) -> str:
    """Vessel scopes compare after collapsing whitespace and case."""
    return _WS.sub(" ", text).strip().lower()
