"""Bounded refresh collection, immutable intent and atomic evidence publication."""

from __future__ import annotations

import json
import time
from collections import Counter
from copy import copy
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from polyberg.http import HttpReadError, HttpStatusError
from polyberg.research import rewards
from polyberg.research.models import (
    CollectedMarket,
    Discovery,
    Event,
    Identification,
    Quote,
    _instant,
    canonical,
    digest,
    utcnow,
)
from polyberg.research.public import PublicClient
from polyberg.research.storage import Store

if TYPE_CHECKING:
    from polyberg.research.workspace import Workspace

MAX_REQUESTS = 512
MAX_SECONDS = 180
MAX_RETRIES = 8


@dataclass
class Budget:
    deadline: float = field(default_factory=lambda: time.monotonic() + MAX_SECONDS)
    attempts: int = 0
    retries: int = 0
    exhausted: bool = False

    def reserve(self):
        if self.attempts >= MAX_REQUESTS or time.monotonic() >= self.deadline:
            self.exhausted = True
            raise HttpReadError("Refresh request budget exhausted")
        self.attempts += 1


class BoundedReads:
    """One retry for selected transient statuses. No replay of broken bodies."""

    def __init__(self, client, budget: Budget):
        self.client = client
        self.budget = budget
        self.parents = {}

    def get_json(self, path, params=None):
        parent = path.startswith("/events/") and not params
        if parent and path in self.parents:
            return self.parents[path]
        budget = self.budget
        budget.reserve()
        try:
            result = self.client.get_json(path, params=params)
        except HttpStatusError as exc:
            delay = exc.retry_after
            if (
                exc.status not in (429, 502, 503, 504)
                or budget.retries >= MAX_RETRIES
                or (exc.status == 429 and delay is None)
                or (delay is not None and not 0 <= delay <= 1)
            ):
                raise
            delay = delay if delay is not None else 0.25
            if time.monotonic() + delay >= budget.deadline:
                raise
            time.sleep(delay)
            budget.reserve()
            budget.retries += 1
            result = self.client.get_json(path, params=params)
        if parent:
            self.parents[path] = result
        return result


def older(at: str | None, other: str | None) -> bool:
    left, right = _instant(at), _instant(other)
    return right is not None and (left is None or left < right)


def _order(row):
    at = _instant(row["retrieved_at"])
    return at is not None, at, row["snapshot_id"]


def latest(store: Store, mid: str) -> dict | None:
    """Same parsed retrieval time and snapshot-ID tie break as the rate board."""
    rows = store.all(
        "SELECT snapshot_id,retrieved_at FROM market_snapshots WHERE market_id=?", (mid,)
    )
    if not rows:
        return None
    winner = max(rows, key=_order)
    return store.one("SELECT * FROM market_snapshots WHERE snapshot_id=?", (winner["snapshot_id"],))


def _identity(identity: Identification) -> dict:
    return {
        "event_id": identity.event_id,
        "condition_id": identity.condition_id,
        "protocol": identity.protocol,
        "assets": {o.outcome_id: o.asset_id for o in identity.outcomes},
        "labels": {o.outcome_id: o.label for o in identity.outcomes},
    }


def read(store: Store, refresh_id: int | None = None) -> dict:
    row = store.one(
        "SELECT refresh_id,request,result FROM refresh_runs LEFT JOIN refresh_manifests "
        "USING(refresh_id) WHERE (? IS NULL OR refresh_id=?) ORDER BY refresh_id DESC LIMIT 1",
        (refresh_id, refresh_id),
    )
    if row is None:
        raise ValueError("Unknown research refresh")
    result = json.loads(row["result"]) if row["result"] else {"status": "unfinished"}
    return {"refresh_id": row["refresh_id"], **json.loads(row["request"]), **result}


def _event_hash(store: Store, eid: str) -> str:
    row = store.one("SELECT data,neg_risk,neg_risk_augmented FROM events WHERE event_id=?", (eid,))
    return digest(canonical(row or {}))


