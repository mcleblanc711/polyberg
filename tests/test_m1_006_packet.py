"""Golden depth arithmetic and frozen, credential-free BoC evidence."""

import json
from datetime import timedelta
from decimal import Decimal, localcontext
from pathlib import Path

import jsonschema
import pytest
from test_m1_005_refresh import run, seed
from test_research import SENTINEL

from polyberg import cli
from polyberg.research.liquidity import metrics
from polyberg.research.models import PACKET_V3, ResearchPacketV3, canonical
from polyberg.research.packets import freeze, load_frozen, render, verify_export
from polyberg.research.public import _observed_book
from polyberg.research.rates import rate_board
from polyberg.research.storage import Store
from polyberg.research.workspace import Workspace


def book(asset="10010", **changes):
    return {
        "asset_id": asset,
        "bids": [{"price": "0.35", "size": "8"}, {"price": "0.38", "size": "3"}],
        "asks": [{"price": "0.46", "size": "6"}, {"price": "0.42", "size": "2"}],
        "tick_size": "0.01",
        "timestamp": "1793016000000",
        **changes,
    }


def walk(size, **changes):
    observed = _observed_book(
        book(**changes), "10010", None, "https://example.org", "2026-10-26T12:00:00Z"
    )
    return metrics(observed, Decimal(size))


def test_hand_calculated_depth_and_tick_gaps():
    m = walk("5")
    assert (m.best_bid, m.best_ask, m.empty_ticks_inside_spread) == ("0.38", "0.42", 3)
    buy, sell = m.buy_from_asks, m.sell_into_bids
    # Buy 2 at .42 and 3 at .46. Sell 3 at .38 and 2 at .35.
    assert (buy.notional, buy.vwap) == ("2.22", "0.444")
    assert (sell.notional, sell.vwap) == ("1.84", "0.368")
    assert [r.model_dump() for r in buy.levels] == [
        dict(
            price="0.42",
            displayed_at_price="2",
            cumulative_shares="2",
            cumulative_notional="0.84",
            empty_ticks_from_previous=None,
        ),
        dict(
            price="0.46",
            displayed_at_price="6",
            cumulative_shares="8",
            cumulative_notional="3.60",
            empty_ticks_from_previous=3,
        ),
    ]
    final = sell.levels[-1]
    assert (
        final.cumulative_shares,
        final.cumulative_notional,
        final.empty_ticks_from_previous,
    ) == ("11", "3.94", 2)
    with localcontext(prec=3):
        assert walk("5") == m
        assert walk("2.5").buy_from_asks.vwap == "0.428"
        assert walk("3").buy_from_asks.vwap == "0.433333333333333333"
        assert walk("8").buy_from_asks.vwap == "0.45"
        assert walk("8.000000000000000001").buy_from_asks.status == "insufficient_depth"


def test_price_missing_or_unreliable():
    one = walk("1", asks=[])
    assert one.best_ask is None and one.empty_ticks_inside_spread is None
    assert one.buy_from_asks.status == "insufficient_depth"
    assert one.buy_from_asks.vwap is one.buy_from_asks.notional is None
    assert one.sell_into_bids.vwap == "0.38"
    assert walk("17").sell_into_bids.vwap is None
    assert walk("1", tick_size="0.03").empty_ticks_inside_spread is None
    assert walk("1", tick_size=None).buy_from_asks.levels[1].empty_ticks_from_previous is None
    for bad in (
        [{"price": "0.55", "size": "1"}],
        [{"price": "0.21", "size": "2"}] * 2,
        [{"price": "0.21", "size": "2"}, {}],
    ):
        result = walk("1", bids=bad)
        assert result.sell_into_bids.status == "unreliable"
        assert result.buy_from_asks.vwap is None
        assert result.empty_ticks_inside_spread is None


