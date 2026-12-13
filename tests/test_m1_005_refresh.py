"""Offline public refreshes with a controlled acquisition clock and disposable SQLite."""

import json
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import pytest
from test_m1_002_http import truncated
from test_m1_004_rewards import page
from test_research import AT, SENTINEL, raw_market
from test_research_rates import JULY, boc_event, put

from polyberg import cli
from polyberg.http import HttpReadError, HttpStatusError, ReadOnlyHttpClient
from polyberg.research import public, refresh, rewards, storage, workspace
from polyberg.research.constraints import build_constraints
from polyberg.research.models import Discovery, Event, canonical
from polyberg.research.packets import freeze, load_frozen
from polyberg.research.public import PublicClient, market_identity
from polyberg.research.rates import rate_board
from polyberg.research.service import Request, dispatch
from polyberg.research.storage import Store
from polyberg.research.workspace import Workspace

SEED = "2026-10-25T00:00:00Z"


class Feed:
    def __init__(self, store):
        self.store = store
        self.events = {}
        self.calls = []
        self.faults = {}
        self.now = datetime.fromisoformat(AT)
        self.prices = {}
        for n, month in ((1, "January"), (3, "March"), (4, "April")):
            eid = str(800 + n)
            event = boc_event(eid, month, JULY, f"2031-0{n}-15T00:00:00Z", base=100 * n)
            event.update(negRisk=True, negRiskAugmented=n == 4)
            for m in event["markets"]:
                if n == 4:
                    m.update(version="v2", positionIds=[m["id"] + "80", m["id"] + "81"])
                for o in market_identity(m).outcomes:
                    self.prices[o.asset_id] = round(0.1 + len(self.prices) * 0.01, 2)
            self.events[eid] = event

    def clock(self):
        return self.now.isoformat()

    def get_json(self, path, params=None):
        assert not self.store.db.in_transaction
        self.now += timedelta(seconds=1)
        asset = (params or {}).get("token_id")
        self.calls.append((path, asset, self.clock()))
        fault = self.faults.get((path, asset))
        if isinstance(fault, list):
            fault = fault.pop(0) if fault else None
        if isinstance(fault, Exception):
            raise fault
        if callable(fault):
            return fault(path, params)
        if fault is not None:
            return fault
        if path.startswith("/events/"):
            return self.events[path.split("/")[-1]]
        if path.startswith("/markets/"):
            for eid, e in self.events.items():
                for m in e["markets"]:
                    if path == "/markets/" + m["id"]:
                        return {**m, "events": [{"id": eid, "slug": e["slug"]}]}
            return []
        if path == "/v2/oi":
            return {
                "data": [
                    {"condition_id": c, "value": 10}
                    for c in reversed(params["condition"].split(","))
                ]
            }
        if path.startswith("/rewards/"):
            for e in self.events.values():
                for m in e["markets"]:
                    if path.endswith(m["conditionId"]):
                        return page(market_identity(m))
        if path == "/book":
            return {
                "asset_id": asset,
                "timestamp": "1793016000000",
                "bids": [{"price": "0.1", "size": "4"}],
                "asks": [{"price": "0.8", "size": "5"}],
                "ignored": SENTINEL,
            }
        if path == "/midpoint":
            return {"mid": self.prices.get(asset, 0.5)}
        if path == "/last-trade-price":
            return {"price": 0.32}
        raise AssertionError(path)


def seed(store, monkeypatch):
    feed = Feed(store)
    for module in (refresh, public, workspace, rewards):
        monkeypatch.setattr(module, "utcnow", feed.clock)
    monkeypatch.setenv("POLYBERG_MAX_CONTEXT_AGE_HOURS", "2")
    w = Workspace(store, PublicClient(feed, feed, feed))
    w.create_project("rates")
    for event in feed.events.values():
        put(w, event, SEED)
    return w, feed


@pytest.fixture
def setup(tmp_path, monkeypatch):
    with Store(tmp_path / "research.db") as store:
        yield seed(store, monkeypatch)


def run(w, **kwargs):
    result = dispatch(w, Request(operation="refresh", manifest=True, **kwargs))
    manifest = result["manifest"]
    assert result["refreshed"] == manifest["refreshed"]
    assert result["failed"] == manifest["failed"]
    assert SENTINEL not in canonical(result)
    assert (
        dispatch(w, Request(operation="refresh_manifest", refresh_id=manifest["refresh_id"]))
        == manifest
    )
    return manifest