def require_current(store: Store, refresh_id: int, ids: list[str]) -> None:
    """Called within the reader's transaction. Never substitute a later snapshot."""
    run = read(store, refresh_id)
    if (
        not run.get("refreshed")
        or run["failed"]
        or set(ids) != set(run["refreshed"])
        or any(
            (eid := store.one("SELECT event_id FROM markets WHERE market_id=?", (mid,))["event_id"])
            and eid not in run["events"]
            for mid in ids
        )
        or any(
            event["status"] != "observed" or _event_hash(store, eid) != event["stored_sha256"]
            for eid, event in run["events"].items()
        )
        or any(
            latest(store, mid)["snapshot_id"] != run["markets"][mid]["snapshot_id"] for mid in ids
        )
    ):
        raise ValueError("Refresh does not cover the current selection and snapshots")


@dataclass
class Batch:
    refresh_id: int
    budget: Budget = field(default_factory=Budget)
    discovery: Discovery = field(default_factory=Discovery)
    observations: dict[str, rewards.RewardObservation] = field(default_factory=dict)
    failures: dict[str, str] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


def _start(
    w: Workspace, ids: list[str], event: str | None, project: str | None, include_rewards: bool
) -> Batch:
    with w.store.transaction():
        expected = {}
        for mid in ids:
            row = w.require(mid)
            identity = Identification.model_validate_json(row["identification"])
            identity.event_id = row["event_id"]
            expected[mid] = _identity(identity)
        if event:
            row = w.store.one("SELECT data FROM events WHERE event_id=?", (event,))
            if row:
                previous = Event.model_validate_json(row["data"])
                for child in previous.contracts:
                    expected.setdefault(child.market_id, _identity(child))
                for mid in previous.expected_market_ids:
                    expected.setdefault(mid, None)
        request = {
            "started_at": utcnow(),
            "event_id": event,
            "project": project,
            "include_rewards": include_rewards,
            "expected": expected,
        }
        rid = w.db.execute(
            "INSERT INTO refresh_runs(request) VALUES (?)", (canonical(request),)
        ).lastrowid
    return Batch(rid)


def _collect(client: PublicClient, batch: Batch, request: dict):
    api = copy(client)
    api.gamma = BoundedReads(client.gamma, batch.budget)
    api.clob = BoundedReads(client.clob, batch.budget)
    api.data = BoundedReads(client.data, batch.budget)
    event = request["event_id"]
    expected = request["expected"]
    targets = [event] if event else expected
    events, flags, found = {}, {}, {}
    unavailable = set()

    def confirm_parent(eid: str, market: CollectedMarket) -> None:
        # Individual Gamma markets can omit events. Stored membership is
        # only a lookup hint. Confirm it against this run's parent response.
        if eid not in events and eid not in unavailable:
            try:
                response = api.resolve(f"event:{eid}")
                if len(response.events) != 1 or response.events[0].event_id != eid:
                    raise ValueError
            except (ValueError, RuntimeError, OSError, OverflowError, RecursionError):
                unavailable.add(eid)
                batch.problems.append("Known parent event lookup failed")
                return
            events[eid] = response.events[0]
            for item in response.event_flags:
                flags[item.event_id] = item
        parent = events.get(eid)
        if parent and parent.retrieved_at:
            child = market.identification
            matches = [c for c in parent.contracts if c.market_id == child.market_id]
            if len(matches) == 1:
                if {**_identity(child), "event_id": eid} == _identity(matches[0]):
                    child.event_id = eid
                else:
                    parent.warnings.append(
                        "A child contract could not be identified during refresh"
                    )

    for key in targets:
        try:
            result = api.resolve(f"event:{key}" if event else f"market:{key}")
            if event:
                if len(result.events) != 1 or result.events[0].event_id != event:
                    raise ValueError
            elif len(result.markets) != 1 or result.markets[0].identification.market_id != key:
                raise ValueError
        except (ValueError, RuntimeError, OSError, OverflowError, RecursionError):
            if event:
                batch.problems.append("Event lookup failed")
            else:
                batch.failures[key] = "metadata_failed"
            continue
        for parent in result.events:
            # Cached full parent reads keep the first acquisition time.
            if parent.event_id not in events or not events[parent.event_id].retrieved_at:
                events[parent.event_id] = parent
        for item in result.event_flags:
            flags[item.event_id] = item
        counts = Counter(m.identification.market_id for m in result.markets)
        for market in result.markets:
            mid = market.identification.market_id
            if counts[mid] != 1 or (event and market.identification.event_id != event):
                batch.failures[mid] = "ambiguous_child"
                continue
            if not market.identification.outcomes:
                batch.failures[mid] = "invalid_market"
                continue
            eid = expected.get(mid) and expected[mid]["event_id"]
            if not event and eid and not market.identification.event_id:
                confirm_parent(eid, market)
            if expected.get(mid) and _identity(market.identification) != expected[mid]:
                market.warnings.append("Market identity or outcome mapping changed during refresh")
            found[mid] = market

    if event:
        for mid in expected:
            if mid not in found:
                batch.failures.setdefault(mid, "missing_child" if events else "metadata_failed")
    for mid, market in found.items():
        try:
            api.collect_quotes(market)
            checked = CollectedMarket.model_validate(market.model_dump())
        except (ValueError, RuntimeError, OSError, OverflowError, RecursionError):
            batch.failures[mid] = "invalid_market"
            continue
        batch.discovery.markets.append(checked)
    for parent in events.values():
        prior = {mid for mid, old in expected.items() if old and old["event_id"] == parent.event_id}
        contracts = {c.market_id: _identity(c) for c in parent.contracts}
        selected = {
            mid: _identity(m.identification)
            for mid, m in found.items()
            if m.identification.event_id == parent.event_id
        }
        if (
            any(contracts.get(mid) != identity for mid, identity in selected.items())
            or prior.difference(parent.expected_market_ids)
            or len(parent.contracts) != len(parent.expected_market_ids)
            or any(mid in batch.failures for mid in parent.expected_market_ids)
        ):
            parent.warnings.append("A child contract could not be identified during refresh")
        batch.problems.extend(parent.warnings)
    batch.discovery.events = list(events.values())
    batch.discovery.event_flags = list(flags.values())
    api.collect_open_interest(batch.discovery.markets)
    if request["include_rewards"]:
        for market in batch.discovery.markets:
            identity = market.identification
            batch.observations[identity.market_id] = rewards.collect(api.clob, identity)


