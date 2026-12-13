"""Synthetic CLOB responses, offline snapshot lineage and schema-7 recovery."""

import io
import json
import shutil
import sqlite3
import sys
from contextlib import closing
from decimal import Decimal

import pytest
from test_research import AT, SENTINEL, FakeHttp, raw_event, raw_market

from polyberg import cli
from polyberg.research import public, storage
from polyberg.research.models import Discovery, canonical
from polyberg.research.packets import freeze, load_frozen, render
from polyberg.research.public import PublicClient, normalize_market
from polyberg.research.storage import Store
from polyberg.research.workspace import Workspace

MID = "900001"
YES, NO = "900001:0", "900001:1"
ACQUIRED = "2026-10-26T12:00:03+00:00"


def ladder(asset, base):
    def levels(start):
        return [
            {
                "price": f"0.{start + i:03}0",
                "size": f"{base + i}.12345678901234567890",
                "x": SENTINEL,
            }
            for i in (4, 2, 9, 8, 10, 0, 3, 7, 11, 5, 6, 1)
        ]

    return {
        "asset_id": asset,
        "market": raw_market()["conditionId"],
        "timestamp": f"raw-{base}",
        "hash": f"hash-{base}",
        "tick_size": "0.0010",
        "bids": levels(base),
        "asks": levels(base + 20),
        "owner": SENTINEL,
    }


class Books(FakeHttp):
    def __init__(self, assets):
        super().__init__(clob=True)
        self.responses = {assets[0]: ladder(assets[0], 200), assets[1]: ladder(assets[1], 700)}

    def get_json(self, path, params=None):
        result = super().get_json(path, params)
        return self.responses[params["token_id"]] if path == "/book" else result


def client(version="v1"):
    event = raw_event()
    event["markets"] = [
        raw_market(version=version, outcomes=["Yes", "No"], positionIds=["71", "72"])
    ]
    assets = ["71", "72"] if version == "v2" else ["90000110", "90000111"]
    return PublicClient(FakeHttp(event=event), Books(assets), FakeHttp(data=True))


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_historical_books_survive_reopen_refresh_and_viewer_limit(tmp_path, monkeypatch, version):
    path = tmp_path / "depth.sqlite3"
    api = client(version)
    with Store(path) as store:
        w = Workspace(store, api)
        api.clob.store = store
        monkeypatch.setattr(public, "utcnow", lambda: AT)
        w.follow("event:synthetic-week")
        monkeypatch.setattr(public, "utcnow", lambda: ACQUIRED)
        w.refresh([MID])
        snapshot = w.show(MID).snapshot
        assert len(api.clob.calls) == 12
        changes = w.db.total_changes
        assert len(w.book(MID).outcomes[0].bids) == 10
        assert w.db.total_changes == changes
        assert SENTINEL not in str(store.all("SELECT * FROM outcome_depth"))
        assert "books" not in canonical(freeze(w, market=MID, generated_at=AT).packet)
    with Store(path) as store:
        w = Workspace(store, api)
        api.clob.store = store
        result = w.snapshot_depth(snapshot.snapshot_id)
        assert result.snapshot_id == snapshot.snapshot_id
        assert result.identification.event_id == "700001"
        assert result.identification.market_id == MID
        assert result.identification.condition_id == raw_market()["conditionId"]
        for quote, asset, base, key in zip(
            snapshot.quotes, api.clob.responses, [200, 700], [YES, NO], strict=True
        ):
            book = result.books[key]
            assert book.asset_id == asset
            assert book.source_url == f"https://clob.polymarket.com/book?token_id={asset}"
            assert book.retrieved_at == quote.book_retrieved_at == ACQUIRED
            assert book.book_timestamp == quote.book_timestamp == f"raw-{base}"
            assert book.book_hash == f"hash-{base}"
            assert book.tick_size == "0.0010"
            assert not book.warnings
            for side, levels in (("bids", book.bids), ("asks", book.asks)):
                expected = sorted(
                    api.clob.responses[asset][side],
                    key=lambda x: Decimal(x["price"]),
                    reverse=side == "bids",
                )
                assert [(x.price, x.size) for x in levels] == [
                    (x["price"], x["size"]) for x in expected
                ]
            assert book.best_bid == Decimal(base + 11) / 1000
            assert book.best_ask == Decimal(base + 20) / 1000
            assert book.spread == Decimal(".009")
            assert book.book_midpoint == Decimal(2 * base + 31) / 2000
            assert quote.best_bid == float(book.best_bid)
            assert quote.best_ask == float(book.best_ask)
            assert quote.midpoint == 0.30  # Independent endpoint.
        api.clob.fail.add(("/book", result.books[YES].asset_id))
        w.refresh([MID])
        later = w.show(MID).snapshot
        assert later.quotes[0].book_retrieved_at == ACQUIRED
        assert any("retained" in msg for msg in later.quotes[0].warnings)
        assert w.snapshot_depth(later.snapshot_id).books[YES] is None
        assert w.snapshot_depth(later.snapshot_id).books[NO] is not None
        api.gamma.event["markets"][0]["version"] = "unknown"
        w.refresh([MID])
        assert w.show(MID).identification.outcomes[0].asset_id is None
        assert w.snapshot_depth(snapshot.snapshot_id) == result
        for sql in ("UPDATE outcome_depth SET data='{}'", "DELETE FROM outcome_depth"):
            with pytest.raises(sqlite3.IntegrityError, match="Immutable"):
                w.db.execute(sql)


