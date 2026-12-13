"""Offline reproduction for the M1-001 audit."""

import json
from datetime import datetime

from test_research import RULES, FakeHttp
from test_research_rates import boc_event, put

from polyberg import cli
from polyberg.research import packets, public, rates, workspace
from polyberg.research.public import PublicClient
from polyberg.research.storage import Store
from polyberg.research.workspace import Workspace


def test_boc_project_refresh_packet_and_board(tmp_path, monkeypatch, capsys):
    db = tmp_path / "boc.sqlite3"
    out = tmp_path / "exports"
    seed = "2026-12-10T12:00:00+00:00"
    observed = "2026-12-12T12:00:00+00:00"
    clock = observed
    events = [
        boc_event(eid, month, [.05, .20, .60, .10, .05], end, base=base)
        for eid, month, end, base in [
            ("801", "January", "2027-01-27T15:00:00Z", 910),
            ("802", "March", "2027-03-10T15:00:00Z", 920),
            ("803", "April", "2027-04-28T15:00:00Z", 930),
        ]
    ]
    routes = {}
    market_ids = set()
    for event in events:
        fake = FakeHttp(event=event)
        routes[f"/events/{event['id']}"] = fake
        for market in event["markets"]:
            market_ids.add(market["id"])
            routes[f"/markets/{market['id']}"] = fake

    class Gamma:
        def get_json(self, path, params=None):
            return routes[path].get_json(path, params)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(clock).astimezone(tz)

    class SizedClob(FakeHttp):
        def get_json(self, path, params=None):
            result = super().get_json(path, params)
            if path == "/book":
                result["timestamp"] = "1797076799000"
                result["tick_size"] = "0.01"
                for side in ("bids", "asks"):
                    for level in result[side]:
                        level["size"] = "50.25"
            return result

    clob, data = SizedClob(clob=True), FakeHttp(data=True)
    client = PublicClient(Gamma(), clob, data)
    monkeypatch.setattr(cli, "Workspace", lambda store: Workspace(store, client))
    for module in (public, workspace, packets):
        monkeypatch.setattr(module, "utcnow", lambda: clock)
    monkeypatch.setattr(rates, "datetime", Clock)

    with Store(db) as store:
        seeded = Workspace(store, client)
        seeded.create_project("boc-path")
        for event in events:
            put(seeded, event, seed, project="boc-path")
        assert set(seeded.select(project="boc-path")) == market_ids

    def run(*args):
        assert cli.main(["--db", str(db), *args]) == 0
        return json.loads(capsys.readouterr().out)

    def refresh():
        result = run("research", "refresh", "--project", "boc-path")
        assert set(result["refreshed"]) == market_ids
        assert result["failed"] == []

    refresh()
    assert len(clob.calls) == 90
    assert [path for path, _ in data.calls] == ["/v2/oi"]
    board = run("research", "rate-board", "--project", "boc-path")
    (bank,) = board["banks"]
    assert [meeting["event_id"] for meeting in bank["meetings"]] == ["801", "802", "803"]
    buckets = {
        bucket["market_id"]: bucket for meeting in bank["meetings"] for bucket in meeting["buckets"]
    }
    assert set(buckets) == market_ids

    frozen = []
    for version, flags in ((1, []), (2, ["--context"])):
        result = run("packet", "build", "--project", "boc-path", "--output-dir", str(out), *flags)
        packet = result["packet"]
        assert packet["schema_version"] == f"polyberg_research_packet_v{version}"
        assert packet["selection"] == "project:boc-path"
        assert {event["event_id"] for event in packet["events"]} == {"801", "802", "803"}
        assert {market["identification"]["market_id"] for market in packet["markets"]} == market_ids
        for market in packet["markets"]:
            mid = market["identification"]["market_id"]
            assert [o["asset_id"] for o in market["identification"]["outcomes"]] == [
                mid + "10", mid + "11"
            ]
            assert market["rules"]["text"] == RULES
            assert market["rules"]["text_sha256"] == packets.digest(RULES)
            snapshot = market["snapshot"]
            assert snapshot["retrieved_at"] == buckets[mid]["retrieved_at"] == observed
            yes, _ = snapshot["quotes"]
            assert (yes["best_bid"], yes["best_ask"], yes["midpoint"]) == (.29, .31, .30)
            assert yes["book_timestamp"] == "1797076799000"
            assert yes["book_retrieved_at"] == yes["midpoint_retrieved_at"] == observed
            assert buckets[mid]["price"] == yes["midpoint"]
            assert buckets[mid]["price_source"] == "midpoint"
        assert packets.verify_export(out / result["packet_id"]) == result["export"]["manifest"]
        frozen.append(result)

    clock = "2026-12-12T13:00:00+00:00"
    refresh()
    later = run("research", "rate-board", "--project", "boc-path")
    assert later["banks"][0]["meetings"][0]["buckets"][0]["retrieved_at"] == clock
    calls_before_render = len(clob.calls)
    for result in frozen:
        rendered = run(
            "packet", "render", result["packet_id"], "--output-dir", str(out / "rerender")
        )
        assert rendered["snapshot_sha256"] == result["snapshot_sha256"]
        assert rendered["contents"] == result["contents"]
        for name in result["contents"]:
            relative = result["packet_id"] + "/" + name
            assert (out / relative).read_bytes() == (out / "rerender" / relative).read_bytes()
    assert len(clob.calls) == calls_before_render