def test_boc_project_and_event_selection(setup, tmp_path):
    w, feed = setup
    w.relate("100", "300", "implication", "Fixture link")
    assert not build_constraints(w, ["100", "300"]).constraints
    w.set_relationship_verified(1, True)
    r = run(w, project="rates", include_rewards=True)
    rid = r["refresh_id"]
    assert r["status"] == "complete"
    assert set(r["expected"]) == set(r["refreshed"]) == set(w.select(project="rates"))
    assert r["attempts"] == len(feed.calls) == 15 + 3 + 90 + 1 + 15
    times = {(path, token): at for path, token, at in feed.calls}
    assert r["events"]["804"]["retrieved_at"] == times["/events/804", None]
    for mid, m in r["markets"].items():
        sid = m["snapshot_id"]
        assert m["retrieved_at"] == times["/markets/" + mid, None]
        assert m["rewards"]["status"] == "active"
        assert m["rewards"]["retrieved_at"] == times["/rewards/markets/" + m["condition_id"], None]
        assert m["open_interest"]["retrieved_at"] == times["/v2/oi", None]
        assert m["assets"] == r["expected"][mid]["assets"]
        assert len(m["outcomes"]) == 2
        for oid, asset in m["assets"].items():
            assert asset == mid + ("8" if mid.startswith("4") else "1") + oid[-1]
            q = m["outcomes"][oid]
            assert q["displayed"]["retrieved_at"] == m["retrieved_at"]
            assert q["book"]["provider_timestamp"] == "1793016000000"
            for key, path in (
                ("depth", "/book"),
                ("book", "/book"),
                ("midpoint", "/midpoint"),
                ("last_trade", "/last-trade-price"),
            ):
                assert q[key]["snapshot_id"] == sid
                assert q[key]["retrieved_at"] == times[path, asset]
            assert w.snapshot_depth(sid).books[oid].asset_id == asset
    checks = build_constraints(w, r["refreshed"]).constraints
    assert [c.kind for c in checks if "event 804" in c.provenance] == ["at_most_one"]
    assert sum(c.kind == "exactly_one" for c in checks) == 2
    assert any("relationship 1" in c.provenance for c in checks)
    board = dispatch(w, Request(operation="rate_board", project="rates", refresh_id=rid))
    cells = [b for e in board["banks"][0]["meetings"] for b in e["buckets"]]
    assert len(cells) == 15
    packets = []
    for context in (False, True):
        result = dispatch(
            w,
            Request(operation="packet", project="rates", refresh_id=rid, context=context),
            output_dir=tmp_path / "out",
        )
        frozen = load_frozen(w, result["packet_id"])
        packets.append(frozen)
        for market, cell in zip(frozen.packet.markets, cells, strict=True):
            mid = market.identification.market_id
            assert mid == cell["market_id"]
            assert market.snapshot.snapshot_id == r["markets"][mid]["snapshot_id"]
            assert cell["retrieved_at"] == market.snapshot.retrieved_at
            assert cell["price"] == market.snapshot.quotes[0].midpoint
            assert [q.midpoint for q in market.snapshot.quotes] == [
                feed.prices[o.asset_id] for o in market.identification.outcomes
            ]
    assert len(feed.calls) == r["attempts"]
    feed.prices["40080"] = 0.99
    event = run(w, event="804")
    assert event["status"] == "complete" and event["refresh_id"] != rid
    assert event["markets"]["400"]["rewards"]["status"] == "unrequested"
    assert set(event["refreshed"]) == set(w.select(event="804"))
    assert (
        freeze(w, event="804", refresh_id=event["refresh_id"])
        .packet.markets[0]
        .snapshot.quotes[0]
        .midpoint
        == 0.99
    )
    with pytest.raises(ValueError, match="Refresh"):
        rate_board(w, "rates", refresh_id=rid)
    for f in packets:
        assert load_frozen(w, f.packet_id) == f
        with pytest.raises(ValueError, match="Refresh"):
            freeze(
                w, project="rates", refresh_id=rid, context=f.packet.schema_version.endswith("v2")
            )