def collect(tmp_path, edit):
    api = client()
    edit(api.clob.responses["90000110"])
    with Store(tmp_path / "cases.db") as store:
        w = Workspace(store, api)
        w.follow("market:" + MID)
        snapshot = w.show(MID).snapshot
        result = w.snapshot_depth(snapshot.snapshot_id)
        assert result.books[NO].best_bid == Decimal(".711")
        return result.books[YES], snapshot.quotes[0]


@pytest.mark.parametrize("case", ["missing", "one-sided", "empty", "bad-array"])
def test_partial_sides_are_not_prices(tmp_path, case):
    def edit(raw):
        if case == "missing":
            del raw["asks"]
        else:
            raw["asks"] = {} if case == "bad-array" else []
        if case == "empty":
            raw["bids"] = []
        del raw["tick_size"]
        del raw["timestamp"]

    book, quote = collect(tmp_path, edit)
    assert book.tick_size is book.book_timestamp is None
    assert book.asks == [] and book.best_ask is quote.best_ask is None
    assert book.spread is book.book_midpoint is None
    assert "Incomplete order book" in book.warnings
    if case == "empty":
        assert book.best_bid is quote.best_bid is None
    else:
        assert book.best_bid == Decimal(".211") and len(book.bids) == 12


@pytest.mark.parametrize(
    "change",
    [
        {"asset_id": "90000111"},
        {"asset_id": None},
        {"market": "other"},
        {"bids": None, "asks": {}},
    ],
)
def test_mismatched_or_malformed_book_unavailable(tmp_path, change):
    book, quote = collect(tmp_path, lambda raw: raw.update(change))
    assert book is quote.book_retrieved_at is quote.best_bid is None
    assert "Public order book unavailable" in quote.warnings


def test_duplicate_prices_are_stable(tmp_path):
    book, _ = collect(
        tmp_path,
        lambda raw: raw.update(
            bids=[
                {"price": ".20", "size": "4"},
                {"price": "0.200", "size": "1"},
            ]
        ),
    )
    assert [x.size for x in book.bids] == ["4", "1"]
    assert book.warnings == ["Duplicate bids price"]


def test_crossing_uses_exact_prices(tmp_path):
    low = ".30000000000000000000000000000001"
    high = ".30000000000000000000000000000002"
    book, _ = collect(
        tmp_path,
        lambda raw: raw.update(
            bids=[
                {"price": low, "size": "3"},
                {"price": high, "size": "4"},
            ],
            asks=[{"price": low, "size": "9"}],
        ),
    )
    assert [x.size for x in book.bids] == ["4", "3"]
    assert book.spread == Decimal("-1e-32")
    assert book.book_midpoint == Decimal(low + "5")
    assert "Crossed order book" in book.warnings


def test_malformed_levels_do_not_displace_valid_sized_levels(tmp_path):
    def edit(raw):
        raw["tick_size"] = "NaN"
        raw["bids"].extend(
            [
                None,
                {"price": "1"},
                {"price": ".9", "size": False},
                {"price": ".99", "size": "0"},
                {"price": "2", "size": "1"},
                {"price": "nan", "size": "1"},
                {"price": "0.9", "size": "-1"},
            ]
        )

    book, quote = collect(tmp_path, edit)
    assert len(book.bids) == 12 and quote.best_bid == 0.211
    assert book.tick_size is None
    assert "Malformed bids level omitted" in book.warnings


