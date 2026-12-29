import json
from pathlib import Path

import pytest

from polyberg.account.cli import guard, main
from polyberg.account.core import db_open, get, ingest
from polyberg.account.packet import destination, files, health, publish, report, verify
from polyberg.account.providers import drain, ntfy, sync


def rows():
    return list(map(json.loads, Path("examples/account/replay.jsonl").read_text().splitlines()))


def test_recovery(tmp_path):
    path = tmp_path / "db"
    db = db_open(path)
    for i, e in enumerate(rows() * 2):
        if i == 4:
            db.close()
            db = db_open(path)
        view = ingest(db, [e], 1, True)
        assert db.execute("select count(*) from outbox").fetchone()[0] == (
            0 if i == 0 else 1 if i < 5 else 2
        )
    assert [x["remaining"] for x in view["fills"]] == ["7", "5"]
    assert view["orders"][0]["canceled"] == "5"


def test_legs():
    e = rows()[1]
    leg = e["legs"][0]
    e["legs"] += [dict(leg, maker="b", side="SELL"), dict(leg, maker="c", owned=False)]
    db = db_open(":memory:")
    v = ingest(db, [e, dict(e, status="MATCHED")], 1, True)
    assert {f["side"] for f in v["fills"]} == {"BUY", "SELL"}
    assert all(f["remaining"] is None and f["status"] == "CONFIRMED" for f in v["fills"])
    with pytest.raises(ValueError):
        ingest(db, [dict(e, status="FAILED")], 2)
    e.update(ours=True, legs=[dict(leg, owned=False)])
    v = ingest(db_open(":memory:"), [dict(e, status="FAILED"), dict(e, status="MATCHED")], 1, True)
    assert v["fills"][0]["status"] == "FAILED"
    assert v["fills"][0]["role"] == "TAKER"


wallet = "0x" + "a" * 40
cfg = {"wallet": wallet, "policy": "public_observed"}


class Api:
    def __init__(self):
        self.activity = []
        self.item = dict(
            proxy_wallet=wallet,
            condition_id="demo",
            token_id="42",
            title="Title",
            outcome="Yes",
            event_slug="test",
            owner="SECRET",
            current_size=3,
        )

    def __call__(self, route, params):
        if route == "status":
            return {"data": {"age_seconds": 1, "serving": {"lag_seconds": 3}}}
        return dict(
            data=[self.item] if route == "positions" else self.activity,
            pagination=dict(has_more=False, next_cursor=None),
        )

    def trade(self, t):
        data = dict(self.item)
        del data["current_size"]
        self.activity.insert(
            0,
            dict(
                data,
                type="TRADE",
                size=2,
                price=0.42,
                side="SELL",
                timestamp=t,
                transaction_hash=str(t),
            ),
        )


def test_public(tmp_path):
    api = Api()
    api.trade(10)
    db = db_open(tmp_path / "db")
    assert sync(db, cfg, 100, api)
    assert health(db, 100)["pending"] == 0
    api.trade(130)
    api.trade(130)
    api.trade(120)
    assert not sync(db, cfg, 140, lambda *a: {})
    assert health(db, 140)["last_success"] == 100
    assert sync(db, cfg, 150, api)
    assert sync(db, cfg, 160, api)
    assert health(db, 160)["pending"] == 2
    drain(db, lambda *a: 1 / 0, 160)
    assert health(db, 160)["failure"] == 160
    sent = {}
    drain(db, sent.__setitem__, 192)
    drain(db, sent.__setitem__, 193)
    assert len(sent) == 2 and all(
        "Unverified" in x and "remaining unknown" in x for x in sent.values()
    )
    doc = report(db, cfg, 200, 0)
    assert doc["positions"]["value"][0]["size"] == "3"
    assert doc["cash"] is None and len(doc["trades"]) == 4
    key, data = files(doc)
    assert all(wallet.encode() not in b and b"SECRET" not in b for b in data.values())
    publish(tmp_path, key, data)
    assert verify(tmp_path, key) == data
    (tmp_path / key / "morning.md").write_text("changed")
    with pytest.raises(ValueError):
        verify(tmp_path, key)
    assert health(db, 500)["stale"]


