"""Synthetic, credential-free market reward observations and schema-8 compatibility."""

import json
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import pytest
from test_m1_002_http import truncated
from test_m1_003_depth import MID, NO, YES, client
from test_research import AT, SENTINEL, raw_market

from polyberg import cli
from polyberg.http import ReadOnlyHttpClient
from polyberg.research import rewards, storage
from polyberg.research.models import canonical
from polyberg.research.packets import freeze, load_frozen, render
from polyberg.research.public import market_identity
from polyberg.research.storage import Store
from polyberg.research.workspace import Workspace

NOW = datetime.fromisoformat(AT)


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(rewards, "utcnow", lambda: AT)
    monkeypatch.setenv("POLYBERG_MAX_CONTEXT_AGE_HOURS", "2")


def config(**changes):
    return {
        "id": 4,
        "asset_address": "0x" + "a" * 40,
        "start_date": "2026-10-10",
        "end_date": "2026-12-01",
        "rate_per_day": 1.25,
        "total_rewards": 0,
        "total_days": 53,
        "other": SENTINEL,
        **changes,
    }


def page(identity, cursor="LTE=", **changes):
    row = {
        "condition_id": identity.condition_id,
        "tokens": [
            {"token_id": o.asset_id, "outcome": o.label.upper()}
            for o in reversed(identity.outcomes)
        ],
        "rewards_min_size": 20,
        "rewards_max_spread": 4.5,
        "rewards_config": [config()],
        "extra": SENTINEL,
        **changes,
    }
    return {"data": [row], "next_cursor": cursor, "count": 1, "limit": 100}


class Pages:
    def __init__(self, *pages):
        self.pages = iter(pages)
        self.calls = []

    def get_json(self, path, params=None):
        self.calls.append((path, params))
        item = next(self.pages)
        if isinstance(item, Exception):
            raise item
        return item


def test_market_scope_sponsorship_pagination_and_exact_units():
    first = market_identity(raw_market())
    second = market_identity(raw_market("900002", version="v2", positionIds=["301", "302"]))
    future = config(id=9, start_date="2026-11-01", rate_per_day=3, total_rewards=93, total_days=31)
    source = Pages(
        page(first, "more"),
        page(first, rewards_config=[future]),
        page(second, rewards_min_size=50, rewards_max_spread=2),
    )
    a = rewards.collect(source, first)
    b = rewards.collect(source, second, sponsored=False)
    path = f"/rewards/markets/{first.condition_id}"
    assert source.calls == [
        (path, {"sponsored": "true"}),
        (path, {"sponsored": "true", "next_cursor": "more"}),
        (f"/rewards/markets/{second.condition_id}", {"sponsored": "false"}),
    ]
    assert a.source_url == f"https://clob.polymarket.com{path}?sponsored=true"
    assert a.sponsored and not b.sponsored
    assert a.status(NOW) == b.status(NOW) == "active"
    assert a.retrieved_at == AT
    assert (a.terms.min_size_shares, a.terms.max_spread_cents) == (20, 4.5)
    assert (b.terms.min_size_shares, b.terms.max_spread_cents) == (50, 2)
    current, later = a.terms.configs
    assert (current.rate_per_day, current.total_rewards) == (1.25, 0)
    assert (later.rate_per_day, later.total_rewards, later.total_days) == (3, 93, 31)
    assert later.asset_address == future["asset_address"]
    assert SENTINEL not in canonical(a)
    assert a.status(NOW - timedelta(seconds=1)) == "unknown"
    assert a.status(NOW + timedelta(hours=2, seconds=1)) == "stale"
    assert a.retrieved_at == AT


@pytest.mark.parametrize(
    ("configs", "status"),
    [
        ([], "inactive"),
        ([config(start_date="2026-11-15")], "inactive"),
        ([config(start_date="2026-10-26")], "unknown"),
        ([config(end_date="2026-10-26")], "unknown"),
        ([config(end_date="2026-10-15")], "unknown"),
        ([config(rate_per_day=0)], "unknown"),
        ([config(rate_per_day=True)], "malformed"),
        ([config(rate_per_day=float("nan"))], "malformed"),
        ([config(end_date="2026-10-08")], "malformed"),
        ([config(start_date="2026-02-29")], "malformed"),
        ([config(asset_address="USD")], "malformed"),
        (None, "malformed"),
    ],
)
def test_status_from_complete_identified_row(configs, status):
    identity = market_identity(raw_market())
    result = rewards.collect(Pages(page(identity, rewards_config=configs)), identity)
    assert result.status(NOW) == status


