"""M06: PortWatch observations imported from user-downloaded files, read against verified specs.

Fixtures are synthetic files laid out as PortWatch publishes them (see fixtures/portwatch). File A
is the first download; file B is a later one that revises 2026-12-01 for both tracked
chokepoints (Bab el-Mandeb 3 → 14, Hormuz 11 → 9).
"""

from __future__ import annotations

import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from test_research_hedging import FakePublic
from test_research_specs import manual, market, weekly_pair

from polyberg.cli import main
from polyberg.research import storage
from polyberg.research.observations import portwatch, readout
from polyberg.research.observations import store as obs
from polyberg.research.packets import freeze, render
from polyberg.research.public import PublicClient
from polyberg.research.service import Request, dispatch
from polyberg.research.storage import Store
from polyberg.research.workspace import Workspace

FIXTURES = Path(__file__).parent / "fixtures/portwatch"
A = (FIXTURES / "daily_chokepoints_a.csv").read_text(encoding="utf-8")
B = (FIXTURES / "daily_chokepoints_b.csv").read_text(encoding="utf-8")
BAB = portwatch.observable_key("bab_el_mandeb")
HORMUZ = portwatch.observable_key("hormuz")
TODAY = "2026-12-05"
HEADER = A.removeprefix("﻿").splitlines()[0]
GOOD_ROW = "2026-12-01,2026,12,1,chokepoint4,Bab el-Mandeb Strait,1,1,0,0,1,2,3,0,0,0,0,0,0,0,1"


@pytest.fixture
def fake():
    return FakePublic()


@pytest.fixture
def workspace(tmp_path, fake):
    with Store(tmp_path / "research.sqlite3") as store:
        fake.store = store
        yield Workspace(store, PublicClient(fake, fake, fake))


def op(w: Workspace, **request) -> dict:
    return dispatch(w, Request(**request))


def load(w: Workspace, content: str = A, name: str = "a.csv", **window) -> dict:
    return obs.import_file(w, content, name, today=TODAY, **window)


def total(w: Workspace, key: str, day: str) -> int:
    [row] = [r for r in obs.latest(w, key, day, day) if r["vessel_category"] == "total"]
    return row["value"]


# --- parsing ---------------------------------------------------------------------------


def test_both_date_forms_parse_to_the_same_rows_and_untracked_chokepoints_are_skipped():
    a = portwatch.parse(A, today=TODAY)
    b = portwatch.parse(B, today=TODAY)
    assert (a.rows_read, a.untracked, len(a.rows), a.latest) == (19, 2, 17, "2026-12-03")
    assert {(r.chokepoint, r.observation_date) for r in a.rows} == {
        (r.chokepoint, r.observation_date) for r in b.rows
    }
    [row] = [r for r in a.rows if (r.chokepoint, r.observation_date) == ("hormuz", "2026-12-01")]
    assert row.values == {"container": 4, "dry_bulk": 4, "general_cargo": 0, "roro": 0,
                          "tanker": 3, "cargo": 8, "total": 11}  # fmt: skip


@pytest.mark.parametrize(
    "rows, message",
    [
        ([GOOD_ROW.replace(",1,2,3,", ",1,2,-3,")], "Line 2: n_total must be a whole number"),
        ([GOOD_ROW.replace(",1,2,3,", ",1,2,3.5,")], "Line 2: n_total must be a whole number"),
        ([GOOD_ROW.replace(",1,2,3,", ",1,2,100001,")], "from 0 to 100000"),
        ([GOOD_ROW.replace("2026-12-01", "2026-02-30")], "Line 2: the date is not a calendar"),
        ([GOOD_ROW.replace("2026-12-01", "01/12/2026")], "Line 2: the date is not a calendar"),
        ([GOOD_ROW.replace("2026-12-01", "2027-01-01").replace("2026,12,1", "2027,1,1")],
         "Line 2: the date is after today"),
        ([GOOD_ROW.replace("2026,12,1", "2026,12,2")], "Line 2: day does not match the date"),
        ([GOOD_ROW + ",extra"], "Line 2: the row does not have one value per column"),
        ([GOOD_ROW, GOOD_ROW.replace(",1,2,3,", ",1,2,4,")],
         "Line 3: bab_el_mandeb 2026-12-01 appears twice with different values"),
    ],
)  # fmt: skip
def test_malformed_rows_reject_the_whole_file_with_a_fixed_message(workspace, rows, message):
    content = "\n".join([HEADER, *rows]) + "\n"
    with pytest.raises(portwatch.FileRejected, match=message):
        load(workspace, content)
    assert workspace.store.one("SELECT count(*) AS n FROM observation_imports")["n"] == 0
    assert workspace.store.one("SELECT count(*) AS n FROM observations")["n"] == 0


def test_a_file_without_portwatch_columns_is_refused_and_never_echoed(workspace):
    with pytest.raises(ValueError, match="it has no n_total column") as caught:
        load(workspace, "date,portname,secret_token\n2026-12-01,Suez Canal,abc123\n")
    assert "abc123" not in str(caught.value)
    with pytest.raises(ValueError, match="The file is empty"):
        load(workspace, "")


@pytest.mark.parametrize("fixture", ["chart_download.csv", "chart_download_quoted.csv"])
@pytest.mark.parametrize("name", ["arrivals-of-ships.csv", "oil.csv", "hormuz-oil.csv", None])
def test_a_chart_file_not_named_after_a_chokepoint_is_refused(workspace, fixture, name):
    # The chart CSV names no chokepoint inside it; only the file name may (M08). Polyberg never
    # infers one from the numbers, and says how to name the file.
    content = (FIXTURES / fixture).read_text(encoding="utf-8")
    with pytest.raises(portwatch.ChartDownload) as caught:
        if name is None:
            portwatch.parse(content, today=TODAY)
        else:
            load(workspace, content, name)
    message = str(caught.value)
    assert message == portwatch.CHART_DOWNLOAD
    assert "hormuz.csv" in message and "Daily Chokepoints Data" in message
    assert workspace.store.one("SELECT count(*) AS n FROM observation_imports")["n"] == 0


def test_the_capacity_chart_is_refused_whatever_its_name():
    # Same header as the transit-calls chart, tonnes in the cells.
    header = (
        "DateTime,Container,Dry Bulk,General Cargo,Roll-on/roll-off,Tanker,7-day Moving Average"
    )
    content = f"\ufeff{header}\n2026-11-20 00:00:00,148256,150913,12958,2898,29193,\n"
    with pytest.raises(portwatch.ChartDownload):
        portwatch.parse(content, today=TODAY, file_name="arrivals-of-ships.csv")
    with pytest.raises(portwatch.FileRejected, match="looks like the capacity chart"):
        portwatch.parse(content, today=TODAY, file_name="hormuz.csv")