def test_frozen_boc_is_a_superset_of_v2(tmp_path, monkeypatch, capsys):
    db = tmp_path / "boc.sqlite"
    with Store(db) as store:
        w, f = seed(store, monkeypatch)
        f.faults["/book", "10010"] = book()
        r = run(w, project="rates", include_rewards=True)
        rid = r["refresh_id"]
        opts = dict(project="rates", refresh_id=rid, generated_at=f.clock())
        before = rate_board(w, "rates", refresh_id=rid, now=f.now)
        calls = len(f.calls)
        v1 = freeze(w, **opts)
        v2 = freeze(w, context=True, **opts)
        v3 = freeze(w, depth_shares="5", **opts)
        assert v3 == freeze(w, depth_shares="5", context=True, **opts)
        assert rate_board(w, "rates", refresh_id=rid, now=f.now) == before
        assert len(f.calls) == calls
        p = v3.packet
        schema = json.loads(
            Path("schemas/research_packet_v3.schema.json").read_text(encoding="utf-8")
        )
        assert schema == ResearchPacketV3.model_json_schema()
        validator = jsonschema.Draft202012Validator(schema)
        data = p.model_dump(mode="json")
        validator.validate(data)
        data["evidence"]["100"]["outcomes"]["100:0"]["book"]["unexpected"] = True
        with pytest.raises(jsonschema.ValidationError):
            validator.validate(data)
        assert p.schema_version == PACKET_V3 and p.refresh_id == rid
        assert p.markets == v2.packet.markets == v1.packet.markets
        assert p.context == v2.packet.context and p.context.constraints
        assert p.events == v1.packet.events
        assert "depth_shares" not in canonical(v2.packet)
        assert set(p.evidence) == set(r["refreshed"])
        assert len(p.evidence) == 15
        for mid, m in p.evidence.items():
            raw = r["markets"][mid]
            assert m.snapshot_id == raw["snapshot_id"]
            assert m.activity.open_interest_retrieved_at == raw["open_interest"]["retrieved_at"]
            assert m.rewards.status == "active" and m.rewards.terms.min_size_shares == 20
            assert m.rewards.retrieved_at == raw["rewards"]["retrieved_at"]
            assert raw["condition_id"] in m.rewards.source_url
            for oid, o in m.outcomes.items():
                assert o.book.asset_id == raw["assets"][oid]
                assert o.book.retrieved_at == o.components["book"].retrieved_at
                assert o.freshness == "fresh"
                assert o.components["midpoint"].snapshot_id == m.snapshot_id
        assert p.evidence["100"].outcomes["100:0"].derived == walk("5")
        original = render(v3)
        assert SENTINEL not in original["canonical.json"]
        assert "20 shares" in original["shared.md"] and "4.5 cents" in original["shared.md"]
        assert "0.444 | 0.368" in original["shared.md"]
        with pytest.raises(ValueError):
            freeze(w, depth_shares="5", max_age_hours=float("inf"), **opts)
        with pytest.raises(ValueError, match="refresh-id"):
            freeze(w, project="rates", depth_shares="5")
        for bad in ("0", "-1", "1e3", "NaN", "0.0", "9" * 80):
            with pytest.raises(ValueError):
                freeze(w, depth_shares=bad, **opts)
    args = ["--db", str(db), "packet"]
    out = tmp_path / "out"
    assert (
        cli.main(
            [
                *args,
                "build",
                "--project",
                "rates",
                "--refresh-id",
                str(rid),
                "--depth-shares",
                "5",
                "--output-dir",
                str(out),
            ]
        )
        == 0
    )
    result = json.loads(capsys.readouterr().out)
    assert result["packet"]["schema_version"] == PACKET_V3
    assert verify_export(out / result["packet_id"]) == result["export"]["manifest"]
    with Store(db) as store:
        f.store = store
        w = Workspace(store, w.public)
        run(w, event="801")
        with pytest.raises(ValueError, match="Refresh"):
            freeze(w, depth_shares="5", **opts)
        monkeypatch.setenv("POLYBERG_MAX_CONTEXT_AGE_HOURS", "0.1")
        assert render(load_frozen(w, v3.packet_id)) == original
    assert cli.main([*args, "render", v3.packet_id, "--output-dir", str(out)]) == 0
    assert json.loads(capsys.readouterr().out)["contents"] == original


def test_stale_missing_and_retained_sources(tmp_path, monkeypatch):
    with Store(tmp_path / "boc.db") as store:
        w, f = seed(store, monkeypatch)
        r = run(w, market="100", include_rewards=True)
        sid = r["markets"]["100"]["snapshot_id"]
        later = (f.now + timedelta(minutes=90)).isoformat()
        stale = freeze(
            w,
            market="100",
            refresh_id=r["refresh_id"],
            depth_shares="5",
            generated_at=later,
            max_age_hours=1,
        )
        m = stale.packet.evidence["100"]
        assert m.rewards.status == "stale" and m.rewards.terms
        assert m.outcomes["100:0"].freshness == "stale"
        f.faults["/book", "10010"] = TimeoutError(SENTINEL)
        for requested in (False, True):
            f.faults["/rewards/markets/" + r["markets"]["100"]["condition_id"], None] = (
                TimeoutError(SENTINEL)
            )
            new = run(w, market="100", include_rewards=requested)
            v = freeze(
                w,
                market="100",
                refresh_id=new["refresh_id"],
                depth_shares="5",
                generated_at=f.clock(),
            )
            m = v.packet.evidence["100"]
            assert m.rewards.status == ("failed" if requested else "unrequested")
            assert m.rewards.terms is None
            assert "Minimum size unknown (shares)" in render(v)["shared.md"]
            o = m.outcomes["100:0"]
            assert o.book is o.derived is None and o.freshness == "missing"
            assert o.components["book"].status == "retained"
            assert o.components["book"].snapshot_id == sid
            assert o.components["depth"].snapshot_id is None
            assert m.outcomes["100:1"].derived.buy_from_asks.status == "priced"


def test_full_ladder_and_market_specific_reward_boundaries(tmp_path, monkeypatch):
    from test_m1_004_rewards import config, page

    from polyberg.research.public import market_identity

    with Store(tmp_path / "depth.db") as store:
        w, feed = seed(store, monkeypatch)
        child = feed.events["804"]["markets"][0]
        feed.faults["/rewards/markets/" + child["conditionId"], None] = page(
            market_identity(child),
            rewards_min_size=50,
            rewards_config=[config(start_date=feed.now.date().isoformat())],
        )
        feed.faults["/book", "40080"] = book(
            "40080", asks=[{"price": f"0.{n}", "size": "1"} for n in range(51, 39, -1)]
        )
        run_id = run(w, market="400", include_rewards=True)["refresh_id"]
        frozen = freeze(
            w, market="400", refresh_id=run_id, depth_shares="12", generated_at=feed.clock()
        )
        m = frozen.packet.evidence["400"]
        assert m.rewards.status == "unknown"
        assert m.rewards.terms.min_size_shares == 50
        assert "50 shares" in render(frozen)["shared.md"]
        outcome = m.outcomes["400:0"]
        assert len(outcome.book.asks) == len(outcome.derived.buy_from_asks.levels) == 12
        assert outcome.derived.buy_from_asks.vwap == "0.455"
