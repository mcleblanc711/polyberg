"""Synthetic, offline tests for the saved-book entry comparison."""

import json
from decimal import Decimal

import pytest
from pydantic import ValidationError
from test_m1_003_depth import MID, NO, YES, client

from polyberg import cli
from polyberg.research.entry import EntryInputs, entry_study
from polyberg.research.models import DepthLevel
from polyberg.research.service import Request, dispatch
from polyberg.research.storage import Store
from polyberg.research.workspace import Workspace


@pytest.fixture
def study(tmp_path):
    api = client()
    api.clob.responses["90000110"].update(
        tick_size="0.01",
        bids=[
            {"price": "0.50", "size": "10"},
            {"price": "0.47", "size": "3.00000000000000000001"},
            {"price": "0.49", "size": "2.25"},
        ],
        asks=[{"price": "0.56", "size": "3"}, {"price": "0.54", "size": "2"}],
    )
    path = tmp_path / "study.sqlite3"
    with Store(path) as store:
        w = Workspace(store, api)
        w.follow("market:" + MID)
        sid = w.show(MID).snapshot.snapshot_id
        yield w, w.snapshot_depth(sid), path


def params(snapshot, **changes):
    return EntryInputs.model_validate(
        {
            "snapshot_id": snapshot.snapshot_id,
            "outcome_id": YES,
            "shares": "5",
            "fee_rate": "0.01",
            "bids": [".50", ".48", ".49", ".51", ".46"],
            "value": ".60",
            **changes,
        }
    )


def test_priority_fee_walk_and_conditional_value(study):
    w, snapshot, _ = study
    before = w.db.total_changes
    req = Request(operation="entry_study", entry=params(snapshot, if_filled=".54"))
    r = dispatch(w, req)
    assert before == w.db.total_changes
    assert r["wait_surplus"] == "0"
    assert r["ask_benchmark"] == {
        "status": "priced",
        "shares_covered": "5",
        "gross_for_covered": "2.76",
        "fees_for_covered": "0.01236",
        "full_cost": "2.77236",
        "all_in_vwap": "0.554472",
        "full_surplus": "0.22764",
    }
    low, gap, join, best, lead = r["passive_alternatives"]
    assert low["ahead_if_join_last"] == "15.25000000000000000001"
    assert gap["shares_bypassed_vs_previous"] == "3.00000000000000000001"
    assert gap["ahead_if_join_last"] == join["ahead_if_join_last"] == "12.25"
    assert join["strictly_above"] == "10" and join["at_price"] == "2.25"
    assert join["shares_bypassed_vs_previous"] == "0"
    assert join["extra_cost_vs_previous"] == "0.05"
    assert join["full_surplus_if_filled"] == "0.25"
    assert join["fill_fraction_to_tie"] == "0.91056"
    assert join["value_to_tie_at_full_fill"] == "0.535528"
    assert join["fill_multiplier_to_tie_previous"] == "1.2"
    assert best["ahead_if_join_last"] == "10"
    assert best["comparison"] == "full_fill_below_benchmark"
    assert best["fill_fraction_to_tie"] is None
    assert lead["ahead_if_join_last"] == "0"
    assert lead["shares_bypassed_vs_previous"] == "10"
    assert r["book_timestamp"] == snapshot.books[YES].book_timestamp


def test_no_extrapolation_and_exact_break_even(study):
    _, snapshot, _ = study
    r = entry_study(snapshot, params(snapshot, shares="5.000000000000000001"))
    b = r["ask_benchmark"]
    assert b["status"] == "insufficient_depth" and b["shares_covered"] == "5"
    assert b["full_cost"] is b["all_in_vwap"] is b["full_surplus"] is None
    assert all(row["fill_fraction_to_tie"] is None for row in r["passive_alternatives"])
    assert all(row["value_to_tie_at_full_fill"] is None for row in r["passive_alternatives"])
    r = entry_study(snapshot, params(snapshot, value="0.554472"))
    assert r["ask_benchmark"]["full_surplus"] == "0"
    assert r["passive_alternatives"][0]["comparison"] == "benchmark_no_better_than_waiting"
    assert r["passive_alternatives"][0]["fill_fraction_to_tie"] is None
    r = entry_study(snapshot, params(snapshot, if_filled="0.545528", bids=["0.5"]))
    assert r["passive_alternatives"][0]["fill_fraction_to_tie"] == "1"
    r = entry_study(snapshot, params(snapshot, if_filled="0.5", bids=["0.49", "0.5", "0.51"]))
    for row in r["passive_alternatives"][1:]:
        assert row["fill_multiplier_to_tie_previous"] is None