def test_an_unnamed_chart_file_through_the_cli_prints_the_guidance(tmp_path, capsys):
    path = tmp_path / "arrivals-of-ships.csv"
    path.write_text((FIXTURES / "chart_download.csv").read_text(encoding="utf-8"), encoding="utf-8")
    assert main(["research", "observations-import", str(path), "--db", str(tmp_path / "c.db")]) != 0
    captured = capsys.readouterr()
    assert portwatch.CHART_DOWNLOAD in captured.out + captured.err


def test_a_labelled_table_with_extra_chart_like_columns_still_imports():
    # A file that has portname is the table, whatever else it carries.
    header = HEADER + ",DateTime,Container,Dry Bulk,General Cargo,Roll-on/roll-off,Tanker"
    row = GOOD_ROW + ",x,1,1,0,0,1"
    [parsed] = portwatch.parse("\n".join([header, row]), today=TODAY).rows
    assert parsed.chokepoint == "bab_el_mandeb" and parsed.values["total"] == 3


def test_an_identical_duplicate_row_is_read_once():
    parsed = portwatch.parse("\n".join([HEADER, GOOD_ROW, GOOD_ROW]), today=TODAY)
    assert (parsed.rows_read, len(parsed.rows)) == (2, 1)


def test_an_empty_count_is_missing_never_zero():
    row = GOOD_ROW.replace(",1,1,0,0,1,2,3,", ",1,1,0,0,,2,3,")
    [parsed] = portwatch.parse("\n".join([HEADER, row]), today=TODAY).rows
    assert "tanker" not in parsed.values and parsed.values["total"] == 3


# --- storage, schema 7 -----------------------------------------------------------------


def test_a_revision_keeps_both_vintages_and_the_latest_view_shows_the_new_value(
    workspace, monkeypatch
):
    monkeypatch.setattr(obs, "utcnow", lambda: "2026-12-04T09:00:00+00:00")
    first = load(workspace)["import"]
    assert (first["values_new"], first["values_unchanged"], first["rows_untracked"]) == (
        17 * 7, 0, 2,
    )  # fmt: skip
    monkeypatch.setattr(obs, "utcnow", lambda: "2026-12-05T09:00:00+00:00")
    second = load(workspace, B, "b.csv")["import"]
    # Bab 3 -> 14 changes container, dry bulk, tanker, cargo and total (5 values); Hormuz
    # 11 -> 9 keeps its 3 tankers (4 values). The zero categories are unchanged.
    assert second["values_new"] == 9 and second["values_unchanged"] == 17 * 7 - 9
    assert total(workspace, BAB, "2026-12-01") == 14
    assert total(workspace, HORMUZ, "2026-12-01") == 9
    vintages = [v for v in obs.vintages(workspace, BAB, "2026-12-01", "2026-12-01")
                if v["vessel_category"] == "total"]  # fmt: skip
    assert [(v["value"], v["first_seen_at"], v["vintages"]) for v in vintages] == [
        (3, "2026-12-04T09:00:00+00:00", 2),
        (14, "2026-12-05T09:00:00+00:00", 2),
    ]
    unchanged = [v for v in obs.vintages(workspace, BAB, "2026-11-30", "2026-11-30")
                 if v["vessel_category"] == "total"]  # fmt: skip
    assert [(v["value"], v["first_seen_at"]) for v in unchanged] == [
        (4, "2026-12-04T09:00:00+00:00")
    ]


def test_an_unchanged_import_writes_only_its_record(workspace):
    load(workspace)
    rows = workspace.store.one("SELECT count(*) AS n FROM observations")["n"]
    again = load(workspace, A, "a-again.csv")["import"]
    assert (again["values_new"], again["values_unchanged"]) == (0, 17 * 7)
    assert workspace.store.one("SELECT count(*) AS n FROM observations")["n"] == rows
    assert [i["file_name"] for i in obs.imports(workspace)] == ["a-again.csv", "a.csv"]


def test_observations_and_imports_are_immutable(workspace):
    load(workspace)
    for statement in (
        "UPDATE observations SET value=0",
        "DELETE FROM observations",
        "UPDATE observation_imports SET file_name='x'",
        "DELETE FROM observation_imports",
    ):
        with pytest.raises(sqlite3.IntegrityError, match="Immutable research record"):
            workspace.db.execute(statement)


def test_the_import_window_defaults_to_400_days_and_is_capped(workspace):
    record = load(workspace)["import"]
    assert (record["window_start"], record["window_end"]) == ("2025-10-30", "2026-12-03")
    narrow = load(workspace, B, "b.csv", start="2026-12-01", end="2026-12-03")["import"]
    assert narrow["rows_outside_window"] == 17 - 5
    with pytest.raises(ValueError, match="at most 400 days"):
        load(workspace, start="2025-01-01", end="2026-12-03")
    with pytest.raises(ValueError, match="must not be after"):
        load(workspace, start="2026-12-03", end="2026-12-01")


def test_a_real_date_after_today_is_refused(workspace):
    later = (date.today() + timedelta(days=30)).isoformat()
    row = GOOD_ROW.replace("2026-12-01", later).replace(
        "2026,12,1", f"{later[:4]},{int(later[5:7])},{int(later[8:])}"
    )
    with pytest.raises(ValueError, match="after today"):
        obs.import_file(workspace, "\n".join([HEADER, row]), "x.csv")


def test_version_six_database_upgrades_to_seven(tmp_path, monkeypatch):
    path = tmp_path / "v6.sqlite3"
    with monkeypatch.context() as patch:
        patch.setattr(storage, "MIGRATIONS", storage.MIGRATIONS[:6])
        Store(path).close()
    monkeypatch.setattr(storage, "MIGRATIONS", storage.MIGRATIONS[:7])
    with Store(path) as store:
        assert store.db.execute("PRAGMA user_version").fetchone()[0] == 7
        columns = {r["name"] for r in store.all("PRAGMA table_info(observations)")}
        assert columns == {"observation_id", "import_id", "observable_key", "observation_date",
                           "metric", "vessel_category", "value", "retrieved_at",
                           "first_seen_at", "source_url", "source_version"}  # fmt: skip