def test_confirmed_only_and_incomplete():
    api = Api()
    db = db_open(":memory:")
    for t in (100, 200):
        api.trade(t)
        assert sync(db, {"wallet": wallet}, t, api)
    assert not health(db, 200)["pending"]
    api.item["proxy_wallet"] = "wrong"
    assert not sync(db, cfg, 210, api)
    assert get(db, "positions")["at"] == 200

    def bad(route, params):
        page = api(route, params)
        if route == "activity":
            page["pagination"]["has_more"] = True
        return page

    assert not sync(db, cfg, 220, bad)
    assert get(db, "activity")["at"] == 210


@pytest.fixture(autouse=True)
def sandbox(monkeypatch):
    exists = Path.exists
    monkeypatch.setattr(Path, "exists", lambda p: False if p == Path("/tmp/.git") else exists(p))


def test_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert main(["init"]) == 0
    for command in ("sync", "monitor"):
        assert main([command]) == 1
        error = capsys.readouterr().err
        assert "wallet" in error and "config.toml" in error and "KeyError" not in error
    assert main(["morning", "--offline"]) == 0
    assert "Unknown" in capsys.readouterr().out
    assert main(["replay", "--file", "examples/account/replay.jsonl"]) == 0
    assert len(json.loads(capsys.readouterr().out)["alerts"]) == 2
    assert main(["packet", "build"]) == 0
    key = capsys.readouterr().out.strip()
    assert main(["packet", "verify", key]) == 0
    with pytest.raises(ValueError):
        guard(Path.cwd() / "reports")


@pytest.mark.parametrize("visibility", ["private", "public", "internal"])
def test_github(tmp_path, monkeypatch, visibility):
    (tmp_path / ".git").mkdir()
    config = dict(repository_id=1, repository="test/private", checkout=str(tmp_path))

    def git(cmd, **kw):
        if "rev-parse" in cmd:
            return str(tmp_path)
        if "get-url" in cmd:
            return "git@github.com:test/private.git"
        return "origin"

    monkeypatch.setattr("subprocess.check_output", git)

    def read(*args):
        return dict(id=1, full_name="test/private", private=True, visibility=visibility)

    if visibility == "private":
        assert destination(config, "test", read) == tmp_path
    else:
        with pytest.raises(ValueError):
            destination(config, "test", read)
    with pytest.raises(ValueError):
        destination(dict(config, repository_id=2), "test", read)


def test_ntfy(monkeypatch):
    calls = []

    def send(*args):
        calls.append(args)
        return {"id": "ok"}

    monkeypatch.setattr("polyberg.account.providers.request", send)
    ntfy({"ntfy": "https://test.invalid/private"}, "secret", "abc", "message")
    assert calls[0][3]["X-Sequence-ID"] == "abc"
    with pytest.raises(ValueError):
        ntfy({"ntfy": "http://test.invalid/private"}, "secret", "abc", "message")