def test_failure_components_retention_and_remapping(setup):
    w, f = setup
    original = run(w, event="804", include_rewards=True)["markets"]["400"]
    oid = "400:0"
    source = original["outcomes"][oid]
    reward = "/rewards/markets/" + original["condition_id"]
    f.faults = {
        ("/book", "40080"): {"asset_id": "40081", "bids": [], "asks": []},
        ("/midpoint", "40080"): TimeoutError(SENTINEL),
        ("/last-trade-price", "40080"): {"token_id": "40081", "price": 0.99},
        (reward, None): ReadOnlyHttpClient("https://example.invalid", opener=truncated).get_json,
    }
    for _ in range(2):
        r = run(w, event="804", include_rewards=True)
        assert r["status"] == "partial" and r["retries"] == 0
        assert r["markets"]["401"]["status"] == "complete"
        m = r["markets"]["400"]
        for key in ("book", "midpoint", "last_trade"):
            assert m["outcomes"][oid][key] == {**source[key], "status": "retained"}
        assert m["outcomes"][oid]["depth"]["status"] == "unavailable"
        assert w.snapshot_depth(m["snapshot_id"]).books[oid] is None
        assert m["rewards"]["status"] == "failed"
        assert m["rewards"]["retrieved_at"] > original["rewards"]["retrieved_at"]
    assert w.snapshot_rewards(original["snapshot_id"], now=f.now)["status"] == "active"
    f.events["804"]["markets"][0]["positionIds"] = ["789", "40081"]
    f.faults["/book", "789"] = HttpReadError(SENTINEL)
    m = run(w, event="804")["markets"]["400"]
    assert m["assets"][oid] == "789"
    assert m["outcomes"][oid]["book"]["status"] == "unavailable"
    assert w.show("400").snapshot.quotes[0].best_bid is None
    assert w.snapshot_depth(original["snapshot_id"]).books[oid].asset_id == "40080"


def test_event_membership_and_bad_child(setup):
    w, f = setup
    w.set_followed("101", False)
    children = f.events["801"]["markets"]
    children.pop()
    children.extend([{}, raw_market("105"), children[3], raw_market("106", outcomes=[])])
    r = run(w, event="801")
    assert r["status"] == "partial" and r["problems"]
    assert "105" not in r["expected"] and "105" in r["refreshed"]
    assert "101" in r["refreshed"] and "101" not in w.select()
    assert "104" in r["expected"] and r["markets"]["104"]["status"] == "missing_child"
    assert r["markets"]["103"]["status"] == "ambiguous_child"
    assert r["markets"]["106"]["status"] == "invalid_market"
    assert w.show("104").snapshot.snapshot_id == r["markets"]["104"]["previous_snapshot_id"]
    assert build_constraints(w, ["100"]).constraints[0].kind == "at_most_one"
    with pytest.raises(ValueError, match="Refresh"):
        freeze(w, event="801", refresh_id=r["refresh_id"])
    w.ingest(
        Discovery(events=[Event(event_id="999", title="Empty", api_url="https://example.invalid")])
    )
    f.faults["/events/999", None] = HttpReadError(SENTINEL)
    failed = run(w, event="999")
    assert failed["status"] == "failed" and failed["problems"] == ["Event lookup failed"]
    assert not failed["expected"]


def test_attempt_limits_and_retry_after(setup, monkeypatch):
    w, f = setup
    slept = []
    monkeypatch.setattr(refresh.time, "sleep", slept.append)

    def error(code, after=None):
        return HttpStatusError(SENTINEL, code, after)

    f.faults = {
        ("/markets/100", None): [error(429, 1)],
        ("/markets/101", None): error(429, 2),
        ("/markets/102", None): error(429),
        ("/markets/103", None): error(503),
        ("/markets/104", None): error(404),
        ("/book", "30010"): TimeoutError(SENTINEL),
        ("/book", "30011"): {"bids": {}},
    }
    for asset in list(f.prices)[12:]:
        f.faults["/midpoint", asset] = error(502)
    r = run(w, project="rates")
    assert r["status"] == "partial" and r["retries"] == refresh.MAX_RETRIES == 8
    assert slept == [1] + [0.25] * 7
    assert set(r["failed"]) == {"101", "102", "103", "104"}
    assert [sum(p == f"/markets/{mid}" for p, _, _ in f.calls) for mid in range(100, 105)] == [
        2,
        1,
        1,
        2,
        1,
    ]
    assert sum(a == "30010" and p == "/book" for p, a, _ in f.calls) == 1
    assert r["attempts"] == len(f.calls)
    f.calls.clear()
    monkeypatch.setattr(refresh, "MAX_REQUESTS", 4)
    short = run(w, event="801", include_rewards=True)
    assert len(f.calls) == short["attempts"] == 4 and short["budget_exhausted"]
    assert short["status"] == "partial"
    f.calls.clear()
    monkeypatch.setattr(refresh, "MAX_SECONDS", 0)
    expired = run(w, project="rates")
    assert not f.calls and expired["budget_exhausted"] and expired["status"] == "failed"