def test_a_failed_migration_seven_rolls_back_and_reopens(tmp_path, monkeypatch):
    path = tmp_path / "v6.sqlite3"
    with monkeypatch.context() as patch:
        patch.setattr(storage, "MIGRATIONS", storage.MIGRATIONS[:6])
        Store(path).close()
    with monkeypatch.context() as patch:
        broken = (7, storage.MIGRATIONS[6][1] + "\nCREATE TABLE broken (;")
        patch.setattr(storage, "MIGRATIONS", [*storage.MIGRATIONS[:6], broken])
        with pytest.raises(sqlite3.Error):
            Store(path)
    probe = sqlite3.connect(path)
    assert probe.execute("PRAGMA user_version").fetchone()[0] == 6
    assert not probe.execute("SELECT name FROM sqlite_master WHERE name='observations'").fetchall()
    probe.close()
    monkeypatch.setattr(storage, "MIGRATIONS", storage.MIGRATIONS[:7])
    with Store(path) as store:
        assert store.db.execute("PRAGMA user_version").fetchone()[0] == 7


# --- read-outs -------------------------------------------------------------------------


def test_weekly_sum_read_out_matches_hand_computed_values_and_settles_on_revision(workspace, fake):
    total_mid, peak_mid = weekly_pair(workspace, fake)  # SUM >= 22, MAX >= 4, 11-30..12-06
    load(workspace)
    card = op(workspace, operation="observations", market=total_mid)
    r = card["readout"]
    # 11-30: 4, 12-01: 3, 12-02: missing, 12-03: 5.
    assert r["categories"] == ["total"] and r["data_through"] == "2026-12-03"
    assert (r["value"], r["status"], r["missing_dates"]) == (12.0, "open", ["2026-12-02"])
    assert (r["days_total"], r["days_elapsed"], r["days_remaining"]) == (7, 4, 3)
    assert r["met_in_any_vintage"] is None and r["revised_dates"] == []
    assert [c["value"] for c in card["compared"]] == [4, 7, 7, 12]
    peak = op(workspace, operation="observations", market=peak_mid)["readout"]
    assert (peak["value"], peak["status"]) == (5.0, "met")  # already met on 12-03
    load(workspace, B, "b.csv")
    r = op(workspace, operation="observations", market=total_mid)["readout"]
    assert (r["value"], r["status"], r["revised_dates"]) == (23.0, "met", ["2026-12-01"])


def hormuz(w: Workspace, fake: FakePublic, mid: str, **fields) -> str:
    market(w, fake, mid, "950113", question="Will ships transit the Strait of Hormuz?")
    manual(w, mid, vessel_scope=portwatch_unstated(), **fields)
    return mid


def portwatch_unstated() -> str:
    from polyberg.research.specs.portwatch import UNSTATED_SCOPE

    return UNSTATED_SCOPE


def test_max_rolling_mean_read_out_matches_hand_computed_values(workspace, fake):
    mid = hormuz(workspace, fake, "960101", aggregation="MAX_ROLLING_MEAN", rolling_days=3,
                 window_start="2026-11-28", window_end="2026-12-03", threshold=10,
                 rounding="whole_number_half_up")  # fmt: skip
    load(workspace)
    card = op(workspace, operation="observations", market=mid)
    r = card["readout"]
    # 3-day means ending 11-28..12-03: 7, 8, 9, 10, 26/3, 22/3.
    means = [c["value"] for c in card["compared"]]
    assert means == pytest.approx([7, 8, 9, 10, 26 / 3, 22 / 3])
    assert (r["value"], r["compared_value"], r["status"], r["missing_dates"]) == (
        10.0, 10.0, "met", [],
    )  # fmt: skip
    assert (r["days_elapsed"], r["days_remaining"]) == (6, 0)


def test_rolling_mean_on_needs_the_whole_lookback(workspace, fake):
    mid = hormuz(workspace, fake, "960102", aggregation="ROLLING_MEAN_ON", rolling_days=7,
                 window_start="2026-12-02", window_end="2026-12-02", threshold=7)  # fmt: skip
    load(workspace)
    r = op(workspace, operation="observations", market=mid)["readout"]
    # The 7 days ending 12-02 start 11-26: 6+7+8+9+10+11+5 = 56, mean 8.
    assert (r["value"], r["status"], r["missing_dates"]) == (8.0, "met", [])


def test_sticky_spec_is_met_when_an_earlier_vintage_qualified(workspace, fake, monkeypatch):
    mid = hormuz(workspace, fake, "960103", aggregation="MAX", window_start="2026-11-26",
                 window_end="2026-12-03", threshold=11,
                 revision_policy="sticky_first_qualifying")  # fmt: skip
    monkeypatch.setattr(obs, "utcnow", lambda: "2026-12-04T09:00:00+00:00")
    load(workspace)
    monkeypatch.setattr(obs, "utcnow", lambda: "2026-12-05T09:00:00+00:00")
    load(workspace, B, "b.csv")  # 12-01 revised 11 -> 9; the latest maximum is 10
    r = op(workspace, operation="observations", market=mid)["readout"]
    assert (r["value"], r["latest_status"]) == (10.0, "not_met")
    assert (r["met_in_any_vintage"], r["first_met_at"], r["status"]) == (
        True, "2026-12-04T09:00:00+00:00", "met",
    )  # fmt: skip
    assert r["revised_dates"] == ["2026-12-01"]


def test_the_same_spec_under_final_published_follows_the_latest_values(workspace, fake):
    mid = hormuz(workspace, fake, "960104", aggregation="MAX", window_start="2026-11-26",
                 window_end="2026-12-03", threshold=11)  # fmt: skip
    load(workspace)
    load(workspace, B, "b.csv")
    r = op(workspace, operation="observations", market=mid)["readout"]
    assert (r["status"], r["met_in_any_vintage"]) == ("not_met", None)


@pytest.mark.parametrize(
    "scope, expected",
    [
        ("container, dry bulk, roll-on/roll-off, general cargo, tanker", ["total"]),
        ("cargo, tanker", ["total"]),
        ("tanker", ["tanker"]),
        ("container, tanker", ["container", "tanker"]),
        ("lng", "the vessel scope (lng) has no PortWatch category"),
        ("bulk", "the vessel scope (bulk) has no PortWatch category"),
        ("cargo, container", "the vessel scope counts cargo and a cargo type twice"),
    ],
)
def test_vessel_scopes_map_to_published_categories_or_decline(scope, expected):
    assert readout.categories(scope) == expected