def _origin(
    store: Store, identity: Identification, quote: Quote, timestamp: str, warning: str
) -> int | None:
    # Works for legacy snapshots too. The immediately preceding quote can itself
    # be retained, so follow the original observation rather than the latest copy.
    rows = store.db.execute(
        "SELECT q.snapshot_id,s.retrieved_at,s.identification,q.data FROM outcome_quotes q "
        "JOIN market_snapshots s USING(snapshot_id) WHERE s.market_id=? AND q.outcome_id=?",
        (identity.market_id, quote.outcome_id),
    )
    outcome = next(o for o in identity.outcomes if o.outcome_id == quote.outcome_id)
    for row in sorted(rows, key=_order, reverse=True):
        old = Quote.model_validate_json(row["data"])
        if warning in old.warnings or getattr(old, timestamp) != getattr(quote, timestamp):
            continue
        source = Identification.model_validate_json(row["identification"])
        if (
            source.condition_id == identity.condition_id
            and source.protocol == identity.protocol
            and any(
                (o.outcome_id, o.asset_id, o.label)
                == (outcome.outcome_id, outcome.asset_id, outcome.label)
                for o in source.outcomes
            )
        ):
            return row["snapshot_id"]
    return None


def _evidence(
    store: Store,
    market: CollectedMarket,
    sid: int,
    reward: rewards.RewardObservation | None,
    finished: str,
) -> dict:
    identity = market.identification
    snapshot = store.one(
        "SELECT attempt_id,rules_version_id FROM market_snapshots WHERE snapshot_id=?", (sid,)
    )
    outcomes = {}
    partial = bool(market.warnings or not market.quotes or not identity.condition_id)
    for q in market.quotes:
        components = {}
        for name, attr, timestamp in [
            ("displayed", "displayed_price", "displayed_at"),
            ("book", "best_bid", "book_retrieved_at"),
            ("midpoint", "midpoint", "midpoint_retrieved_at"),
            ("last_trade", "last_trade", "last_trade_retrieved_at"),
        ]:
            at = getattr(q, timestamp)
            warning = f"Historical {attr} retained after failed public read"
            status = "observed" if at else "unavailable"
            origin = sid if at else None
            if warning in q.warnings:
                status = "retained"
                origin = _origin(store, identity, q, timestamp, warning)
            components[name] = {"status": status, "retrieved_at": at, "snapshot_id": origin}
        book = market.books.get(q.outcome_id)
        components["book"]["provider_timestamp"] = q.book_timestamp
        components["depth"] = {
            "status": ("partial" if book.warnings else "observed") if book else "unavailable",
            "snapshot_id": sid if book else None,
            "retrieved_at": book.retrieved_at if book else None,
        }
        partial |= bool(q.warnings or any(c["status"] != "observed" for c in components.values()))
        components["warnings"] = q.warnings
        outcomes[q.outcome_id] = components
    oi = market.activity.open_interest_retrieved_at if market.activity else None
    reward_status = reward.status(_instant(finished)) if reward else "unrequested"
    partial |= not oi or reward_status not in {"active", "inactive", "unrequested"}
    return {
        **_identity(identity),
        "attempt_id": snapshot["attempt_id"],
        "warnings": market.warnings,
        "snapshot_id": sid,
        "retrieved_at": market.retrieved_at,
        "status": "partial" if partial else "complete",
        "outcomes": outcomes,
        "rules": {
            "status": "observed" if market.rules else "unavailable",
            "rules_version_id": snapshot["rules_version_id"],
            "retrieved_at": market.retrieved_at if market.rules else None,
        },
        "open_interest": {"status": "observed" if oi else "unavailable", "retrieved_at": oi},
        "rewards": {
            "status": reward_status,
            "result": reward.result if reward else "unrequested",
            "retrieved_at": reward.retrieved_at if reward else None,
        },
    }