def test_incomplete_outcomes_and_bad_interest(setup):
    w, f = setup
    a, b, c, d, e = f.events["801"]["markets"]
    a["clobTokenIds"] = ["10010"]
    b["clobTokenIds"] = ["10110", "10110"]
    c.update(outcomes=["Yes"], outcomePrices=[".7"], clobTokenIds=["10210"])
    f.faults["/v2/oi", None] = {
        "data": [
            {"condition_id": m["conditionId"], "value": v}
            for m, v in [(d, 1), (d, 2), (e, 10**350)]
        ]
    }
    r = run(w, event="801")
    assert r["status"] == "partial"
    assert r["markets"]["100"]["outcomes"]["100:1"]["book"]["status"] == "unavailable"
    assert not any(asset == "10110" for _, asset, _ in f.calls)
    assert (
        "102:1" in r["expected"]["102"]["assets"] and "102:1" not in r["markets"]["102"]["outcomes"]
    )
    assert all(m["open_interest"]["status"] == "unavailable" for m in r["markets"].values())


def test_interrupted_reward_isolated_and_timed(setup):
    w, f = setup
    m = f.events["801"]["markets"][1]
    key = "/rewards/markets/" + m["conditionId"]
    f.faults[key, None] = ReadOnlyHttpClient("https://example.invalid", opener=truncated).get_json
    r = run(w, event="801", include_rewards=True)
    market = r["markets"]["101"]
    assert market["status"] == "partial" and market["rewards"]["status"] == "failed"
    assert market["rewards"]["retrieved_at"] == next(t for p, _, t in f.calls if p == key)
    for oid, book in w.snapshot_depth(market["snapshot_id"]).books.items():
        assert market["retrieved_at"] < book.retrieved_at < market["rewards"]["retrieved_at"]
        assert book.retrieved_at == market["outcomes"][oid]["depth"]["retrieved_at"]
    assert r["markets"]["102"]["rewards"]["status"] == "active"
    assert SENTINEL not in "\n".join(w.db.iterdump())


def collect(w):
    batch = refresh._start(w, w.select(event="801"), "801", None, True)
    refresh._collect(w.public, batch, w.refresh_manifest(batch.refresh_id))
    return batch


def test_replay_identical_and_late_delivery(setup):
    w, f = setup
    batch = collect(w)
    first = refresh.commit(w, batch)
    changes, calls = w.db.total_changes, len(f.calls)
    assert refresh.commit(w, batch) == first
    assert (w.db.total_changes, len(f.calls)) == (changes, calls)
    slow = collect(w)
    f.events["801"]["negRiskAugmented"] = True
    current = run(w, event="801", include_rewards=True)
    assert first["refresh_id"] != current["refresh_id"]
    assert first["markets"]["100"]["snapshot_id"] != current["markets"]["100"]["snapshot_id"]
    late = refresh.commit(w, slow)
    assert late["status"] == "failed" and {v["status"] for v in late["markets"].values()} == {
        "superseded"
    }
    assert w.refresh_manifest() == current and w.refresh_manifest(first["refresh_id"]) == first
    assert w.event_flags("801").neg_risk_augmented
    assert w.show("100").snapshot.snapshot_id == current["markets"]["100"]["snapshot_id"]
    for table in ("refresh_runs", "refresh_manifests"):
        for stmt in (f"DELETE FROM {table}", f"UPDATE {table} SET refresh_id=999"):
            with pytest.raises(sqlite3.IntegrityError, match="Immutable"):
                w.db.execute(stmt)