def test_no_read_out_without_a_verified_spec_or_data(workspace, fake):
    market(workspace, fake, "960105", "950113", question="Will ships transit the Strait of Hormuz?")
    card = op(workspace, operation="observations", market="960105")
    assert card["reason"] == "the market has no measurement spec"
    proposed = op(workspace, operation="spec_propose", market="960105")["proposals"][0]
    if proposed["spec_id"]:
        card = op(workspace, operation="observations", market="960105")
        assert card["reason"] == "the spec is proposed, not verified"
    mid = hormuz(workspace, fake, "960106", aggregation="MAX", window_start="2026-11-26",
                 window_end="2026-12-03", threshold=11)  # fmt: skip
    card = op(workspace, operation="observations", market=mid)
    assert card["reason"] == "no observations are stored for this observable"


# --- packets, CLI, isolation ------------------------------------------------------------


def test_packet_v2_carries_observed_data_and_v1_does_not(workspace, fake, monkeypatch):
    total_mid, _ = weekly_pair(workspace, fake)
    monkeypatch.setattr(obs, "utcnow", lambda: "2026-12-04T09:00:00+00:00")
    load(workspace)
    at = "2026-12-05T12:00:00+00:00"
    v1 = freeze(workspace, market=total_mid, generated_at=at)
    before = freeze(workspace, market=total_mid, generated_at=at, context=True)
    assert "Observed data" not in render(v1)["shared.md"]
    [item] = before.packet.context.observed
    assert item.readout.value == 12 and [p.date for p in item.latest][0] == "2026-11-30"
    body = render(before)["shared.md"].split("## Observed data")[1].split("\n## ")[0]
    assert "Observed so far: 12 (compared as 12); status open" in body
    assert "Missing dates: 2026-12-02." in body
    assert "| 2026-12-01 | 3 | 2026-12-04T09:00:00+00:00 | 1 |" in body
    assert "not a forecast" in body
    load(workspace, B, "b.csv")
    after = freeze(workspace, market=total_mid, generated_at=at, context=True)
    assert after.packet_id != before.packet_id
    assert freeze(workspace, market=total_mid, generated_at=at).packet_id == v1.packet_id
    assert "| 2026-12-01 | 14 |" in render(after)["shared.md"]


def test_cli_imports_a_file_and_reads_series_and_vintages(tmp_path, capsys):
    db = tmp_path / "cli.sqlite3"
    paths = []
    for name, text in (("a.csv", A), ("b.csv", B)):
        path = tmp_path / name
        path.write_text(text, encoding="utf-8")
        paths.append(path)
    for path in paths:
        assert main(["research", "observations-import", str(path), "--db", str(db),
                     "--to", "2026-12-03"]) == 0  # fmt: skip
    capsys.readouterr()
    assert main(["research", "observations", "--observable", HORMUZ, "--db", str(db),
                 "--from", "2026-12-01", "--to", "2026-12-01"]) == 0  # fmt: skip
    import json

    result = json.loads(capsys.readouterr().out)
    assert {r["value"] for r in result["latest"] if r["vessel_category"] == "total"} == {9}
    assert [v["value"] for v in result["vintages"] if v["vessel_category"] == "total"] == [11, 9]


def test_rpc_import_and_account_isolation(workspace):
    with pytest.raises(ValueError):
        Request(operation="observations_import", content=A, file_name="a.csv", wallet="x")
    load(workspace)
    for table in ("observations", "observation_imports"):
        columns = {r["name"] for r in workspace.store.all(f"PRAGMA table_info({table})")}
        assert not columns & {"positions", "balance", "wallet", "address", "account"}


# --- round 1 review regressions ---------------------------------------------------------

MINIMAL = "date,year,month,day,portname,n_total\n"


@pytest.mark.parametrize(
    "content, message",
    [
        (MINIMAL + '2026-01-02,2026,1,2,Strait of Hormuz,"12\n',
         "Line 2: the row is not valid CSV"),
        (MINIMAL.replace("n_total", "n_total,N_Total")
         + "2026-01-02,2026,1,2,Strait of Hormuz,-99,13\n",
         "The header names the n_total column twice"),
        (MINIMAL + "2026-01-02,2026,1,2²,Strait of Hormuz,12\n",
         "Line 2: day does not match the date"),
        (MINIMAL + "2026-01-02,2026,1,2,Strait of Hormuz,١٢\n",
         "Line 2: n_total must be a whole number"),
        (MINIMAL + "٢٠٢٦-01-02,2026,1,2,Strait of Hormuz,12\n",
         "Line 2: the date is not a calendar date"),
    ],
)  # fmt: skip
def test_r1_strict_csv_rejects_truncated_ambiguous_and_non_ascii_input(workspace, content, message):
    with pytest.raises(portwatch.FileRejected, match=message) as caught:
        load(workspace, content)
    assert "²" not in str(caught.value) and "١" not in str(caught.value)
    assert workspace.store.one("SELECT count(*) AS n FROM observation_imports")["n"] == 0


def test_r1_a_file_with_only_the_required_columns_imports(workspace):
    record = load(workspace, "date,portname,n_total\n2026-01-02,Strait of Hormuz,12\n")["import"]
    assert record["values_new"] == 1
    assert total(workspace, HORMUZ, "2026-01-02") == 12


def test_r1_a_reverted_count_keeps_when_it_was_first_seen(workspace, monkeypatch):
    for day, count in (("03", 12), ("04", 9), ("05", 12)):
        monkeypatch.setattr(obs, "utcnow", lambda day=day: f"2026-01-{day}T09:00:00+00:00")
        load(workspace, MINIMAL + f"2026-01-02,2026,1,2,Strait of Hormuz,{count}\n")
    rows = workspace.store.all(
        "SELECT value, first_seen_at, retrieved_at FROM observations ORDER BY observation_id"
    )
    assert [(r["value"], r["first_seen_at"][:10], r["retrieved_at"][:10]) for r in rows] == [
        (12, "2026-01-03", "2026-01-03"),
        (9, "2026-01-04", "2026-01-04"),
        (12, "2026-01-03", "2026-01-05"),
    ]
    assert total(workspace, HORMUZ, "2026-01-02") == 12


