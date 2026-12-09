"""Ended markets are hidden by default from listings and search, and flagged in affected."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from test_research import FakeHttp, raw_market

from polyberg.cli import main
from polyberg.research.models import ENDED_GRACE, Identification, is_ended
from polyberg.research.public import PublicClient
from polyberg.research.service import Request, dispatch
from polyberg.research.storage import Store
from polyberg.research.workspace import Workspace

NOW = datetime(2026, 12, 8, 20, 0, tzinfo=UTC)


def ident(lifecycle="active", trading_end=None) -> Identification:
    return Identification(
        market_id="1",
        question="Synthetic?",
        lifecycle=lifecycle,
        trading_end=trading_end,
        api_url="https://gamma-api.polymarket.com/markets/1",
    )


def iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.mark.parametrize("lifecycle", ["closed", "archived", "inactive"])
def test_closed_archived_and_inactive_are_ended_whatever_the_date(lifecycle):
    assert is_ended(ident(lifecycle, iso(NOW + timedelta(days=30))), NOW)
    assert is_ended(ident(lifecycle), NOW)


def test_an_open_market_ends_by_date_only_after_the_grace():
    assert ENDED_GRACE == timedelta(hours=36)
    assert is_ended(ident(trading_end=iso(NOW - timedelta(hours=37))), NOW)
    assert not is_ended(ident(trading_end=iso(NOW - timedelta(hours=35))), NOW)
    # A placeholder end at midnight before a 14:45 UTC announcement stays visible that day.
    assert not is_ended(ident(trading_end="2026-12-09T00:00:00Z"), NOW + timedelta(hours=19))
    assert not is_ended(ident(trading_end=iso(NOW + timedelta(days=1))), NOW)


def test_a_missing_or_unreadable_end_never_ends_a_market():
    assert not is_ended(ident(trading_end=None), NOW)
    assert not is_ended(ident(trading_end="soon"), NOW)
    assert not is_ended(ident("unknown"), NOW)
    # A date without a time or zone is read as UTC.
    assert is_ended(ident(trading_end="2026-12-01"), NOW)
    assert is_ended(ident(trading_end="2026-12-01T00:00:00"), NOW)


def mixed_event():
    """One event: open, closed, archived, a stale 'active' past its end, and one in the grace."""
    now = datetime.now(UTC)
    later, stale, recent = (iso(now + timedelta(days=30)), iso(now - timedelta(days=10)),
                            iso(now - timedelta(hours=12)))  # fmt: skip
    return {
        "id": "700009",
        "slug": "synthetic-mixed",
        "title": "Synthetic mixed lifecycles",
        "markets": [
            raw_market("900011", endDate=later),
            raw_market("900012", closed=True, endDate=later),
            raw_market("900013", archived=True, endDate=later),
            raw_market("900014", endDate=stale),
            raw_market("900015", endDate=recent),
        ],
    }


OPEN = {"900011", "900015"}
ALL = {"900011", "900012", "900013", "900014", "900015"}


@pytest.fixture
def mixed(tmp_path):
    with Store(tmp_path / "closed.sqlite3") as store:
        gamma = FakeHttp(event=mixed_event())
        clob, data = FakeHttp(clob=True), FakeHttp(data=True)
        gamma.store = clob.store = data.store = store
        yield Workspace(store, PublicClient(gamma, clob, data))


def listed(result) -> set[str]:
    return {m["identification"]["market_id"] for m in result["markets"]}


def test_list_hides_ended_markets_by_default_and_counts_them(mixed):
    mixed.create_project("rates")
    mixed.follow("event:synthetic-mixed", "rates")
    for selection in ({}, {"all_markets": True}, {"project": "rates"}):
        result = dispatch(mixed, Request(operation="list", **selection))
        assert listed(result) == OPEN
        assert result["hidden_closed"] == 3
        assert set(result["activity"]) <= OPEN
        shown = dispatch(mixed, Request(operation="list", include_closed=True, **selection))
        assert listed(shown) == ALL
        assert shown["hidden_closed"] == 0


def test_hiding_changes_only_the_listing(mixed):
    mixed.create_project("rates")
    mixed.follow("event:synthetic-mixed", "rates")
    # A market named outright is always listed.
    named = dispatch(mixed, Request(operation="list", market="900012"))
    assert listed(named) == {"900012"} and named["hidden_closed"] == 0
    # Project membership and the refresh selection still hold every market.
    assert set(mixed.select(project="rates")) == ALL
    rows = mixed.store.all("SELECT market_id FROM project_markets")
    assert {r["market_id"] for r in rows} == ALL


def test_search_drops_ended_children_but_keeps_the_full_event(mixed):
    result = dispatch(mixed, Request(operation="search", reference="mixed"))
    assert {m["identification"]["market_id"] for m in result["markets"]} == OPEN
    assert {c["market_id"] for c in result["events"][0]["contracts"]} == OPEN
    # Following the event follows every child, so its expected set stays whole.
    assert set(result["events"][0]["expected_market_ids"]) == ALL
    assert result["hidden_closed"] == 3
    everything = dispatch(
        mixed, Request(operation="search", reference="mixed", include_closed=True)
    )
    assert {m["identification"]["market_id"] for m in everything["markets"]} == ALL
    assert {c["market_id"] for c in everything["events"][0]["contracts"]} == ALL
    assert everything["hidden_closed"] == 0


def test_affected_keeps_ended_markets_and_flags_them(mixed):
    mixed.follow("event:synthetic-mixed")
    mixed.relate("900011", "900012", "related", "Same synthetic topic")
    mixed.relate("900011", "900015", "related", "Same synthetic topic")
    result = dispatch(mixed, Request(operation="affected", market="900011"))
    flags = {a["market_id"]: (a["lifecycle"], a["ended"]) for a in result["affected"]}
    assert flags == {"900012": ("closed", True), "900015": ("active", False)}
    assert all(a["question"] for a in result["affected"])


def test_cli_list_hides_ended_markets_unless_asked(mixed, capsys):
    mixed.follow("event:synthetic-mixed")
    db = ["--db", str(mixed.store.path)]
    assert main([*db, "research", "list"]) == 0
    assert listed(json.loads(capsys.readouterr().out)) == OPEN
    assert main([*db, "research", "list", "--include-closed"]) == 0
    assert listed(json.loads(capsys.readouterr().out)) == ALL


# Round 1 findings.


def test_the_date_rule_applies_only_to_markets_stored_as_open():
    # An unknown lifecycle is not "stored as open": a missing flag never hides a market.
    assert not is_ended(ident("unknown", "2020-01-01T00:00:00Z"), NOW)
    assert is_ended(ident("active", "2020-01-01T00:00:00Z"), NOW)


def test_a_far_future_end_never_overflows():
    assert not is_ended(ident(trading_end="9999-12-31T00:00:00Z"), NOW)
    assert not is_ended(ident(trading_end="9999-12-31T23:59:59+00:00"), NOW)


def edge_event():
    return {
        "id": "700010", "slug": "synthetic-edge", "title": "Synthetic edge cases",
        "markets": [
            raw_market("900021", endDate="2090-01-01T00:00:00Z"),
            raw_market("900022", active=None, endDate="2020-01-01T00:00:00Z"),
            raw_market("900023", endDate="9999-12-31T00:00:00Z"),
            raw_market("900024", closed=True, endDate="2090-01-01T00:00:00Z"),
        ],
    }  # fmt: skip


@pytest.fixture
def edge(tmp_path):
    with Store(tmp_path / "edge.sqlite3") as store:
        gamma = FakeHttp(event=edge_event())
        clob, data = FakeHttp(clob=True), FakeHttp(data=True)
        gamma.store = clob.store = data.store = store
        yield Workspace(store, PublicClient(gamma, clob, data))


def test_unknown_lifecycles_and_far_future_ends_stay_listed_everywhere(edge):
    edge.follow("event:synthetic-edge")
    assert edge.show("900022").identification.lifecycle == "unknown"
    shown = {"900021", "900022", "900023"}
    listed_now = dispatch(edge, Request(operation="list"))
    assert listed(listed_now) == shown and listed_now["hidden_closed"] == 1
    found = dispatch(edge, Request(operation="search", reference="edge"))
    assert {m["identification"]["market_id"] for m in found["markets"]} == shown
    for other in ("900022", "900023", "900024"):
        edge.relate("900021", other, "related", "Same synthetic topic")
    result = dispatch(edge, Request(operation="affected", market="900021"))
    assert {a["market_id"]: a["ended"] for a in result["affected"]} == {
        "900022": False, "900023": False, "900024": True,
    }  # fmt: skip


def test_search_reports_the_open_count_whatever_the_toggle(mixed):
    hidden = dispatch(mixed, Request(operation="search", reference="mixed"))
    shown = dispatch(mixed, Request(operation="search", reference="mixed", include_closed=True))
    for result in (hidden, shown):
        assert result["events"][0]["open_market_ids"] == sorted(OPEN)
        assert len(result["events"][0]["expected_market_ids"]) == len(ALL)