def test_atomic_publication_and_recovery(tmp_path, monkeypatch):
    path = tmp_path / "interrupt.db"
    with Store(path) as store:
        w, f = seed(store, monkeypatch)
        before = [w.show(mid) for mid in w.select()]
        store.db.execute(
            "CREATE TEMP TRIGGER stop BEFORE INSERT ON market_snapshots "
            "WHEN NEW.market_id='301' BEGIN SELECT RAISE(ABORT,'probe'); END"
        )
        with pytest.raises(sqlite3.IntegrityError, match="probe"):
            run(w, project="rates", include_rewards=True)
    with Store(path) as store:
        f.store = store
        w = Workspace(store, PublicClient(f, f, f))
        assert [w.show(mid) for mid in w.select()] == before
        assert not store.all("SELECT * FROM market_rewards")
        assert not store.all("SELECT * FROM outcome_depth")
        assert w.event_flags("801").neg_risk is None
        pending = w.refresh_manifest()
        assert pending["status"] == "unfinished" and len(pending["expected"]) == 15
        with pytest.raises(ValueError, match="Refresh"):
            freeze(w, project="rates", refresh_id=pending["refresh_id"])
        new = run(w, project="rates")
        assert new["status"] == "complete" and new["refresh_id"] > pending["refresh_id"]
        assert w.refresh_manifest(pending["refresh_id"]) == pending
        assert not store.all("PRAGMA foreign_key_check")


def test_populated_upgrade_rollback_restore_and_cli(tmp_path, monkeypatch, capsys):
    backup, path = tmp_path / "backup.db", tmp_path / "copy.db"
    old = storage.MIGRATIONS[:9]

    def verify(w):
        assert w.snapshot_depth(sid) == depth
        assert w.snapshot_rewards(sid, now=f.now) == saved
        assert [load_frozen(w, p.packet_id) for p in packets] == packets
        assert not w.store.all("PRAGMA foreign_key_check")

    with monkeypatch.context() as patch:
        patch.setattr(storage, "MIGRATIONS", old)
        with Store(backup) as store:
            w, f = seed(store, monkeypatch)
            discovery = w.public.resolve("event:801")
            for m in discovery.markets:
                w.public.collect_quotes(m)
            w.ingest(discovery, include_rewards=True)
            sid = w.show("100").snapshot.snapshot_id
            depth = w.snapshot_depth(sid)
            saved = w.snapshot_rewards(sid, now=f.now)
            assert saved["status"] == "active" and all(depth.books.values())
            packets = [freeze(w, project="rates", context=c) for c in (False, True)]
    shutil.copyfile(backup, path)
    with monkeypatch.context() as patch:
        patch.setattr(
            storage, "MIGRATIONS", [*old, (10, storage.MIGRATIONS[9][1] + "\nBROKEN SQL;")]
        )
        with pytest.raises(sqlite3.OperationalError):
            Store(path)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 9
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='refresh_runs'").fetchall()
    with Store(path) as store:
        assert store.one("PRAGMA user_version")["user_version"] == 10
        verify(Workspace(store))

    def factory(store):
        f.store = store
        return Workspace(store, PublicClient(f, f, f))

    monkeypatch.setattr(cli, "Workspace", factory)
    args = ["--db", str(path)]
    assert cli.main([*args, "research", "refresh", "--project", "rates", "--manifest"]) == 0
    r = json.loads(capsys.readouterr().out)["manifest"]
    rid = str(r["refresh_id"])
    assert cli.main([*args, "research", "refresh-manifest", rid]) == 0
    assert json.loads(capsys.readouterr().out) == r
    assert (
        cli.main([*args, "research", "rate-board", "--project", "rates", "--refresh-id", rid]) == 0
    )
    assert json.loads(capsys.readouterr().out)["banks"]
    assert (
        cli.main(
            [
                *args,
                "packet",
                "build",
                "--project",
                "rates",
                "--refresh-id",
                rid,
                "--output-dir",
                str(tmp_path / "out"),
            ]
        )
        == 0
    )
    with Store(path) as store:
        verify(Workspace(store))
    shutil.copyfile(backup, path)
    monkeypatch.setattr(storage, "MIGRATIONS", old)
    with Store(path) as store:
        assert store.one("PRAGMA user_version")["user_version"] == 9
        verify(Workspace(store))