def test_r1_a_mean_spec_with_a_rounding_the_read_out_does_not_apply_declines(workspace, fake):
    mid = hormuz(workspace, fake, "960107", aggregation="MAX_ROLLING_MEAN", rolling_days=2,
                 window_start="2026-01-02", window_end="2026-01-03", threshold=12,
                 rounding="ceil")  # fmt: skip
    rows = "".join(
        f"2026-01-0{d},2026,1,{d},Strait of Hormuz,{n}\n" for d, n in ((1, 11), (2, 12), (3, 11))
    )
    load(workspace, MINIMAL + rows)
    card = op(workspace, operation="observations", market=mid)
    assert card["readout"] is None
    assert card["reason"] == "the read-out does not apply the spec's rounding (ceil)"
    half_up = hormuz(workspace, fake, "960108", aggregation="MAX_ROLLING_MEAN", rolling_days=2,
                     window_start="2026-01-02", window_end="2026-01-03", threshold=12,
                     rounding="whole_number_half_up")  # fmt: skip
    r = op(workspace, operation="observations", market=half_up)["readout"]
    assert (r["value"], r["compared_value"], r["status"]) == (11.5, 12.0, "met")


def test_r1_pre_m06_v2_snapshots_keep_their_bytes_render_and_verify(workspace, fake, tmp_path):
    """A v2 packet frozen by M05 has no context.observed; it must load, render and verify."""
    import json

    from polyberg.research.models import canonical, digest
    from polyberg.research.packets import export_packet, load_frozen, verify_export

    total_mid, _ = weekly_pair(workspace, fake)
    frozen = freeze(workspace, market=total_mid, generated_at="2026-12-05T12:00:00+00:00",
                    context=True)  # fmt: skip
    data = json.loads(canonical(frozen.packet))
    del data["context"]["observed"]
    old = canonical(data)  # the bytes M05's model wrote: same fields, without observed
    sha = digest(old)
    workspace.db.execute(
        "INSERT INTO packet_snapshots VALUES (?,?,?,?)",
        (sha, sha, old, "2026-12-05T12:00:00+00:00"),
    )
    loaded = load_frozen(workspace, sha)
    assert canonical(loaded.packet) == old and loaded.packet.context.observed is None
    files = render(loaded)
    assert "## Observed data" not in files["shared.md"] and files["canonical.json"] == old
    exported = export_packet(workspace, loaded, tmp_path)
    verify_export(Path(exported["directory"]))
    assert "## Observed data" in render(frozen)["shared.md"]  # new packets carry the section


def test_r1_python_rpc_accepts_a_file_only_on_imports():
    with pytest.raises(ValueError, match="only by observations_import"):
        Request(operation="init", content="x", file_name="a.csv")
    with pytest.raises(ValueError, match="only by observations_import"):
        Request(operation="observations", market="1", file_name="a.csv")


# --- round 2 review regression -----------------------------------------------------------


def test_r2_a_bare_quote_in_an_unquoted_field_rejects_the_whole_file(workspace):
    content = (
        'date,portname,n_total\n2026-01-02,Strait of Hormuz,12\n2026-01-03,Strait of Hormuz",9\n'
    )
    with pytest.raises(portwatch.FileRejected, match="^Line 3: the row is not valid CSV$"):
        op(workspace, operation="observations_import", file_name="daily.csv", content=content)
    for table in ("observation_imports", "observations"):
        assert workspace.store.one(f"SELECT count(*) AS n FROM {table}")["n"] == 0


@pytest.mark.parametrize(
    "row",
    ['2026-01-02,Strait "of" Hormuz,12', '2026-01-02,"Strait of Hormuz"x,12', '2026-01-02,"12'],
)
def test_r2_quotes_outside_rfc_4180_are_refused(row):
    with pytest.raises(portwatch.FileRejected, match="^Line 2: the row is not valid CSV$"):
        portwatch.parse(f"date,portname,n_total\n{row}\n", today=TODAY)


def test_r2_valid_quoting_still_parses():
    text = (
        "date,portname,n_total\r\n"
        '2026-01-02,"Strait of Hormuz",12\r\n'
        '2026-01-03,"Suez ""Canal""",4\r\n'
        '"2026-01-04","Suez Canal","5"\r\n'
    )
    parsed = portwatch.parse(text, today=TODAY)
    assert [(r.chokepoint, r.values["total"]) for r in parsed.rows] == [("hormuz", 12), ("suez", 5)]
    assert parsed.untracked == 1  # 'Suez "Canal"' is a name, not the Suez Canal


def test_the_gui_names_exactly_the_tracked_chokepoints():
    # The GUI's download hint lists the chokepoints by PortWatch name; keep it in step.
    panel = Path(__file__).parents[1] / "gui/src/renderer/src/research/ObservedPanel.tsx"
    line = next(
        x for x in panel.read_text(encoding="utf-8").splitlines() if "TRACKED_CHOKEPOINTS =" in x
    )
    names = line.split("[", 1)[1].rsplit("]", 1)[0]
    keys = [portwatch.chokepoint(n.strip().strip("'")) for n in names.split(",")]
    assert sorted(keys) == sorted(portwatch.CHOKEPOINTS)


def test_r1_the_gui_test_pins_the_whole_chart_refusal():
    # The renderer test asserts the message verbatim; keep it identical to the parser's.
    test = Path(__file__).parents[1] / "gui/src/renderer/src/research/observed.test.tsx"
    assert f"const message = '{portwatch.CHART_DOWNLOAD}'" in test.read_text(encoding="utf-8")


def test_r1_an_all_untracked_file_is_refused_even_with_an_explicit_window(workspace):
    gibraltar = GOOD_ROW.replace("Bab el-Mandeb Strait", "Strait of Gibraltar")
    content = "\n".join([HEADER, gibraltar]) + "\n"
    for window in ({}, {"end": "2026-12-03"}, {"start": "2026-12-01", "end": "2026-12-03"}):
        with pytest.raises(ValueError, match="The file has no rows for a tracked chokepoint"):
            load(workspace, content, **window)
    assert workspace.store.one("SELECT count(*) AS n FROM observation_imports")["n"] == 0


# --- M08: chart downloads named after their chokepoint ----------------------------------

CHART_HEADER = (
    "DateTime,Container,Dry Bulk,General Cargo,Roll-on/roll-off,Tanker,7-day Moving Average"
)