def commit(w: Workspace, batch: Batch) -> dict:
    """Serialize publishers. An already published ID wins before any repeated writes."""
    from polyberg.research.derive import apply

    with w.store.transaction():
        run = read(w.store, batch.refresh_id)
        if run["status"] != "unfinished":
            return run
        data = batch.discovery.model_copy(deep=True)
        markets = {}
        refreshed = []
        failed = dict(batch.failures)
        written = w._save_events(data)
        events = {}
        for e in data.events:
            status = "observed"
            if not e.retrieved_at:
                status = "unavailable"
            elif e.warnings or e.event_id not in written:
                status = "partial"
            events[e.event_id] = {
                "status": status,
                "retrieved_at": e.retrieved_at,
                "stored_sha256": _event_hash(w.store, e.event_id),
                "market_ids": e.expected_market_ids,
                "warnings": e.warnings,
            }
        pid = w.project("default")
        for market in data.markets:
            mid = market.identification.market_id
            previous = latest(w.store, mid)
            if previous and older(market.retrieved_at, previous["retrieved_at"]):
                failed[mid] = "superseded"
                continue
            reward = batch.observations.get(mid)
            sid = w._save_market(market, False, pid, run["started_at"], reward)
            refreshed.append(mid)
            markets[mid] = _evidence(w.store, market, sid, reward, utcnow())
        for mid, reason in failed.items():
            previous = latest(w.store, mid)
            if previous and reason != "superseded":
                w._failure(f"market:{mid}", run["started_at"], mid)
            markets[mid] = {
                "status": reason,
                "snapshot_id": None,
                "previous_snapshot_id": previous["snapshot_id"] if previous else None,
                "previous_retrieved_at": previous["retrieved_at"] if previous else None,
            }
        if refreshed:
            apply(w)
        partial = bool(
            failed
            or batch.problems
            or any(e["status"] != "observed" for e in events.values())
            or batch.budget.exhausted
            or any(m["status"] != "complete" for m in markets.values())
        )
        result = {
            "finished_at": utcnow(),
            "refreshed": refreshed,
            "failed": list(failed),
            "status": ("partial" if partial else "complete") if refreshed else "failed",
            "problems": batch.problems,
            "markets": markets,
            "events": events,
            "attempts": batch.budget.attempts,
            "retries": batch.budget.retries,
            "budget_exhausted": batch.budget.exhausted,
        }
        w.db.execute(
            "INSERT INTO refresh_manifests VALUES (?,?)", (batch.refresh_id, canonical(result))
        )
    return {**run, **result}


def execute(
    w: Workspace,
    ids: list[str],
    *,
    include_rewards: bool,
    manifest: bool,
    event: str | None = None,
    project: str | None = None,
) -> dict:
    batch = _start(w, list(dict.fromkeys(ids)), event, project, include_rewards)
    _collect(w.public, batch, read(w.store, batch.refresh_id))
    result = commit(w, batch)
    summary = {"refreshed": result["refreshed"], "failed": result["failed"]}
    if manifest:
        summary["manifest"] = result
    return summary