@pytest.mark.parametrize(
    "fault", ["condition", "asset", "swapped", "duplicate", "v1-token", "threshold"]
)
def test_wrong_market_or_token_is_not_a_reward(fault):
    identity = market_identity(raw_market(version="v2", positionIds=["77", "78"]))
    data = page(identity)
    row = data["data"][0]
    tokens = row["tokens"]
    if fault == "condition":
        row["condition_id"] = "0x" + "b" * 64
    elif fault == "asset":
        tokens[0]["token_id"] = "other"
    elif fault == "swapped":
        tokens[0]["outcome"], tokens[1]["outcome"] = tokens[1]["outcome"], tokens[0]["outcome"]
    elif fault == "duplicate":
        tokens[1] = tokens[0]
    elif fault == "v1-token":
        tokens[0]["token_id"] = identity.outcomes[1].token_id
    else:
        row["rewards_min_size"] = -1
    result = rewards.collect(Pages(data), identity)
    assert result.terms is None and result.status(NOW) == "malformed"


def test_unidentified_skips_network_and_pagination_fails_closed():
    source = Pages()
    for raw in [
        raw_market(conditionId=None),
        raw_market(version="unknown"),
        raw_market(clobTokenIds=["1", "1"]),
    ]:
        result = rewards.collect(source, market_identity(raw))
        assert result.result == "unidentified" and result.source_url is None
    assert not source.calls
    identity = market_identity(raw_market())
    empty = {"count": 0, "data": [], "next_cursor": "LTE="}
    first = page(identity, "next")
    for responses, status in [
        ([empty], "missing"),
        ([first, empty], "incomplete"),
        ([first, first], "incomplete"),
        ([first, page(identity)], "incomplete"),
        ([first, page(identity, rewards_min_size=50)], "incomplete"),
        ([first, TimeoutError(SENTINEL)], "failed"),
        ([{**first, "count": 2}], "incomplete"),
        ([page(identity, str(i)) for i in range(rewards.MAX_PAGES)], "incomplete"),
    ]:
        result = rewards.collect(Pages(*responses), identity)
        assert result.status(NOW) == status and result.terms is None
        assert SENTINEL not in canonical(result)


def install_pages(api, store, *responses):
    original = api.clob.get_json
    pages = Pages(*responses)

    def get_json(path, params=None):
        assert not store.db.in_transaction
        if path.startswith("/rewards/markets/"):
            return pages.get_json(path, params)
        return original(path, params)

    api.clob.get_json = get_json
    return pages


def test_refresh_failures_preserve_books_and_original_observation(tmp_path):
    api = client("v2")
    with Store(tmp_path / "rewards.db") as store:
        w = Workspace(store, api)
        w.follow("market:" + MID)
        identity = w.show(MID).identification
        pages = install_pages(
            api, store, page(identity), OSError(SENTINEL), page(identity, tokens=[])
        )
        w.refresh_event("700001", include_rewards=True)
        old = w.show(MID).snapshot.snapshot_id
        original = w.snapshot_rewards(old, now=NOW)
        assert original["status"] == "active"
        assert original["identification"] == identity.model_dump()
        for expected in ("failed", "malformed", "unavailable"):
            assert w.refresh([MID], include_rewards=expected != "unavailable")["failed"] == []
            new = w.show(MID).snapshot.snapshot_id
            assert w.snapshot_rewards(new, now=NOW)["status"] == expected
            assert w.snapshot_depth(new).books[YES].bids
        assert len(pages.calls) == 3
        assert SENTINEL not in str(store.all("SELECT * FROM market_rewards"))
        stale = w.snapshot_rewards(old, now=NOW + timedelta(days=1))
        assert stale["status"] == "stale" and stale["observation"] == original["observation"]
        for sql in ("UPDATE market_rewards SET data='{}'", "DELETE FROM market_rewards"):
            with pytest.raises(sqlite3.IntegrityError, match="Immutable"):
                w.db.execute(sql)
        store.db.execute(
            "CREATE TRIGGER stop BEFORE INSERT ON market_rewards "
            "BEGIN SELECT RAISE(ABORT,'probe'); END"
        )
        api = client("v2")
        install_pages(api, store, page(identity))
        with pytest.raises(sqlite3.IntegrityError, match="probe"):
            Workspace(store, api).refresh([MID], include_rewards=True)
        assert w.show(MID).snapshot.snapshot_id == new