def chart(counts: dict[str, tuple], *, off: dict[str, float] | None = None) -> str:
    """A synthetic chart file: date -> five type counts ("" for a missing cell), with the 7-day
    mean of the summed types written as PortWatch writes it (blank until a full week)."""
    totals = {d: sum(c) for d, c in counts.items() if "" not in c}
    lines = ["﻿" + CHART_HEADER]
    for day, cells in sorted(counts.items()):
        week = [
            totals.get((date.fromisoformat(day) - timedelta(days=i)).isoformat()) for i in range(7)
        ]
        mean = "" if None in week else repr(sum(week) / 7 + (off or {}).get(day, 0))
        lines.append(",".join([f"{day} 00:00:00", *(str(c) for c in cells), mean]))
    return "\n".join(lines) + "\n"


def days(first: str, n: int) -> list[str]:
    return [(date.fromisoformat(first) + timedelta(days=i)).isoformat() for i in range(n)]


WEEKS = {d: (i % 3, 1, i % 2, 0, 2 + i % 4) for i, d in enumerate(days("2026-11-20", 14))}


@pytest.mark.parametrize(
    "name, key",
    [("hormuz.csv", "hormuz"), ("bab-el-mandeb.csv", "bab_el_mandeb"),
     ("babElMandeb.csv", "bab_el_mandeb"), ("Strait_of_Hormuz.csv", "hormuz"),
     ("hormuz (1).csv", "hormuz"), ("SUEZ.CSV", "suez"), ("Malacca Strait.csv", "malacca"),
     ("panama_canal.csv", "panama")],
)  # fmt: skip
@pytest.mark.parametrize("fixture", ["chart_download.csv", "chart_download_quoted.csv"])
def test_a_chart_file_named_after_its_chokepoint_imports_as_that_chokepoint(
    workspace, name, key, fixture
):
    content = (FIXTURES / fixture).read_text(encoding="utf-8")
    result = load(workspace, content, name)
    record = result["import"]
    assert result["chokepoint"] == key
    assert result["observable_keys"] == [portwatch.observable_key(key)]
    assert record["source"] == portwatch.CHART_SOURCE and record["rows_untracked"] == 0
    # 2026-11-20 in chart_download.csv: 4,6,0,1,4 -> cargo 11, total 15.
    rows = obs.latest(workspace, portwatch.observable_key(key), "2026-11-20", "2026-11-20")
    first = {r["vessel_category"]: r["value"] for r in rows}
    if fixture == "chart_download.csv":
        assert first == {"container": 4, "dry_bulk": 6, "general_cargo": 0, "roro": 1,
                         "tanker": 4, "cargo": 11, "total": 15}  # fmt: skip


def test_a_table_import_records_its_published_source_and_no_chokepoint(workspace):
    result = load(workspace)
    assert result["chokepoint"] is None
    assert result["import"]["source"] == portwatch.SOURCE


def test_derived_values_are_sums_and_a_missing_cell_derives_nothing():
    counts = dict(WEEKS)
    counts["2026-11-25"] = (1, "", 0, 0, 2)
    parsed = portwatch.parse(chart(counts), today=TODAY, file_name="hormuz.csv")
    by_day = {r.observation_date: r.values for r in parsed.rows}
    assert by_day["2026-11-25"] == {"container": 1, "general_cargo": 0, "roro": 0, "tanker": 2}
    for day, (c, d, g, r, t) in WEEKS.items():
        if day != "2026-11-25":
            assert (
                by_day[day]["cargo"] == c + d + g + r and by_day[day]["total"] == c + d + g + r + t
            )
    assert (parsed.rows_read, parsed.untracked, parsed.latest) == (14, 0, "2026-12-03")


def test_a_moving_average_that_disagrees_with_the_counts_refuses_the_file_by_line(workspace):
    content = chart(WEEKS, off={"2026-11-28": 0.01})  # the 9th data row: line 10
    with pytest.raises(portwatch.FileRejected, match="^Line 10: the 7-day moving average does not"):
        load(workspace, content, "hormuz.csv")
    assert workspace.store.one("SELECT count(*) AS n FROM observation_imports")["n"] == 0
    # A difference inside the float noise of PortWatch's own output is the same number.
    load(workspace, chart(WEEKS, off={"2026-11-28": 1e-9}), "hormuz.csv")


def test_a_chart_without_its_moving_average_or_with_a_bad_one_is_refused():
    no_mean = "\n".join(line.rsplit(",", 1)[0] for line in chart(WEEKS).splitlines())
    with pytest.raises(portwatch.FileRejected, match="no 7-day moving average column"):
        portwatch.parse(no_mean, today=TODAY, file_name="hormuz.csv")
    bad = chart(WEEKS).replace(
        "\n2026-11-20 00:00:00,0,1,0,0,2,\n", "\n2026-11-20 00:00:00,0,1,0,0,2,1e3\n"
    )
    with pytest.raises(
        portwatch.FileRejected, match="Line 2: the 7-day moving average is not a number"
    ):
        portwatch.parse(bad, today=TODAY, file_name="hormuz.csv")


def test_a_chart_after_a_table_writes_vintages_only_where_counts_differ(workspace):
    load(workspace)  # file A: Hormuz 12-01 container 4, dry bulk 4, tanker 3 (total 11)
    table = {r.observation_date: r.values for r in portwatch.parse(A, today=TODAY).rows
             if r.chokepoint == "hormuz"}  # fmt: skip
    types = ("container", "dry_bulk", "general_cargo", "roro", "tanker")
    same = {d: tuple(v[t] for t in types) for d, v in table.items()}
    again = load(workspace, chart(same), "hormuz.csv")["import"]
    assert again["values_new"] == 0 and again["values_unchanged"] == 7 * len(same)
    changed = {**same, "2026-12-01": (4, 4, 0, 0, 5)}  # tanker 3 -> 5, so cargo stays 8
    revised = load(workspace, chart(changed), "hormuz.csv")["import"]
    assert revised["values_new"] == 2  # tanker and total
    assert total(workspace, HORMUZ, "2026-12-01") == 13
    history = [v["value"] for v in obs.vintages(workspace, HORMUZ, "2026-12-01", "2026-12-01")
               if v["vessel_category"] == "total"]  # fmt: skip
    assert history == [11, 13]


def test_a_verified_spec_reads_out_from_a_chart_only_import(workspace, fake):
    total_mid, peak_mid = weekly_pair(workspace, fake)  # Bab el-Mandeb SUM >= 22, MAX >= 4
    counts = {d: (1, 1, 0, 0, 1) for d in days("2026-11-24", 10)}  # total 3 a day to 12-03
    load(workspace, chart(counts), "babElMandeb.csv")
    r = op(workspace, operation="observations", market=total_mid)["readout"]
    assert r["categories"] == ["total"] and r["data_through"] == "2026-12-03"
    assert (r["value"], r["status"], r["missing_dates"]) == (12.0, "open", [])
    peak = op(workspace, operation="observations", market=peak_mid)["readout"]
    assert (peak["value"], peak["status"]) == (3.0, "open")