def test_copied_v7_rollback_upgrade_and_restore(tmp_path, monkeypatch, capsys):
    backup, work = tmp_path / "backup.db", tmp_path / "work.db"
    old = storage.MIGRATIONS[:7]
    with monkeypatch.context() as patch:
        patch.setattr(storage, "MIGRATIONS", old)
        with Store(backup) as store:
            w = Workspace(store)
            w.ingest(Discovery(markets=[normalize_market(raw_market(), AT)]))
            snap = w.show(MID).snapshot
            frozen = [freeze(w, market=MID, generated_at=AT, context=c) for c in [False, True]]
            contents = [render(f) for f in frozen]
    shutil.copyfile(backup, work)
    with monkeypatch.context() as patch:
        broken = (8, storage.MIGRATIONS[7][1] + "\nBROKEN SQL;")
        patch.setattr(storage, "MIGRATIONS", [*old, broken])
        with pytest.raises(sqlite3.OperationalError):
            Store(work)
    with closing(sqlite3.connect(work)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 7
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='outcome_depth'").fetchall()
    with monkeypatch.context() as patch:
        patch.setattr(storage, "MIGRATIONS", storage.MIGRATIONS[:8])
        with Store(work) as store:
            assert store.one("PRAGMA user_version")["user_version"] == 8
    with Store(work) as store:
        w = Workspace(store, client())
        assert w.snapshot_depth(snap.snapshot_id).books == {YES: None, NO: None}
        assert w.show(MID).snapshot == snap
        w.refresh([MID])
        assert w.snapshot_depth(w.show(MID).snapshot.snapshot_id).books[YES]
        assert w.snapshot_depth(snap.snapshot_id).books[YES] is None
        assert [render(load_frozen(w, f.packet_id)) for f in frozen] == contents
        assert not store.all("PRAGMA foreign_key_check")
    args = ["--db", str(work), "research"]
    assert cli.main([*args, "show", MID]) == 0
    shown = json.loads(capsys.readouterr().out)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"operation": "show", "market": MID})))
    assert cli.main([*args, "rpc"]) == 0
    assert json.loads(capsys.readouterr().out) == shown
    assert "books" not in shown["snapshot"]
    shutil.copyfile(backup, work)
    monkeypatch.setattr(storage, "MIGRATIONS", old)
    with Store(work) as store:
        w = Workspace(store)
        assert store.one("PRAGMA user_version")["user_version"] == 7
        assert w.show(MID).snapshot == snap
        assert [render(load_frozen(w, f.packet_id)) for f in frozen] == contents


def test_swapped_responses_and_ambiguous_gamma_assets(tmp_path):
    api = client()
    responses = api.clob.responses
    responses["90000110"], responses["90000111"] = responses["90000111"], responses["90000110"]
    with Store(tmp_path / "bad.db") as store:
        w = Workspace(store, api)
        w.follow("market:" + MID)
        snap = w.show(MID).snapshot
        assert w.snapshot_depth(snap.snapshot_id).books == {YES: None, NO: None}
        assert all(q.book_retrieved_at is None for q in snap.quotes)
        api.gamma.event["markets"][0]["clobTokenIds"] = ["90000110", "90000110"]
        api.clob.calls.clear()
        w.refresh([MID])
        assert not api.clob.calls
        assert w.snapshot_depth(w.show(MID).snapshot.snapshot_id).books == {YES: None, NO: None}


def test_price_only_legacy_quotes_never_become_depth(tmp_path):
    book, quote = collect(
        tmp_path, lambda raw: raw.update(bids=[{"price": ".2"}], asks=[{"price": ".4"}])
    )
    assert (quote.best_bid, quote.best_ask) == (0.2, 0.4)
    assert book is None


def test_depth_and_quote_write_rollback_together(tmp_path):
    with Store(tmp_path / "atomic.db") as store:
        w = Workspace(store, client())
        w.db.execute(
            "CREATE TRIGGER fail_depth BEFORE INSERT ON outcome_depth "
            "WHEN NEW.outcome_id='900001:1' BEGIN SELECT RAISE(ABORT,'probe'); END"
        )
        with pytest.raises(sqlite3.IntegrityError, match="probe"):
            w.follow("market:" + MID)
        for table in ("outcome_depth", "outcome_quotes", "market_snapshots", "refresh_attempts"):
            assert not store.all(f"SELECT * FROM {table}")