def test_pinned_reads_reject_unobserved_or_conflicting_parent(setup):
    w, f = setup
    run(w, event="801")
    f.faults["/events/801", None] = HttpReadError(SENTINEL)
    failed = run(w, market="100")
    assert failed["status"] == "partial"
    with pytest.raises(ValueError, match="Refresh"):
        freeze(w, market="100", refresh_id=failed["refresh_id"])
    assert failed["events"]["801"]["status"] == "unavailable"
    assert failed["events"]["801"]["retrieved_at"] is None
    assert w.show("100").snapshot.snapshot_id == failed["markets"]["100"]["snapshot_id"]

    f.faults.clear()
    child = f.events["801"]["markets"][0]
    f.faults["/markets/100", None] = {
        **child,
        "events": [{"id": "801"}],
        "clobTokenIds": ["999", "10011"],
    }
    mixed = run(w, project="rates")
    assert mixed["status"] == "partial"
    assert mixed["events"]["801"]["status"] == "partial"
    with pytest.raises(ValueError, match="Refresh"):
        rate_board(w, "rates", refresh_id=mixed["refresh_id"])
    assert build_constraints(w, ["100"]).constraints[0].kind == "at_most_one"


def test_late_metadata_failure_cannot_backdate_last_attempt(setup):
    w, f = setup
    f.faults["/events/801", None] = HttpReadError(SENTINEL)
    old = collect(w)
    f.faults.clear()
    new = run(w, event="801")
    latest_attempt = w.require("100")["last_attempt_at"]
    late = refresh.commit(w, old)
    assert w.require("100")["last_attempt_at"] == latest_attempt
    assert late["markets"]["100"]["previous_snapshot_id"] == new["markets"]["100"]["snapshot_id"]


def test_project_rechecks_membership_when_gamma_omits_parent(setup):
    w, feed = setup
    for event in feed.events.values():
        for child in event["markets"]:
            feed.faults["/markets/" + child["id"], None] = child
    r = run(w, project="rates")
    assert r["status"] == "complete"
    assert set(r["events"]) == set(feed.events)
    assert sum(p.startswith("/events/") for p, _, _ in feed.calls) == 3
    assert r["markets"]["400"]["event_id"] == "804"
    assert rate_board(w, "rates", refresh_id=r["refresh_id"])["banks"]
    assert freeze(w, project="rates", refresh_id=r["refresh_id"]).packet.events

    feed.faults["/events/801", None] = HttpReadError(SENTINEL)
    failed = run(w, market="100")
    assert failed["status"] == "partial" and failed["problems"]
    with pytest.raises(ValueError, match="Refresh"):
        freeze(w, market="100", refresh_id=failed["refresh_id"])
    feed.faults.clear()
    child = feed.events["801"]["markets"].pop(0)
    feed.faults["/markets/100", None] = child
    missing = run(w, market="100")
    assert missing["expected"]["100"]["event_id"] == "801"
    assert missing["markets"]["100"]["event_id"] is None
    assert missing["events"]["801"]["status"] == "partial"
    with pytest.raises(ValueError, match="Refresh"):
        freeze(w, market="100", refresh_id=missing["refresh_id"])


@pytest.mark.parametrize("first_lookup_fails", [False, True])
def test_sibling_cannot_certify_an_unconfirmed_asset(setup, first_lookup_fails):
    w, feed = setup
    market = feed.events["801"]["markets"][0]
    feed.faults["/markets/100", None] = {**market, "clobTokenIds": ["999", "10011"]}
    if first_lookup_fails:
        feed.faults["/events/801", None] = [HttpReadError(SENTINEL)]
    r = run(w, project="rates")
    assert r["status"] == "partial"
    assert r["markets"]["100"]["event_id"] is None
    assert r["markets"]["101"]["event_id"] == "801"
    with pytest.raises(ValueError, match="Refresh"):
        rate_board(w, "rates", refresh_id=r["refresh_id"])
    assert r["events"]["801"]["status"] == "partial"
