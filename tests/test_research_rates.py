# ruff: noqa: E501  (the parser table keeps each invented question on one line)
"""Rate-meetings board (RATES-01): bucket parsing and the read-only board.

Questions are invented, in the sentence shapes Polymarket uses for each bank.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from test_research import FakeHttp, raw_market

from polyberg.cli import main
from polyberg.research.models import Discovery
from polyberg.research.public import PublicClient, normalize_event
from polyberg.research.rates import bank_of, parse_rate_bucket, parse_since, rate_board
from polyberg.research.service import Request, dispatch
from polyberg.research.storage import Store
from polyberg.research.workspace import Workspace


@pytest.mark.parametrize(
    ("question", "bank", "key"),
    [
        ("Will the Bank of Canada increase the target for the overnight rate by 25 bps at the "
         "June interest rate announcement?", "boc", "up25"),
        ("Will the Bank of Canada decrease the target for the overnight rate by 50+ bps at the "
         "June interest rate announcement?", "boc", "down50"),
        ("Will the Bank of Canada make no change to the target for the overnight rate at the "
         "June interest rate announcement?", "boc", "hold"),
        ("Will the Fed decrease interest rates by 25 bps after the June 2031 meeting?", "fed", "down25"),
        ("Will the Fed increase interest rates by 50+ bps after the June 2031 meeting?", "fed", "up50"),
        ("Will there be no change in Fed interest rates after the June 2031 meeting?", "fed", "hold"),
        ("Will the ECB announce a 25 bps increase at the June 2031 meeting?", "ecb", "up25"),
        ("Will the ECB announce no change at the June 2031 meeting?", "ecb", "hold"),
        ("Will the ECB decrease the deposit facility rate by 50+ bps at the June meeting?", "ecb", "down50"),
        ("Bank of England increases interest rates by 50+ bps after June 2031 meeting?", "boe", "up50"),
        ("No change in Bank of England’s interest rates after June 2031 meeting?", "boe", "hold"),
        ("Will the Bank of England decrease the Bank Rate by 25 bps at the June meeting?", "boe", "down25"),
    ],
)  # fmt: skip
def test_each_bank_wording_parses_to_one_bucket(question, bank, key):
    parsed = parse_rate_bucket(question)
    assert parsed is not None and (parsed.bank, parsed.key) == (bank, key)


def test_open_ended_buckets_have_one_bound():
    up = parse_rate_bucket("Will the Fed increase interest rates by 50+ bps after the X meeting?")
    down = parse_rate_bucket("Will the Fed decrease interest rates by 50+ bps after the X meeting?")
    assert (up.change_low_bps, up.change_high_bps, up.label) == (50, None, "+50+")
    assert (down.change_low_bps, down.change_high_bps, down.label) == (None, -50, "−50+")


@pytest.mark.parametrize(
    "question",
    [
        "Will the Fed hike-pause-cut in the next three decisions (Jun-Jul-Sep)?",
        "Will 2 Fed rate cuts happen in 2031?",
        "Will no Fed rate cuts happen in 2031?",
        "Will the Fed increase interest rates by 75 bps after the June 2031 meeting?",
        "Will the Fed increase interest rates by 50 bps after the June 2031 meeting?",
        "Will the Fed increase or decrease interest rates by 25 bps after the June meeting?",
        "Will there be no change in Fed interest rates, or a 25 bps cut, in June?",
        "Will the Fed and the ECB both increase rates by 25 bps in June?",
        "Will the Strait of Hormuz see 25 bps of anything?",
        "Will the price of gold increase by 25 bps?",
    ],
)
def test_questions_that_are_not_one_bucket_are_not_guessed(question):
    assert parse_rate_bucket(question) is None


def test_bank_of_names_exactly_one_bank():
    assert bank_of("Fed decisions June 2031 to September 2031?") == "fed"
    assert bank_of("Bank of Canada Decision in June?") == "boc"
    assert bank_of("Fed vs ECB divergence") is None
    assert bank_of("Federal budget passes?") is None


def test_since_must_be_a_time():
    assert parse_since(None) is None
    assert parse_since("2031-06-01T12:00:00Z") == datetime(2031, 6, 1, 12, tzinfo=UTC)
    assert parse_since("2031-06-01T12:00") == datetime(2031, 6, 1, 12, tzinfo=UTC)
    with pytest.raises(ValueError, match="ISO 8601"):
        parse_since("an hour ago")


BOC = "Will the Bank of Canada {verb} the target for the overnight rate{size} at the {month} interest rate announcement?"
SHAPES = [
    ("decrease", " by 50+ bps"), ("decrease", " by 25 bps"), ("make no change to", ""),
    ("increase", " by 25 bps"), ("increase", " by 50+ bps"),
]  # fmt: skip


def boc_event(event_id, month, prices, end, *, closed=False, base=0):
    markets = [
        raw_market(
            str(base + i),
            question=BOC.format(verb=verb, size=size, month=month),
            outcomes='["Yes", "No"]',
            clobTokenIds=f'["{base + i}10", "{base + i}11"]',
            outcomePrices=json.dumps([str(p), str(round(1 - p, 4))]),
            endDate=end,
            closed=closed,
        )
        for i, ((verb, size), p) in enumerate(zip(SHAPES, prices, strict=True))
    ]
    return {"id": event_id, "slug": f"boc-{month}", "title": f"Bank of Canada Decision in {month}?",
            "markets": markets}  # fmt: skip


def put(workspace, raw, at, project="rates", midpoints=None):
    """Store one event as of ``at``, as a refresh would."""
    event, markets = normalize_event(raw, at)
    for m in markets:
        if midpoints and m.identification.market_id in midpoints:
            m.quotes[0].midpoint = midpoints[m.identification.market_id]
            m.quotes[0].midpoint_retrieved_at = at
    workspace.ingest(
        Discovery(events=[event], markets=markets), follow=True, project=project, started_at=at
    )


@pytest.fixture
def rates(tmp_path):
    with Store(tmp_path / "rates.sqlite3") as store:
        ws = Workspace(store, PublicClient(FakeHttp(), FakeHttp(clob=True), FakeHttp(data=True)))
        ws.create_project("rates")
        yield ws


NOW = datetime(2031, 6, 3, 18, 0, tzinfo=UTC)
T1, T2, T3 = "2031-06-03T12:00:00+00:00", "2031-06-03T14:00:00+00:00", "2031-06-03T16:00:00+00:00"
JUNE = [0.01, 0.01, 0.08, 0.88, 0.02]
JULY = [0.02, 0.03, 0.55, 0.38, 0.02]
SEPT = [0.02, 0.03, 0.60, 0.30, 0.05]


def test_board_groups_meetings_by_bank_in_meeting_order(rates):
    put(rates, boc_event("801", "September", SEPT, "2031-09-10T00:00:00Z", base=930), T1)
    put(rates, boc_event("800", "July", JULY, "2031-07-15T00:00:00Z", base=920), T1)
    put(rates, boc_event("799", "June", JUNE, "2031-06-04T00:00:00Z", base=910), T1)
    board = rate_board(rates, "rates", now=NOW)
    [boc] = board["banks"]
    assert boc["bank"] == "boc" and boc["last_decision"] is None
    assert [m["event_id"] for m in boc["meetings"]] == ["799", "800", "801"]
    june = boc["meetings"][0]
    assert [b["label"] for b in june["buckets"]] == ["−50+", "−25", "Hold", "+25", "+50+"]
    assert [b["price"] for b in june["buckets"]] == JUNE
    assert june["sum"] == 1.0
    # Normalised expectation, 50+ at ±50: -0.5 - 0.25 + 0 + 22 + 1 = 22.25.
    assert june["expected_change_bps"] == 22.25
    july = boc["meetings"][1]
    assert july["expected_change_bps"] == round((-1 - 0.75 + 9.5 + 1) / 1.0, 2)
    assert july["cumulative_expected_bps"] == round(22.25 + july["expected_change_bps"], 2)
    assert "joint distribution" in board["cumulative_note"]
    assert "assumption" in board["assumption"]


def test_the_raw_sum_is_shown_and_the_expectation_is_normalised(rates):
    over = [0.02, 0.02, 0.10, 0.90, 0.06]  # sums to 1.10
    put(rates, boc_event("799", "June", over, "2031-06-04T00:00:00Z", base=910), T1)
    june = rate_board(rates, "rates", now=NOW)["banks"][0]["meetings"][0]
    assert june["sum"] == 1.1
    expected = (-50 * 0.02 - 25 * 0.02 + 25 * 0.90 + 50 * 0.06) / 1.10
    assert june["expected_change_bps"] == round(expected, 2)


def test_midpoint_is_preferred_to_the_displayed_price(rates):
    put(rates, boc_event("799", "June", JUNE, "2031-06-04T00:00:00Z", base=910), T1,
        midpoints={"913": 0.9})  # fmt: skip
    buckets = rate_board(rates, "rates", now=NOW)["banks"][0]["meetings"][0]["buckets"]
    assert (buckets[3]["price"], buckets[3]["price_source"]) == (0.9, "midpoint")
    assert (buckets[2]["price"], buckets[2]["price_source"]) == (0.08, "displayed")


def test_since_compares_with_the_latest_snapshot_at_or_before_it(rates):
    put(rates, boc_event("800", "July", JULY, "2031-07-15T00:00:00Z", base=920), T1)
    repriced = [0.01, 0.02, 0.45, 0.48, 0.04]
    put(rates, boc_event("800", "July", repriced, "2031-07-15T00:00:00Z", base=920), T3)
    july = rate_board(rates, "rates", since=T2, now=NOW)["banks"][0]["meetings"][0]
    hold, up = july["buckets"][2], july["buckets"][3]
    assert (hold["baseline"], hold["price"], hold["delta"]) == (0.55, 0.45, -0.1)
    assert up["delta"] == 0.1 and up["baseline_retrieved_at"] == T1
    assert july["baseline_expected_change_bps"] < july["expected_change_bps"]
    # Before any snapshot there is no baseline, and no delta is invented.
    early = rate_board(rates, "rates", since="2031-06-01T00:00:00Z", now=NOW)
    cell = early["banks"][0]["meetings"][0]["buckets"][3]
    assert (cell["baseline"], cell["delta"]) == (None, None)
    assert early["banks"][0]["meetings"][0]["baseline_cumulative_expected_bps"] is None


def test_an_ended_meeting_becomes_the_last_decision(rates):
    settled = [0.0, 0.0, 0.0, 1.0, 0.0]
    put(rates, boc_event("798", "April", [0, 0, 1.0, 0, 0], "2031-04-20T00:00:00Z",
                         closed=True, base=900), T1)  # fmt: skip
    put(rates, boc_event("799", "June", settled, "2031-06-04T00:00:00Z", closed=True,
                         base=910), T1)  # fmt: skip
    put(rates, boc_event("800", "July", JULY, "2031-07-15T00:00:00Z", base=920), T1)
    [boc] = rate_board(rates, "rates", now=NOW)["banks"]
    assert [m["event_id"] for m in boc["meetings"]] == ["800"]
    assert boc["last_decision"]["event_id"] == "799"
    assert boc["last_decision"]["settled_bucket"] == "+25"
    assert boc["last_decision"]["settled_market_id"] == "913"
    assert boc["earlier_decisions"] == 1
    # Cumulative expectation starts again from the first upcoming meeting.
    assert boc["meetings"][0]["cumulative_expected_bps"] == boc["meetings"][0][
        "expected_change_bps"
    ]


def test_an_ended_meeting_without_a_settled_price_says_so(rates):
    put(rates, boc_event("799", "June", JUNE, "2031-06-04T00:00:00Z", closed=True, base=910), T1)
    last = rate_board(rates, "rates", now=NOW)["banks"][0]["last_decision"]
    assert last["settled_bucket"] is None


def test_a_meeting_with_missing_buckets_is_listed_with_a_warning(rates):
    raw = boc_event("800", "July", JULY, "2031-07-15T00:00:00Z", base=920)
    raw["markets"] = raw["markets"][1:4]
    put(rates, raw, T1)
    july = rate_board(rates, "rates", now=NOW)["banks"][0]["meetings"][0]
    assert july["buckets"][0] is None and july["buckets"][4] is None
    assert july["warnings"] == ["Missing buckets: −50+, +50+"]
    assert july["expected_change_bps"] is None and july["cumulative_expected_bps"] is None


def test_path_and_count_events_are_other_markets_with_raw_prices(rates):
    path = {
        "id": "850", "slug": "fed-path", "title": "Fed decisions June 2031 to September 2031?",
        "markets": [
            raw_market("950", question="Will the Fed hike-hike-pause in the next three decisions?",
                       outcomes='["Yes", "No"]', outcomePrices='["0.2", "0.8"]',
                       endDate="2031-09-20T00:00:00Z"),
            raw_market("951", question="Will the Fed decide differently in the next three decisions?",
                       outcomes='["Yes", "No"]', outcomePrices='["0.8", "0.2"]',
                       endDate="2031-09-20T00:00:00Z"),
        ],
    }  # fmt: skip
    put(rates, path, T1)
    [fed] = rate_board(rates, "rates", now=NOW)["banks"]
    assert fed["bank"] == "fed" and fed["meetings"] == []
    [other] = fed["other_markets"]
    assert other["event_id"] == "850" and other["warnings"] == []
    assert [(m["market_id"], m["price"]) for m in other["markets"]] == [("950", 0.2), ("951", 0.8)]


def test_an_event_mixing_buckets_and_unread_contracts_is_not_a_meeting(rates):
    raw = boc_event("800", "July", JULY, "2031-07-15T00:00:00Z", base=920)
    raw["markets"][0]["question"] = "Will the Bank of Canada surprise markets in July?"
    put(rates, raw, T1)
    [boc] = rate_board(rates, "rates", now=NOW)["banks"]
    assert boc["meetings"] == []
    assert boc["other_markets"][0]["warnings"] == [
        "Some contracts in this event could not be read as rate buckets"
    ]


def test_markets_without_a_bank_are_left_out_and_nothing_is_written(rates):
    raw = {"id": "860", "slug": "other", "title": "Synthetic weekly distribution",
           "markets": [raw_market("960", endDate="2031-09-20T00:00:00Z")]}  # fmt: skip
    put(rates, raw, T1)
    tables = ["relationships", "measurement_specs", "market_snapshots", "outcome_quotes"]
    before = {t: rates.store.one(f"SELECT COUNT(*) AS n FROM {t}")["n"] for t in tables}
    assert rate_board(rates, "rates", now=NOW)["banks"] == []
    after = {t: rates.store.one(f"SELECT COUNT(*) AS n FROM {t}")["n"] for t in tables}
    assert before == after


def test_rpc_and_cli_serve_the_board(rates, capsys):
    put(rates, boc_event("800", "July", JULY, "2031-07-15T00:00:00Z", base=920), T1)
    rpc = dispatch(rates, Request(operation="rate_board", project="rates", since=T2))
    assert rpc["banks"][0]["meetings"][0]["event_id"] == "800" and rpc["since"] == T2
    db = ["--db", str(rates.store.path)]
    assert main([*db, "research", "rate-board", "--project", "rates", "--since", T2]) == 0
    assert json.loads(capsys.readouterr().out)["banks"][0]["bank"] == "boc"
    with pytest.raises(ValueError, match="ISO 8601"):
        dispatch(rates, Request(operation="rate_board", project="rates", since="yesterday"))


# Round 1 findings.


@pytest.mark.parametrize(
    "question",
    [
        "Will the Fed increase interest rates by 0.25 bps at the July meeting?",
        "Will the Fed increase interest rates by at least 25 bps at the July meeting?",
        "Will the Fed cut rates by 25 bps twice in 2031?",
        "Will the Fed hike by 25 bps in July, then hike again in September?",
        "Will the Fed or the ecb increase rates by 25 bps in July?",
        "Will the Fed increase interest rates by 25 bps after the July 2031 meeting? Or later?",
        "Will the Fed increase interest rates by 250 bps after the July 2031 meeting?",
        "Will the Fed increase interest rates by 25 bps after the July 2031 meeting twice?",
        "Will the ECB announce a 25 bps increase at the July 2031 meeting and the Fed too?",
    ],
)
def test_only_whole_one_decision_wordings_parse(question):
    assert parse_rate_bucket(question) is None


def test_case_and_spacing_variants_of_a_supported_wording_parse():
    q = "will the  BANK OF CANADA increase the target for the overnight rate by 25 BPS at the july interest rate announcement?"
    assert parse_rate_bucket(q).key == "up25"
    assert parse_rate_bucket("Will the ecb announce no change at the July 2031 meeting?").key == "hold"
    assert parse_rate_bucket("No change in Bank of England's interest rates after July 2031 meeting?").key == "hold"


def test_bank_names_match_in_any_case_but_the_verb_fed_is_not_the_fed():
    assert bank_of("the ecb and the boc") is None
    assert bank_of("will the ecb hike?") == "ecb"
    assert bank_of("bank of canada decision") == "boc"
    assert bank_of("FED decision") == "fed" and bank_of("federal reserve minutes") == "fed"
    assert bank_of("Who fed the cat?") is None


def test_events_naming_banks_only_in_questions_are_listed_under_each(rates):
    mixed = {
        "id": "870", "slug": "cb", "title": "Central Bank Decisions in July",
        "markets": [
            raw_market("970", question=BOC.format(verb="make no change to", size="", month="July"),
                       outcomes='["Yes", "No"]', endDate="2031-07-15T00:00:00Z"),
            raw_market("971", question="Will the Fed increase interest rates by 25 bps after the July 2031 meeting?",
                       outcomes='["Yes", "No"]', endDate="2031-07-15T00:00:00Z"),
        ],
    }  # fmt: skip
    count = {
        "id": "871", "slug": "cuts", "title": "Central Bank Decisions in July",
        "markets": [raw_market("972", question="How many times will the Fed cut rates in 2031?",
                               outcomes='["Yes", "No"]', endDate="2032-01-01T00:00:00Z")],
    }  # fmt: skip
    put(rates, mixed, T1)
    put(rates, count, T1)
    board = {b["bank"]: b for b in rate_board(rates, "rates", now=NOW)["banks"]}
    assert set(board) == {"boc", "fed"}
    assert [o["event_id"] for o in board["boc"]["other_markets"]] == ["870"]
    assert [o["event_id"] for o in board["fed"]["other_markets"]] == ["870", "871"]
    warning = board["fed"]["other_markets"][0]["warnings"]
    assert warning == ["This event names several banks: Bank of Canada, Federal Reserve"]
    assert board["boc"]["meetings"] == [] and board["fed"]["meetings"] == []


def test_event_shape_is_decided_on_every_stored_contract(rates):
    raw = boc_event("800", "July", JULY, "2031-07-15T00:00:00Z", base=920)
    raw["markets"][0]["question"] = "Will the Bank of Canada cut rates twice in 2031?"
    put(rates, raw, T1)
    rates.membership("920", "rates", add=False)
    rates.set_followed("920", False)
    for board in (rate_board(rates, "rates", now=NOW), rate_board(rates, now=NOW)):
        [boc] = board["banks"]
        assert boc["meetings"] == []
        [other] = boc["other_markets"]
        assert {m["market_id"] for m in other["markets"]} == {"921", "922", "923", "924"}
        assert other["warnings"] == ["Some contracts in this event could not be read as rate buckets"]


def test_the_last_decision_keeps_its_warnings(rates):
    raw = boc_event("799", "June", JUNE, "2031-06-04T00:00:00Z", closed=True, base=910)
    raw["markets"] = [raw["markets"][2]]
    put(rates, raw, T1)
    last = rate_board(rates, "rates", now=NOW)["banks"][0]["last_decision"]
    assert last["warnings"] == ["Missing buckets: −50+, −25, +25, +50+"]


def test_snapshots_are_chosen_by_retrieval_time_not_insertion_order(rates):
    for at, price in (("2031-06-03T16:00:00+00:00", 0.60), (T2, 0.44), (T1, 0.25)):
        prices = list(JULY)
        prices[3] = price
        put(rates, boc_event("800", "July", prices, "2031-07-15T00:00:00Z", base=920), at)
    cell = rate_board(rates, "rates", since=T2, now=NOW)["banks"][0]["meetings"][0]["buckets"][3]
    assert (cell["price"], cell["retrieved_at"]) == (0.60, "2031-06-03T16:00:00+00:00")
    assert (cell["baseline"], cell["baseline_retrieved_at"]) == (0.44, T2)
    assert cell["delta"] == 0.16


def test_the_yes_outcome_is_read_from_each_snapshot(rates):
    put(rates, boc_event("800", "July", JULY, "2031-07-15T00:00:00Z", base=920), T1)
    swapped = boc_event("800", "July", JULY, "2031-07-15T00:00:00Z", base=920)
    plus = swapped["markets"][3]
    plus.update(outcomes='["No", "Yes"]', clobTokenIds='["92311", "92310"]', outcomePrices='["0.6", "0.4"]')
    put(rates, swapped, T3)
    cell = rate_board(rates, "rates", since=T2, now=NOW)["banks"][0]["meetings"][0]["buckets"][3]
    assert (cell["baseline"], cell["price"], cell["delta"]) == (0.38, 0.4, 0.02)


def test_without_a_yes_outcome_there_is_no_price(rates):
    raw = boc_event("800", "July", JULY, "2031-07-15T00:00:00Z", base=920)
    raw["markets"][3].update(outcomes='["Above", "Below"]', outcomePrices='["0.88", "0.12"]')
    put(rates, raw, T1)
    meeting = rate_board(rates, "rates", now=NOW)["banks"][0]["meetings"][0]
    assert meeting["buckets"][3]["price"] is None and meeting["expected_change_bps"] is None


def test_a_retained_midpoint_is_not_a_current_price(rates):
    put(rates, boc_event("800", "July", JULY, "2031-07-15T00:00:00Z", base=920), T1,
        midpoints={"923": 0.40})  # fmt: skip
    later = list(JULY)
    later[3] = 0.70
    put(rates, boc_event("800", "July", later, "2031-07-15T00:00:00Z", base=920), T3)
    stored = rates.show("923").snapshot.quotes[0]
    assert stored.midpoint == 0.40 and any("retained" in w for w in stored.warnings)
    cell = rate_board(rates, "rates", since=T2, now=NOW)["banks"][0]["meetings"][0]["buckets"][3]
    assert (cell["price"], cell["price_source"]) == (0.70, "displayed")
    assert (cell["baseline"], cell["delta"]) == (0.40, 0.3)


def test_meetings_are_ordered_by_parsed_end_instants(rates):
    put(rates, boc_event("800", "July", JULY, "2031-07-15T01:00:00Z", base=920), T1)
    put(rates, boc_event("801", "August", SEPT, "2031-07-15T02:00:00+02:00", base=930), T1)
    meetings = rate_board(rates, "rates", now=NOW)["banks"][0]["meetings"]
    assert [m["event_id"] for m in meetings] == ["801", "800"]
    assert meetings[0]["cumulative_expected_bps"] == meetings[0]["expected_change_bps"]


@pytest.mark.parametrize(
    "value",
    ["12/09/2026", "2031-02-30T12:00:00Z", "2031-06-03x18:00:00Z", "2031-06-03 18:00",
     "2031-06-03T18:00:00Z" + " " * 30, "2031-06-03T18:00:00.1234567Z", ""],
)  # fmt: skip
def test_only_real_iso_times_are_accepted(rates, value, capsys):
    with pytest.raises(ValueError, match="ISO 8601"):
        parse_since(value)
    with pytest.raises(ValueError, match="ISO 8601"):
        rate_board(rates, "rates", since=value, now=NOW)
    db = ["--db", str(rates.store.path)]
    assert main([*db, "research", "rate-board", "--since", value]) != 0
    capsys.readouterr()


def test_accepted_time_shapes():
    for value in ("2031-06-03", "2031-06-03T18:00", "2031-06-03T18:00:00.000Z",
                  "2031-06-03T13:00:00-05:00"):  # fmt: skip
        assert parse_since(value) is not None


# Round 2 findings.


def test_a_supported_wording_naming_a_second_bank_does_not_parse():
    assert parse_rate_bucket("Will the Fed increase interest rates by 25 bps after the ECB meeting?") is None
    assert parse_rate_bucket("Will the Bank of Canada make no change to the target for the overnight rate at the Fed interest rate announcement?") is None


def test_meeting_end_and_lifecycle_come_from_every_stored_contract(rates):
    raw = boc_event("800", "July", JULY, "2031-07-20T00:00:00Z", base=920)
    raw["markets"][0].update(closed=True, endDate="2031-07-10T00:00:00Z")
    put(rates, raw, T1)
    for mid in ("921", "922", "923", "924"):
        rates.membership(mid, "rates", add=False)
    later = datetime(2031, 7, 16, tzinfo=UTC)
    for board in (rate_board(rates, "rates", now=later), rate_board(rates, now=later)):
        [boc] = board["banks"]
        assert boc["last_decision"] is None
        [meeting] = boc["meetings"]
        assert meeting["trading_end"] == "2031-07-20T00:00:00Z"
    # The project's cells are still only its own contracts.
    cells = rate_board(rates, "rates", now=later)["banks"][0]["meetings"][0]["buckets"]
    assert [c and c["market_id"] for c in cells] == ["920", None, None, None, None]


def test_a_refresh_between_reads_cannot_break_the_board(rates, monkeypatch):
    raw = boc_event("800", "July", JULY, "2031-07-15T00:00:00Z", base=920)
    raw["markets"][0]["question"] = "Will the Bank of Canada surprise markets in July?"
    put(rates, raw, T1)
    from polyberg.research import rates as module

    original = module._siblings

    # A concurrent refresh uses a separate connection. WAL lets its commit
    # finish before the board has returned from reading its snapshot.
    rates.db.execute("PRAGMA journal_mode=WAL")
    def refreshed_first(workspace, event_id):
        with Store(rates.store.path) as writer:
            put(Workspace(writer), boc_event("800", "July", JULY, "2031-07-15T00:00:00Z", base=920), T2)
        monkeypatch.setattr(module, "_siblings", original)
        return original(workspace, event_id)

    monkeypatch.setattr(module, "_siblings", refreshed_first)
    [boc] = rate_board(rates, "rates", now=NOW)["banks"]
    assert len(boc["meetings"]) + len(boc["other_markets"]) == 1
    assert boc["other_markets"] and not boc["meetings"]
    [current] = rate_board(rates, "rates", now=NOW)["banks"]
    assert current["meetings"] and not current["other_markets"]


@pytest.mark.parametrize(
    "value",
    ["2031-06-03T18:00:00+05:60", "2031-06-03T24:00", "2031-06-03T18:00:00+24:00",
     "2031-06-03T18:60", "2031-06-03T18:00:60Z"],
)  # fmt: skip
def test_clock_and_offset_ranges_match_the_desktop(rates, value, capsys):
    with pytest.raises(ValueError, match="ISO 8601"):
        parse_since(value)
    with pytest.raises(ValueError, match="ISO 8601"):
        dispatch(rates, Request(operation="rate_board", project="rates", since=value))
    assert main(["--db", str(rates.store.path), "research", "rate-board", "--since", value]) != 0
    capsys.readouterr()


def test_an_undated_ended_meeting_does_not_displace_a_dated_decision(rates):
    put(rates, boc_event("798", "May", [0, 0, 1.0, 0, 0], "2031-05-20T00:00:00Z", closed=True,
                         base=900), T1)  # fmt: skip
    undated = boc_event("797", "April", [0, 0, 1.0, 0, 0], "2031-04-20T00:00:00Z", closed=True,
                        base=890)  # fmt: skip
    for m in undated["markets"]:
        m.pop("endDate")
    put(rates, undated, T1)
    last = rate_board(rates, "rates", now=NOW)["banks"][0]["last_decision"]
    assert last["event_id"] == "798"


# Round 3 finding.


def test_an_open_mixed_event_stays_when_only_its_ended_contract_is_selected(rates):
    raw = boc_event("800", "July", JULY, "2031-07-20T00:00:00Z", base=920)
    raw["markets"] = raw["markets"][:2]
    raw["markets"][0].update(closed=True, endDate="2031-06-01T00:00:00Z")
    raw["markets"][1]["question"] = "Will the Bank of Canada surprise markets in July?"
    put(rates, raw, T1)
    rates.membership("921", "rates", add=False)
    rates.set_followed("921", False)
    for board in (rate_board(rates, "rates", now=NOW), rate_board(rates, now=NOW)):
        [boc] = board["banks"]
        [other] = boc["other_markets"]
        assert other["event_id"] == "800" and other["ended"] is False
        assert other["warnings"] == ["Some contracts in this event could not be read as rate buckets"]
        assert [m["market_id"] for m in other["markets"]] == ["920"]


# Round 5 finding.


def test_the_last_decision_reads_its_winner_from_every_stored_bucket(rates):
    put(rates, boc_event("799", "June", [0, 0, 0, 1.0, 0], "2031-06-04T00:00:00Z", closed=True,
                         base=910), T1)  # fmt: skip
    for mid in ("910", "911", "913", "914"):
        rates.membership(mid, "rates", add=False)
    assert rates.select(project="rates") == ["912"]
    last = dispatch(rates, Request(operation="rate_board", project="rates"))["banks"][0]["last_decision"]
    assert (last["settled_bucket"], last["settled_market_id"]) == ("+25", "913")


# Round 6 finding.


def test_an_ended_mixed_event_stays_listed_with_its_warning(rates):
    raw = boc_event("800", "July", JULY, "2031-07-20T00:00:00Z", base=920)
    raw["markets"] = raw["markets"][:2]
    raw["markets"][0]["closed"] = True
    raw["markets"][1]["question"] = "Will the Bank of Canada surprise markets in July?"
    put(rates, raw, T1)
    raw["markets"][1]["closed"] = True
    put(rates, raw, T2)
    [boc] = dispatch(rates, Request(operation="rate_board", project="rates"))["banks"]
    [other] = boc["other_markets"]
    assert other["event_id"] == "800" and other["ended"] is True
    assert other["warnings"] == ["Some contracts in this event could not be read as rate buckets"]
    assert [(m["market_id"], m["ended"]) for m in other["markets"]] == [("920", True), ("921", True)]
    assert all(m["price"] is not None for m in other["markets"])


def test_an_ended_event_without_a_warning_is_still_hidden(rates):
    path = {"id": "850", "title": "Fed decisions December 2026 to March 2027?", "markets": [
        {"id": "950", "question": "Will the Fed hike, pause, then cut?", "conditionId": "0x950",
         "outcomes": '["Yes", "No"]', "outcomePrices": '["0", "1"]', "clobTokenIds": '["9501", "9502"]',
         "active": True, "closed": False, "endDate": "2031-03-20T00:00:00Z"}]}  # fmt: skip
    put(rates, path, T1)
    [fed] = dispatch(rates, Request(operation="rate_board", project="rates"))["banks"]
    assert [o["event_id"] for o in fed["other_markets"]] == ["850"]
    path["markets"][0]["closed"] = True
    put(rates, path, T2)
    assert dispatch(rates, Request(operation="rate_board", project="rates"))["banks"] == []