def test_research_link_and_import(tmp_path):
    from datetime import datetime

    from polyberg.research.models import canonical, digest

    path = tmp_path / "research.sqlite3"
    import sqlite3

    research = sqlite3.connect(path)
    research.executescript("""
    create table packet_snapshots(packet_id,snapshot_sha256,data,generated_at);
    create table outcomes(outcome_id,asset_id);
    create table price_history_fetches(fetch_id,outcome_id,retrieved_at,source_url,points,warnings);
    """)
    packet = json.loads(Path("examples/research/single-contract/canonical.json").read_text())
    sha = digest(canonical(packet))
    at = packet["generated_at"]
    t = int(datetime.fromisoformat(at).timestamp()) + 10
    research.execute(
        "insert into packet_snapshots values(?,?,?,?)", (sha, sha, canonical(packet), at)
    )
    market = packet["events"][0]["contracts"][0]
    outcome = market["outcomes"][0]
    research.execute(
        "insert into outcomes values(?,?)", (outcome["outcome_id"], outcome["asset_id"])
    )
    for i, ts in enumerate([at, "2026-12-30T00:00:00+00:00"]):
        research.execute(
            "insert into price_history_fetches values(?,?,?,?,?,?)",
            (
                i,
                outcome["outcome_id"],
                ts,
                "https://data-api.polymarket.com/v2/prices-history",
                json.dumps([dict(t=t - 1 + i, p=0.42, r=300)]),
                "[]",
            ),
        )
    research.commit()
    db = db_open(":memory:")
    trade = rows()[1]
    trade["matched_at"] = t
    trade["legs"][0].update(asset=outcome["asset_id"], condition=market["condition_id"])
    snapshot = dict(
        kind="snapshot",
        complete=True,
        version=1,
        source="manual",
        at=t,
        cash="0",
        currency="USD",
        orders=[],
    )
    ingest(db, [snapshot, trade], t)
    assert not health(db, t)["pending"]
    doc = report(db, {"research_db": str(path)}, t + 1, 0)
    f = doc["trades"][0]
    assert f["packet"]["packet"] == sha
    assert set(f["prices"]) == {"captured", "reconstructed"}
    assert doc["cash"]["value"] == "0"
    assert research.execute("select data from packet_snapshots").fetchone()[0] == canonical(packet)
    with pytest.raises(ValueError):
        ingest(db, [dict(snapshot, secret="sentinel")], t)
    with pytest.raises(ValueError):
        ingest(db, [dict(snapshot, source=wallet)], t)


def test_partial_and_rollback():
    db = db_open(":memory:")
    order, trade = rows()[:2]
    v = ingest(db, [order, dict(trade, status="MATCHED")], 1, True)
    assert v["orders"][0]["remaining"] is None
    assert not health(db, 1)["pending"]
    v = ingest(db, [trade], 2, True)
    assert v["orders"][0]["remaining"] == "7"
    assert health(db, 2)["pending"] == 1
    with pytest.raises(ValueError):
        ingest(db, [dict(trade, trade="new", legs=trade["legs"] * 2)], 3)
    assert get(db, "import") == v


def test_public_request_identity(monkeypatch):
    from polyberg.account import providers
    from polyberg.http import DEFAULT_USER_AGENT

    calls = []
    monkeypatch.setattr(providers, "request", lambda url, **kw: calls.append((url, kw)))
    providers.fetch("status", {})
    providers.fetch("activity", {"user": wallet, "cursor": "a+b"})
    base = "https://data-api.polymarket.com/v2/"
    assert calls[0][0] == base + "status"
    assert calls[1][0] == base + f"activity?user={wallet}&cursor=a%2Bb"
    for _, kwargs in calls:
        assert kwargs == {
            "headers": {"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/json"}
        }


def test_restriction_stops_monitor(tmp_path, monkeypatch, capsys):
    from urllib.error import HTTPError

    from polyberg.account import cli

    calls = []

    def forbidden(route, params):
        calls.append(route)
        raise HTTPError("sensitive", 403, "sensitive", {}, None)

    db = db_open(tmp_path / "restricted")
    monkeypatch.setattr(cli, "sync", lambda db, cfg, t: sync(db, cfg, t, forbidden))
    monkeypatch.setattr(cli.signal, "signal", lambda *_: None)
    pytest.importorskip("fcntl")
    cli.monitor(db, cfg, None, tmp_path)
    assert calls == ["status"]
    assert "status HTTP 403" in health(db, 1)["errors"]
    assert "access_restricted" in health(db, 1)["errors"]
    assert "sensitive" not in capsys.readouterr().err