def test_truncated_reward_response_keeps_both_new_books(tmp_path, monkeypatch):
    api = client("v2")
    with Store(tmp_path / "truncated.db") as store:
        w = Workspace(store, api)
        w.follow("market:" + MID)
        before = w.show(MID).snapshot.snapshot_id
        original = api.clob.get_json
        transport = ReadOnlyHttpClient("https://example.invalid", opener=truncated)

        def read(path, params=None):
            if path.startswith("/rewards/markets/"):
                assert not store.db.in_transaction
                return transport.get_json(path, params)
            return original(path, params)

        monkeypatch.setattr(api.clob, "get_json", read)
        assert w.refresh([MID], include_rewards=True) == {"refreshed": [MID], "failed": []}
        sid = w.show(MID).snapshot.snapshot_id
        assert sid != before
        books = w.snapshot_depth(sid).books
        assert books[YES].bids and books[NO].bids
        result = w.snapshot_rewards(sid, now=NOW)
        assert result["status"] == "failed"
        assert result["observation"]["terms"] is None
        assert SENTINEL not in canonical(result)


def test_upgrade_copy_restore_and_cli(tmp_path, monkeypatch, capsys):
    backup, work = tmp_path / "backup.db", tmp_path / "work.db"
    old = storage.MIGRATIONS[:8]
    with monkeypatch.context() as patch:
        patch.setattr(storage, "MIGRATIONS", old)
        with Store(backup) as store:
            w = Workspace(store, client())
            w.follow("market:" + MID)
            market = w.show(MID)
            sid = market.snapshot.snapshot_id
            depth = w.snapshot_depth(sid)
            packets = [freeze(w, market=MID, context=c, generated_at=AT) for c in (False, True)]
    shutil.copyfile(backup, work)
    with monkeypatch.context() as patch:
        broken = (9, storage.MIGRATIONS[8][1] + "\nBROKEN SQL;")
        patch.setattr(storage, "MIGRATIONS", [*old, broken])
        with pytest.raises(sqlite3.OperationalError):
            Store(work)
    with closing(sqlite3.connect(work)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 8
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='market_rewards'").fetchall()
    with monkeypatch.context() as patch:
        patch.setattr(storage, "MIGRATIONS", storage.MIGRATIONS[:9])
        with Store(work) as store:
            assert store.one("PRAGMA user_version")["user_version"] == 9
    with Store(work) as store:
        w = Workspace(store)
        assert w.snapshot_rewards(sid)["status"] == "unavailable"
        assert w.snapshot_depth(sid) == depth

    def factory(store):
        api = client()
        install_pages(api, store, page(market.identification))
        return Workspace(store, api)

    monkeypatch.setattr(cli, "Workspace", factory)
    args = ["--db", str(work), "research"]
    assert cli.main([*args, "refresh", "--market", MID, "--rewards"]) == 0
    assert json.loads(capsys.readouterr().out) == {"refreshed": [MID], "failed": []}
    assert cli.main([*args, "rewards", MID]) == 0
    saved = json.loads(capsys.readouterr().out)
    assert saved["snapshot_id"] != sid
    assert saved["observation"]["terms"]["min_size_shares"] == 20
    with Store(work) as store:
        w = Workspace(store)
        for f in packets:
            assert render(load_frozen(w, f.packet_id)) == render(f)
        assert not store.all("PRAGMA foreign_key_check")
    shutil.copyfile(backup, work)
    monkeypatch.setattr(storage, "MIGRATIONS", old)
    with Store(work) as store:
        w = Workspace(store)
        assert store.one("PRAGMA user_version")["user_version"] == 8
        assert w.snapshot_depth(sid) == depth and w.show(MID) == market
        for f in packets:
            assert load_frozen(w, f.packet_id) == f


def test_day_rollover_and_uncertain_dates(monkeypatch):
    monkeypatch.setenv("POLYBERG_MAX_CONTEXT_AGE_HOURS", "36")
    identity = market_identity(raw_market())
    for start, expected in [
        ("2026-10-24", "active"),
        ("2026-10-25", "unknown"),
        ("2026-10-27", "unknown"),
        ("2026-10-28", "inactive"),
    ]:
        response = page(identity, rewards_config=[config(start_date=start)])
        obs = rewards.collect(Pages(response), identity)
        assert obs.status(NOW) == expected
        assert obs.status(NOW + timedelta(hours=12)) == "stale"