def test_all_levels_and_fractional_last_ask(study):
    _, snapshot, _ = study
    inputs = params(snapshot, shares="60", bids=[".712"], outcome_id=NO, fee_rate="0")
    book = snapshot.books[NO]
    book.asks = [DepthLevel(price=str(Decimal(i) / 1000), size="5.5") for i in range(720, 732)]
    b = entry_study(snapshot, inputs)["ask_benchmark"]
    assert b["status"] == "priced"
    assert Decimal(b["full_cost"]) == Decimal("5.5") * sum(
        Decimal(i) / 1000 for i in range(720, 730)
    ) + Decimal("3.65")


@pytest.mark.parametrize(
    "changes",
    [
        {"snapshot_id": 0},
        {"outcome_id": "missing"},
        {"shares": "0"},
        {"shares": "NaN"},
        {"bids": []},
        {"bids": [".490", "0.49"]},
        {"bids": ["0.491"]},
        {"bids": ["0.54"]},
        {"bids": ["0"]},
        {"bids": [".1"] * 51},
        {"fee_rate": "1.1"},
        {"value": "-1"},
        {"if_filled": "1.001"},
        {"fee_rate": None},
        {"value": True},
    ],
)
def test_invalid_inputs(study, changes):
    _, snapshot, _ = study
    with pytest.raises(ValueError):
        entry_study(snapshot, params(snapshot, **changes))


@pytest.mark.parametrize(
    "fault",
    ["missing", "identity", "warnings", "tick", "locked", "order", "duplicate", "off_tick"],
)
def test_unreliable_depth_is_refused(study, fault):
    _, snapshot, _ = study
    book = snapshot.books[YES]
    if fault == "missing":
        snapshot.books[YES] = None
    elif fault == "identity":
        book.asset_id = "wrong"
    elif fault == "warnings":
        book.warnings.append("Malformed bids level omitted")
    elif fault == "tick":
        book.tick_size = "oops"
    elif fault == "locked":
        book.asks[0].price = book.bids[0].price
    elif fault == "order":
        book.asks.reverse()
    elif fault == "duplicate":
        book.bids.append(book.bids[-1])
    else:
        book.asks[1].price = "0.561"
    with pytest.raises(ValueError):
        entry_study(snapshot, params(snapshot))


def test_cli_pinned_to_snapshot_and_refuses_missing_fees(study, monkeypatch, capsys):
    w, snapshot, path = study
    w.public.clob.fail.add("/book")
    w.refresh([MID])
    monkeypatch.setattr("polyberg.research.public.PublicClient.order_book", pytest.fail)
    args = [
        "research",
        "entry-study",
        str(snapshot.snapshot_id),
        YES,
        "--db",
        str(path),
        "--shares",
        "5",
        "--bid",
        ".48",
        "--bid",
        ".49",
        "--value",
        ".60",
        "--if-filled",
        ".54",
    ]
    assert cli.main(args + ["--fee-rate", ".01"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["snapshot_id"] == snapshot.snapshot_id
    assert result["passive_alternatives"][1]["fill_fraction_to_tie"] == "0.91056"
    with pytest.raises(SystemExit):
        cli.main(args)
    with pytest.raises(ValidationError):
        Request(operation="book", entry=params(snapshot))
    with pytest.raises(ValidationError):
        Request(operation="entry_study")