def test_the_cli_imports_several_files_and_fails_if_any_was_refused(tmp_path, capsys):
    import json

    good = tmp_path / "hormuz.csv"
    good.write_text(chart(WEEKS), encoding="utf-8")
    second = tmp_path / "babElMandeb.csv"
    second.write_text(chart(WEEKS), encoding="utf-8")
    unnamed = tmp_path / "arrivals-of-ships.csv"
    unnamed.write_text(chart(WEEKS), encoding="utf-8")
    db = str(tmp_path / "c.db")
    assert main(["research", "observations-import", str(good), str(second), "--db", db]) == 0
    files = json.loads(capsys.readouterr().out)["files"]
    assert [(f["file_name"], f["result"]["chokepoint"]) for f in files] == [
        ("hormuz.csv", "hormuz"), ("babElMandeb.csv", "bab_el_mandeb")]  # fmt: skip
    assert main(["research", "observations-import", str(unnamed), str(good), "--db", db]) == 1
    captured = capsys.readouterr()
    files = json.loads(captured.out)["files"]
    assert files[0] == {"file_name": "arrivals-of-ships.csv", "error": portwatch.CHART_DOWNLOAD}
    assert files[1]["result"]["import"]["values_new"] == 0  # the good file still imported
    assert "refused" in captured.err


def test_the_gui_lists_the_same_chart_file_names_as_the_parser():
    panel = Path(__file__).parents[1] / "gui/src/renderer/src/research/ObservedPanel.tsx"
    line = next(
        x for x in panel.read_text(encoding="utf-8").splitlines() if "CHART_FILE_NAMES =" in x
    )
    names = [n.strip().strip("'") for n in line.split("[", 1)[1].rsplit("]", 1)[0].split(",")]
    assert tuple(names) == portwatch.CHART_FILE_NAMES
    assert [portwatch.chart_chokepoint(f"{n}.csv") for n in names] == list(portwatch.CHOKEPOINTS)


# --- M08 round 1 findings ----------------------------------------------------------------

WEEK = [f"{date(2026, 11, 20) + timedelta(i)} 00:00:00,1,1,1,1,1," for i in range(7)]


def count(w: Workspace, table: str) -> int:
    return w.store.one(f"SELECT count(*) AS n FROM {table}")["n"]


def test_r1_a_duplicate_row_cannot_carry_a_wrong_moving_average_past_the_check(workspace):
    content = "\n".join([CHART_HEADER, *WEEK[:-1], WEEK[-1] + "5", WEEK[-1] + "5.01"])
    with pytest.raises(portwatch.FileRejected, match="^Line 9: the 7-day moving average"):
        load(workspace, content, "hormuz.csv")
    assert (count(workspace, "observation_imports"), count(workspace, "observations")) == (0, 0)


@pytest.mark.parametrize("mean", ["5.000001", "4.999999", "5.0000010000"])
def test_r1_a_moving_average_exactly_at_the_tolerance_is_accepted(mean):
    content = "\n".join([CHART_HEADER, *WEEK[:-1], WEEK[-1] + mean])
    assert len(portwatch.parse(content, today=TODAY, file_name="hormuz.csv").rows) == 7
    over = "\n".join([CHART_HEADER, *WEEK[:-1], WEEK[-1] + "5.0000011"])
    with pytest.raises(portwatch.FileRejected, match="^Line 8: the 7-day moving average"):
        portwatch.parse(over, today=TODAY, file_name="hormuz.csv")


@pytest.mark.parametrize(
    "cell", ["5001", "0000005001", "999999999", "1000000000", "0" * 40 + "9" * 40]
)
def test_r1_any_digit_only_cell_above_the_cap_gets_the_capacity_message(cell):
    content = "\n".join([CHART_HEADER, f"2026-11-20 00:00:00,{cell},1,1,1,1,"])
    with pytest.raises(portwatch.FileRejected, match="^Line 2: the counts are too large"):
        portwatch.parse(content, today=TODAY, file_name="hormuz.csv")


def test_r1_a_missing_moving_average_column_names_the_header_line():
    content = "\n".join([CHART_HEADER.rsplit(",", 1)[0], WEEK[0][:-1]])
    with pytest.raises(portwatch.FileRejected, match="^Line 1: the chart file has no 7-day"):
        portwatch.parse(content, today=TODAY, file_name="hormuz.csv")


@pytest.mark.parametrize(
    "name", ["Straİt_of_Hormuz.csv", "HORMUZK.csv", "hormuzſ.csv", "ｈｏｒｍｕｚ.csv"]
)
def test_r1_only_ascii_letters_of_the_name_count(name):
    # A non-ASCII letter is a word Polyberg cannot read, even one whose lower or upper case is
    # ASCII (İ, the Kelvin sign, long s) or a full-width copy of the name.
    assert portwatch.chart_chokepoint(name) is None
    assert portwatch.chart_chokepoint("Strait_of_Hormuz.csv") == "hormuz"
    assert portwatch.chart_chokepoint("hormuz-нефть.csv") is None


def test_r1_the_moving_average_check_survives_the_first_calendar_week():
    rows = [f"0001-01-0{i} 00:00:00,1,1,1,1,1,{'5' if i == 1 else ''}" for i in range(1, 3)]
    parsed = portwatch.parse("\n".join([CHART_HEADER, *rows]), today=TODAY, file_name="hormuz.csv")
    assert len(parsed.rows) == 2


def test_r1_a_database_error_on_one_file_is_reported_and_the_batch_goes_on(
    tmp_path, capsys, monkeypatch
):
    import json

    from polyberg.research.observations import store as obs_store

    paths = []
    for name in ("hormuz.csv", "suez.csv", "panama.csv"):
        (path := tmp_path / name).write_text(chart(WEEKS), encoding="utf-8")
        paths.append(str(path))
    real = obs_store.import_file

    def flaky(workspace, content, file_name, **kwargs):
        if file_name == "suez.csv":
            raise sqlite3.OperationalError("database is locked")
        return real(workspace, content, file_name, **kwargs)

    monkeypatch.setattr(obs_store, "import_file", flaky)
    db = str(tmp_path / "c.db")
    assert main(["research", "observations-import", *paths, "--db", db]) == 1
    files = json.loads(capsys.readouterr().out)["files"]
    assert [f.get("error") for f in files] == [None, "Research database operation failed", None]
    with Store(db) as store:
        names = [r["file_name"] for r in store.all("SELECT file_name FROM observation_imports")]
    assert names == ["hormuz.csv", "panama.csv"]


def test_r1_single_file_table_output_is_unchanged_and_a_chart_names_its_chokepoint(
    tmp_path, capsys
):
    import json

    table = tmp_path / "daily.csv"
    table.write_text(A, encoding="utf-8")
    assert (
        main(["research", "observations-import", str(table), "--db", str(tmp_path / "t.db")]) == 0
    )
    assert set(json.loads(capsys.readouterr().out)) == {"import", "observable_keys"}
    hormuz_file = tmp_path / "hormuz.csv"
    hormuz_file.write_text(chart(WEEKS), encoding="utf-8")
    assert (
        main(["research", "observations-import", str(hormuz_file), "--db", str(tmp_path / "h.db")])
        == 0
    )
    assert json.loads(capsys.readouterr().out)["chokepoint"] == "hormuz"


# --- M08 round 2 findings ----------------------------------------------------------------


def test_r2_a_year_one_chart_imports_and_the_batch_reports_every_file(tmp_path, capsys):
    import json

    early = "\n".join([CHART_HEADER, "0001-01-01 00:00:00,1,1,1,1,1,5"]) + "\n"
    later = "\n".join([CHART_HEADER, "2025-01-01 00:00:00,1,1,1,1,1,"]) + "\n"
    paths = []
    for name, text in (("suez.csv", later), ("hormuz.csv", early), ("panama.csv", later)):
        (path := tmp_path / name).write_text(text, encoding="utf-8")
        paths.append(str(path))
    db = str(tmp_path / "c.db")
    assert main(["research", "observations-import", *paths, "--db", db]) == 0
    files = json.loads(capsys.readouterr().out)["files"]
    assert [f["file_name"] for f in files] == ["suez.csv", "hormuz.csv", "panama.csv"]
    hormuz_import = files[1]["result"]["import"]
    assert (hormuz_import["window_start"], hormuz_import["window_end"]) == (
        "0001-01-01",
        "0001-01-01",
    )


def test_r2_windows_clamp_at_the_start_of_the_calendar(workspace):
    assert obs.window(None, "0001-01-05", None) == ("0001-01-01", "0001-01-05")
    load(workspace, "\n".join([CHART_HEADER, "0001-01-01 00:00:00,1,1,1,1,1,"]), "hormuz.csv")
    view = obs.observable(workspace, HORMUZ, None, None)
    assert (view["window_start"], view["window_end"]) == ("0001-01-01", "0001-01-01")
    assert [r["value"] for r in view["latest"] if r["vessel_category"] == "total"] == [5]


# --- M08 round 3 findings ----------------------------------------------------------------


@pytest.mark.parametrize(
    "name", ["Suez\\hormuz.csv", "Suez/hormuz.csv", "C:\\Users\\x\\hormuz.csv"]
)
def test_r3_a_chart_name_is_read_whole_never_cut_at_a_separator(workspace, name):
    # On Linux "Suez\hormuz.csv" is one file name; a chart must not lose "Suez" and import as
    # Hormuz. A name with a separator is refused whole.
    content = (FIXTURES / "chart_download.csv").read_text(encoding="utf-8")
    assert portwatch.chart_chokepoint(name) is None
    with pytest.raises(portwatch.ChartDownload):
        load(workspace, content, name)
    assert (count(workspace, "observation_imports"), count(workspace, "observations")) == (0, 0)


@pytest.mark.skipif(
    sys.platform == "win32", reason="a backslash is a path separator on Windows, not a name"
)
def test_r3_a_backslash_chart_name_through_the_cli_is_refused(tmp_path, capsys):
    path = tmp_path / "Suez\\hormuz.csv"
    path.write_text((FIXTURES / "chart_download.csv").read_text(encoding="utf-8"), encoding="utf-8")
    db = tmp_path / "c.db"
    assert main(["research", "observations-import", str(path), "--db", str(db)]) == 1
    assert portwatch.CHART_DOWNLOAD in capsys.readouterr().err
    with Store(db) as store:
        assert store.one("SELECT count(*) AS n FROM observations")["n"] == 0


def test_r3_a_verified_hormuz_spec_reads_out_from_the_chart_fixture_alone(workspace, fake):
    # chart_download.csv totals 11-20..11-26: 15, 6, 16, 10, 20, 9, 17 (mean 93/7).
    # The maximum through 11-30 is 20.
    rolling = hormuz(workspace, fake, "960301", aggregation="ROLLING_MEAN_ON", rolling_days=7,
                     window_start="2026-11-26", window_end="2026-11-26", threshold=13)  # fmt: skip
    peak = hormuz(workspace, fake, "960302", aggregation="MAX", window_start="2026-11-20",
                  window_end="2026-11-30", threshold=21)  # fmt: skip
    load(workspace, (FIXTURES / "chart_download.csv").read_text(encoding="utf-8"), "hormuz.csv")
    r = op(workspace, operation="observations", market=rolling)["readout"]
    assert r["categories"] == ["total"] and r["missing_dates"] == []
    assert (r["value"], r["status"]) == (pytest.approx(93 / 7), "met")
    p = op(workspace, operation="observations", market=peak)["readout"]
    assert (p["value"], p["status"], p["data_through"]) == (20.0, "not_met", "2026-11-30")


@pytest.mark.parametrize("layout", ["chart", "table"])
def test_r3_an_oversized_field_is_refused_by_line_and_size(workspace, layout):
    huge = "0" * 131_073 + "1"
    if layout == "chart":
        content, name = (
            "\n".join([CHART_HEADER, WEEK[0], f"2026-11-21 00:00:00,{huge},1,1,1,1,"]),
            "hormuz.csv",
        )
    else:
        content, name = (
            "\n".join([HEADER, GOOD_ROW, GOOD_ROW.replace(",1,2,3,", f",1,2,{huge},")]),
            "t.csv",
        )
    with pytest.raises(
        portwatch.FileRejected, match="^Line 3: a value is longer than 131072 characters"
    ):
        load(workspace, content, name)
    assert (count(workspace, "observation_imports"), count(workspace, "observations")) == (0, 0)
