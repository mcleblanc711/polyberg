"""M04: measurement specs, the PortWatch parser and derived implications.

Rule texts are real Gamma market descriptions (tests/fixtures/research_specs) under invented
market IDs. Where a test needs a particular threshold, only the title is changed: the rule text
says "the number specified in the title".
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from test_research_hedging import AT, FakePublic, add_market, book, yes_no_market

from polyberg.research import derive, measurement, storage
from polyberg.research.constraints import build_constraints, scenario_space
from polyberg.research.hedging import PrimaryInput, SizingInput, analyze_hedge
from polyberg.research.measurement import SpecFields
from polyberg.research.packets import freeze, render
from polyberg.research.public import PublicClient
from polyberg.research.service import Request, dispatch
from polyberg.research.specs.portwatch import UNSTATED_SCOPE, parse
from polyberg.research.storage import Store
from polyberg.research.workspace import Workspace

RULES = json.loads(
    (Path(__file__).parent / "fixtures/research_specs/portwatch_rules.json").read_text(
        encoding="utf-8"
    )
)
SCOPE = "container, dry bulk, roll-on/roll-off, general cargo, tanker"


@pytest.fixture
def fake():
    return FakePublic()


@pytest.fixture
def workspace(tmp_path, fake):
    with Store(tmp_path / "research.sqlite3") as store:
        fake.store = store
        yield Workspace(store, PublicClient(fake, fake, fake))


def market(w: Workspace, fake: FakePublic, mid: str, rule: str, **changes) -> None:
    """Store a Yes/No market whose rules are fixture ``rule``'s real text."""
    raw = RULES[rule]
    data = {"question": raw["question"], "description": raw["description"],
            "startDate": raw["startDate"], **changes}  # fmt: skip
    question = data.pop("question")
    add_market(w, fake, yes_no_market(mid, question, **data))


def op(w: Workspace, **request) -> dict:
    return dispatch(w, Request(**request))


def propose_and_verify(w: Workspace, mid: str) -> int:
    proposal = op(w, operation="spec_propose", market=mid)["proposals"][0]
    assert proposal["spec_id"], proposal["reason"]
    return op(w, operation="spec_verify", spec_id=proposal["spec_id"])["spec_id"]


def derived(w: Workspace, mid: str) -> list:
    return [d for d in w.relationship_details(mid) if d.derived_rule]


# --- storage, schema 5 -----------------------------------------------------------------


def test_version_four_database_upgrades_to_five_and_reopens_without_writes(tmp_path, monkeypatch):
    path = tmp_path / "v4.sqlite3"
    with monkeypatch.context() as patch:
        patch.setattr(storage, "MIGRATIONS", storage.MIGRATIONS[:4])
        Store(path).close()
    with Store(path) as store:
        assert store.db.execute("PRAGMA user_version").fetchone()[0] == storage.MIGRATIONS[-1][0]
        columns = {r["name"] for r in store.all("PRAGMA table_info(measurement_specs)")}
        assert {"observable_key", "aggregation", "rules_sha256", "rule_quote", "status"} <= columns
    before = path.stat().st_mtime_ns
    with Store(path):
        assert path.stat().st_mtime_ns == before


def test_failed_fifth_migration_rolls_back_to_version_four(tmp_path, monkeypatch):
    path = tmp_path / "broken5.sqlite3"
    first = storage.MIGRATIONS[:4]
    with monkeypatch.context() as patch:
        patch.setattr(storage, "MIGRATIONS", first)
        Store(path).close()
    monkeypatch.setattr(
        storage, "MIGRATIONS", [*first, (5, "CREATE TABLE measurement_specs(x TEXT); BROKEN;")]
    )
    with pytest.raises(sqlite3.OperationalError):
        Store(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 4
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
        assert "measurement_specs" not in tables


def test_specs_are_append_only(workspace, fake):
    market(workspace, fake, "960001", "950101")
    spec_id = propose_and_verify(workspace, "960001")
    for sql in ("UPDATE measurement_specs SET status='rejected' WHERE spec_id=?",
                "DELETE FROM measurement_specs WHERE spec_id=?"):  # fmt: skip
        with pytest.raises(sqlite3.DatabaseError):
            workspace.db.execute(sql, (spec_id,))
    statuses = [s.status for s in measurement.history(workspace, "960001")]
    assert statuses == ["proposed", "verified"]


def test_spec_checks_reject_inconsistent_fields():
    base = dict(observable_key="portwatch:hormuz:transit_calls", aggregation="SUM",
                window_start="2026-05-11", window_end="2026-05-17", operator=">=",
                threshold=20, revision_policy="final_published", vessel_scope=SCOPE,
                rule_quote="q")  # fmt: skip
    SpecFields(**base)
    for bad in (
        {"operator": "between"},  # a band without edges
        {"band_low": 1, "band_high": 2},  # a threshold operator with a band
        {"window_start": "2026-05-18"},  # start after end
        {"rolling_days": 7},  # rolling days on a sum
        {"aggregation": "ROLLING_MEAN_ON", "rolling_days": 7},  # one date, two given
        {"window_end": "2026-02-30"},
    ):
        with pytest.raises(ValueError):
            SpecFields(**{**base, **bad})


# --- parser ----------------------------------------------------------------------------

EXPECTED = {
    # fixture: (key, aggregation, start, end, rolling, operator, threshold, band, rounding,
    #           revision, scope)
    "950101": ("bab_el_mandeb", "SUM", "2026-11-30", "2026-12-06", None, ">=", 175, None, None,
               "final_published", SCOPE),
    "950102": ("bab_el_mandeb", "MAX", "2026-11-30", "2026-12-06", None, ">=", 30, None, None,
               "final_published", SCOPE),
    "950103": ("panama", "SUM", "2026-11-30", "2026-12-06", None, ">=", 180, None, None,
               "final_published", SCOPE),
    "950111": ("hormuz", "SUM", "2026-05-11", "2026-05-17", None, "between", None, (20, 39),
               None, "final_published", SCOPE),
    "950112": ("hormuz", "SUM", "2026-05-11", "2026-05-17", None, "<", 20, None, None,
               "final_published", SCOPE),
    "950113": ("hormuz", "SUM", "2026-05-11", "2026-05-17", None, ">=", 80, None, None,
               "final_published", SCOPE),
    "950121": ("hormuz", "MAX", "2026-11-25", "2026-12-31", None, ">=", 5, None, None,
               "unknown", SCOPE),
    "950122": ("hormuz", "MAX", "2026-03-24", "2026-04-30", None, ">=", 20, None, None,
               "sticky_first_qualifying", SCOPE),
    "950131": ("bab_el_mandeb", "ROLLING_MEAN_ON", "2026-12-31", "2026-12-31", 7, ">=", 22,
               None, "whole_number_chart", "final_published", UNSTATED_SCOPE),
    "950132": ("bab_el_mandeb", "ROLLING_MEAN_ON", "2026-11-30", "2026-11-30", 7, "between",
               None, (20, 24), "whole_number_half_up", "unknown", SCOPE),
    "950133": ("bab_el_mandeb", "ROLLING_MEAN_ON", "2026-10-31", "2026-10-31", 7, "<", 20,
               None, None, "unknown", SCOPE),
    "950141": ("bab_el_mandeb", "MAX_ROLLING_MEAN", "2026-11-25", "2027-01-31", 7, ">=", 28,
               None, "whole_number_chart", "final_published", UNSTATED_SCOPE),
    "950142": ("hormuz", "MAX_ROLLING_MEAN", "2026-08-11", "2026-11-30", 7, ">=", 60, None,
               None, "sticky_first_qualifying", SCOPE),
    "950143": ("bab_el_mandeb", "MAX_ROLLING_MEAN", "2026-11-14", "2026-12-31", 7, ">=", 30,
               None, "whole_number_chart", "final_published", UNSTATED_SCOPE),
}  # fmt: skip


@pytest.mark.parametrize("fixture", sorted(EXPECTED))
def test_real_rule_texts_parse_to_the_expected_spec(fixture):
    raw = RULES[fixture]
    proposal = parse(raw["question"], raw["description"], raw["startDate"])
    assert proposal.reason is None
    f = proposal.fields
    expected = EXPECTED[fixture]
    key, agg, start, end, rolling, operator, threshold, band, rounding, revision, scope = expected
    assert f.observable_key == f"portwatch:{key}:transit_calls"
    assert (f.aggregation, f.window_start, f.window_end, f.rolling_days) == (
        agg, start, end, rolling
    )  # fmt: skip
    assert (f.operator, f.threshold) == (operator, threshold)
    assert (f.band_low, f.band_high) == (band or (None, None))
    assert (f.rounding, f.revision_policy, f.vessel_scope) == (rounding, revision, scope)
    assert f.rule_quote in raw["description"]
    assert proposal.source == "parser:portwatch"


@pytest.mark.parametrize("fixture", ["950191", "950192"])
def test_unsupported_real_families_give_no_proposal_and_a_reason(fixture):
    raw = RULES[fixture]
    proposal = parse(raw["question"], raw["description"], raw["startDate"])
    assert proposal.fields is None
    assert "not a supported PortWatch" in proposal.reason


@pytest.mark.parametrize(
    "change, reason",
    [
        # The rule no longer says "at least": the sentence is not one the parser reads fully.
        (
            lambda q, d: (q, d.replace("is at least the number", "is at most the number")),
            "not a supported PortWatch",
        ),
        # The title gives two numbers.
        (lambda q, d: (q.replace("175+", "175+ or 180+"), d), "2 thresholds"),
        # The title names another chokepoint.
        (lambda q, d: (q.replace("Bab el-Mandeb Strait", "Panama Canal"), d), "chokepoint"),
        # The resolution source points somewhere else.
        (
            lambda q, d: (
                q,
                d.replace("Transit Calls data published", "Port Calls data published"),
            ),
            "resolution source",
        ),
        # A "fewer than" title on an "at least" rule.
        (lambda q, d: (q.replace("175+", "fewer than 175"), d), "another condition"),
    ],
)
def test_altered_texts_give_no_proposal_and_a_reason(change, reason):
    raw = RULES["950101"]
    question, text = change(raw["question"], raw["description"])
    assert (question, text) != (raw["question"], raw["description"])
    proposal = parse(question, text, raw["startDate"])
    assert proposal.fields is None
    assert reason in proposal.reason


def test_unknown_creation_date_leaves_the_window_start_empty_with_a_warning():
    raw = RULES["950141"]
    proposal = parse(raw["question"], raw["description"], None)
    assert proposal.fields.window_start is None
    assert any("creation date unknown" in w for w in proposal.warnings)


# --- operations ------------------------------------------------------------------------


def test_propose_binds_to_current_rules_and_does_not_duplicate(workspace, fake):
    market(workspace, fake, "960001", "950101")
    first = op(workspace, operation="spec_propose", market="960001")["proposals"][0]
    again = op(workspace, operation="spec_propose", market="960001")["proposals"][0]
    assert first["spec_id"] == again["spec_id"]
    [spec] = measurement.history(workspace, "960001")
    rules = measurement.current_rules(workspace, "960001")
    assert (spec.rules_version_id, spec.rules_sha256) == (rules[0], rules[1].text_sha256)
    assert spec.status == "proposed" and spec.rule_quote in rules[1].text


def test_declined_proposal_stores_nothing(workspace, fake):
    market(workspace, fake, "960009", "950191")
    result = op(workspace, operation="spec_propose", market="960009")
    assert result["proposals"][0]["spec_id"] is None
    assert result["proposals"][0]["reason"]
    assert measurement.history(workspace, "960009") == []


def test_manual_spec_needs_an_exact_quote(workspace, fake):
    market(workspace, fake, "960001", "950101")
    fields = parse(RULES["950101"]["question"], RULES["950101"]["description"], None).fields
    bad = fields.model_copy(update={"rule_quote": "a sentence the rules do not contain"})
    with pytest.raises(ValueError, match="exact span"):
        op(workspace, operation="spec_set", market="960001", spec=bad)
    spec_id = op(workspace, operation="spec_set", market="960001", spec=fields)["spec_id"]
    assert measurement.current(workspace, "960001").source == "manual"
    assert measurement.current(workspace, "960001").spec_id == spec_id


def test_only_the_current_spec_can_be_reviewed(workspace, fake):
    market(workspace, fake, "960001", "950101")
    old = op(workspace, operation="spec_propose", market="960001")["proposals"][0]["spec_id"]
    fields = measurement.current(workspace, "960001")
    edit = SpecFields.model_validate(fields.model_dump(include=set(SpecFields.model_fields)))
    op(workspace, operation="spec_set", market="960001",
       spec=edit.model_copy(update={"threshold": 176}))  # fmt: skip
    with pytest.raises(ValueError, match="not the market's current spec"):
        op(workspace, operation="spec_verify", spec_id=old)


def test_specs_and_observables_list_siblings(workspace, fake):
    market(workspace, fake, "960001", "950101")
    market(workspace, fake, "960002", "950102")
    market(workspace, fake, "960003", "950103")
    for mid in ("960001", "960002", "960003"):
        op(workspace, operation="spec_propose", market=mid)
    [entry] = op(workspace, operation="specs", market_ids=["960001"])["specs"]
    assert entry["current"]["effective"] == "proposed"
    assert [s["market_id"] for s in entry["siblings"]] == ["960002"]
    groups = {g["observable_key"]: [m["market_id"] for m in g["markets"]]
              for g in op(workspace, operation="observables")["observables"]}  # fmt: skip
    assert groups == {
        "portwatch:bab_el_mandeb:transit_calls": ["960001", "960002"],
        "portwatch:panama:transit_calls": ["960003"],
    }


def test_propose_for_an_event(workspace, fake):
    for mid, rule in (("960001", "950101"), ("960002", "950102")):
        raw = RULES[rule]
        add_market_in_event(workspace, fake, mid, raw, "860001")
    result = op(workspace, operation="spec_propose", event="860001")
    assert [p["market_id"] for p in result["proposals"]] == ["960001", "960002"]
    assert all(p["spec_id"] for p in result["proposals"])


def add_market_in_event(w, fake, mid, raw, event_id):
    data = yes_no_market(mid, raw["question"], description=raw["description"],
                         startDate=raw["startDate"])  # fmt: skip
    add_market(w, fake, data, event_id)


# --- derivations: weekly total versus daily peak --------------------------------------


def weekly_pair(w: Workspace, fake: FakePublic) -> tuple[str, str]:
    """Verified SUM >= 22 and MAX >= 4 specs on the same week (real rule texts)."""
    total, peak = "960011", "960012"
    market(
        w,
        fake,
        total,
        "950101",
        question="Will 22+ ships transit the Bab el-Mandeb Strait week of November 30?",
    )
    market(w, fake, peak, "950102",
           question="Will 4+ ships transit the Bab el-Mandeb Strait on any day week of "
                    "November 30?")  # fmt: skip
    propose_and_verify(w, total)
    propose_and_verify(w, peak)
    return total, peak


def test_weekly_total_implies_daily_peak_and_removes_a_scenario(workspace, fake):
    total, peak = weekly_pair(workspace, fake)
    [rel] = derived(workspace, total)
    assert (rel.from_market, rel.to_market, rel.derived_rule) == (total, peak, "sum_to_max")
    assert rel.verified_at and rel.role == "constraint"
    spec_ids = [measurement.current(workspace, m).spec_id for m in (total, peak)]
    assert rel.explanation == f"derived:sum_to_max:{spec_ids[0]},{spec_ids[1]}"
    result = op(workspace, operation="scenarios", market_ids=[total, peak])
    keys = [s["key"] for s in result["scenarios"]]
    assert len(keys) == 3 and total not in keys  # {total YES, peak NO} is impossible
    assert "derived by sum_to_max" in result["constraints"][0]["provenance"]


def test_a_higher_peak_threshold_is_not_implied(workspace, fake):
    total, peak = "960011", "960012"
    market(
        workspace,
        fake,
        total,
        "950101",
        question="Will 22+ ships transit the Bab el-Mandeb Strait week of November 30?",
    )
    market(workspace, fake, peak, "950102",
           question="Will 5+ ships transit the Bab el-Mandeb Strait on any day week of "
                    "November 30?")  # fmt: skip
    propose_and_verify(workspace, total)
    result = op(workspace, operation="spec_verify",
                spec_id=op(workspace, operation="spec_propose", market=peak)["proposals"][0][
                    "spec_id"])  # fmt: skip
    assert derived(workspace, total) == []
    [reason] = result["derivations"]["not_derived"]
    assert "a day of at least 4" in reason["reason"]


@pytest.mark.parametrize("ask, arbitrage", [(0.5, True), (0.75, False)])
def test_arbitrage_only_when_prices_make_the_minimum_positive(workspace, fake, ask, arbitrage):
    total, peak = weekly_pair(workspace, fake)
    book(fake, peak, "YES", asks=[(ask, 1000)])
    primary = PrimaryInput(market=total, side="NO", shares=100, entry_price=0.30)
    analysis = analyze_hedge(workspace, primary, candidates=[peak], fee_rate=0,
                             sizing=SizingInput(mode="shares", value=100))  # fmt: skip
    yes = next(c for c in analysis.candidates if c.market == peak and c.side == "YES")
    assert (yes.kind == "guaranteed_arbitrage") is arbitrage
    assert len(yes.scenarios) == 3


def test_without_the_derivation_there_are_four_scenarios(workspace, fake):
    total, peak = weekly_pair(workspace, fake)
    op(workspace, operation="spec_reject", spec_id=measurement.current(workspace, peak).spec_id)
    assert derived(workspace, total)[0].verified_at is None
    keys = [s["key"] for s in op(workspace, operation="scenarios",
                                 market_ids=[total, peak])["scenarios"]]  # fmt: skip
    assert len(keys) == 4


# --- derivations: nested deadlines -----------------------------------------------------

REACH_60 = "Will the 7-day average ship traffic through the Bab el-Mandeb Strait reach 60+ by "


def test_nested_rolling_mean_windows_derive_first_implies_second(workspace, fake):
    inner, outer = "960021", "960022"
    market(workspace, fake, inner, "950141", question=REACH_60 + "January 31?",
           startDate="2026-12-10T00:00:00Z")  # fmt: skip
    market(workspace, fake, outer, "950141", question=REACH_60 + "January 31?")
    propose_and_verify(workspace, inner)
    propose_and_verify(workspace, outer)
    [rel] = derived(workspace, inner)
    assert (rel.from_market, rel.to_market, rel.derived_rule) == (
        inner, outer, "window_containment"
    )  # fmt: skip
    keys = [s["key"] for s in op(workspace, operation="scenarios",
                                 market_ids=[inner, outer])["scenarios"]]  # fmt: skip
    assert len(keys) == 3 and inner not in keys


def test_windows_that_are_not_nested_derive_nothing_and_say_why(workspace, fake):
    later, earlier = "960021", "960023"
    market(workspace, fake, later, "950141", question=REACH_60 + "January 31?")
    market(workspace, fake, earlier, "950143", question=REACH_60 + "December 31?")
    propose_and_verify(workspace, later)
    report = op(workspace, operation="spec_verify", spec_id=op(
        workspace, operation="spec_propose", market=earlier)["proposals"][0]["spec_id"]
    )["derivations"]  # fmt: skip
    assert report["derived"] == []
    assert "is not inside" in report["not_derived"][0]["reason"]


@pytest.mark.parametrize(
    "update, reason",
    [
        ({"revision_policy": "sticky_first_qualifying"}, "different revision policies"),
        ({"vessel_scope": "tanker"}, "different vessel scopes"),
        ({"rounding": "whole_number_half_up"}, "different rounding"),
    ],
)
def test_incompatible_specs_derive_nothing_and_say_why(workspace, fake, update, reason):
    inner, outer = "960021", "960022"
    market(workspace, fake, inner, "950141", question=REACH_60 + "January 31?",
           startDate="2026-12-10T00:00:00Z")  # fmt: skip
    market(workspace, fake, outer, "950141", question=REACH_60 + "January 31?")
    propose_and_verify(workspace, inner)
    parsed = op(workspace, operation="spec_propose", market=outer)["proposals"][0]["spec_id"]
    spec = measurement.current(workspace, outer)
    assert spec.spec_id == parsed
    fields = SpecFields.model_validate(spec.model_dump(include=set(SpecFields.model_fields)))
    edited = op(workspace, operation="spec_set", market=outer,
                spec=fields.model_copy(update=update))["spec_id"]  # fmt: skip
    report = op(workspace, operation="spec_verify", spec_id=edited)["derivations"]
    assert report["derived"] == []
    assert reason in report["not_derived"][0]["reason"]


def test_unknown_mean_rounding_refuses_until_a_person_states_it(workspace, fake):
    """Hormuz 'returns to normal' rules do not say how the average is rounded."""
    inner, outer = "960031", "960032"
    market(workspace, fake, inner, "950142", startDate="2026-09-01T00:00:00Z")
    market(workspace, fake, outer, "950142")
    propose_and_verify(workspace, inner)
    report = op(workspace, operation="spec_verify", spec_id=op(
        workspace, operation="spec_propose", market=outer)["proposals"][0]["spec_id"]
    )["derivations"]  # fmt: skip
    assert "rounding is unknown" in report["not_derived"][0]["reason"]
    for mid in (inner, outer):
        spec = measurement.current(workspace, mid)
        fields = SpecFields.model_validate(spec.model_dump(include=set(SpecFields.model_fields)))
        stated = fields.model_copy(update={"rounding": "as_published"})
        sid = op(workspace, operation="spec_set", market=mid, spec=stated)["spec_id"]
        report = op(workspace, operation="spec_verify", spec_id=sid)["derivations"]
    assert [d["rule"] for d in report["derived"]] == ["window_containment"]


# --- stale specs -----------------------------------------------------------------------


def test_new_rules_make_specs_stale_and_remove_the_derivation(workspace, fake):
    total, peak = weekly_pair(workspace, fake)
    raw = RULES["950102"]
    changed = raw["description"] + "\n\nAn added clarification."
    market(workspace, fake, peak, "950102", description=changed,
           question="Will 4+ ships transit the Bab el-Mandeb Strait on any day week of "
                    "November 30?")  # fmt: skip
    [entry] = op(workspace, operation="specs", market_ids=[peak])["specs"]
    assert entry["current"]["stale"] and entry["current"]["effective"] == "stale"
    assert derived(workspace, total)[0].verified_at is None
    actions = [h["action"] for h in op(workspace, operation="history", market=peak)["history"]]
    assert "derived_relationship_removed" in actions
    keys = op(workspace, operation="scenarios", market_ids=[total, peak])["scenarios"]
    assert len(keys) == 4
    # The quote is still in the new text: re-verifying rebinds and restores the derivation.
    rebound = op(workspace, operation="spec_verify",
                 spec_id=measurement.current(workspace, peak).spec_id)  # fmt: skip
    spec = measurement.current(workspace, peak)
    assert spec.spec_id == rebound["spec_id"] and spec.rules_sha256 == (
        measurement.current_rules(workspace, peak)[1].text_sha256
    )
    [rel] = derived(workspace, total)
    assert rel.verified_at and rel.explanation.endswith(f",{spec.spec_id}")


def test_stale_spec_whose_quote_is_gone_cannot_be_reverified(workspace, fake):
    total, peak = weekly_pair(workspace, fake)
    raw = RULES["950102"]
    changed = raw["description"].replace("on any single date", "on any single day")
    market(workspace, fake, peak, "950102", description=changed,
           question="Will 4+ ships transit the Bab el-Mandeb Strait on any day week of "
                    "November 30?")  # fmt: skip
    with pytest.raises(ValueError, match="propose or set the spec again"):
        op(workspace, operation="spec_verify",
           spec_id=measurement.current(workspace, peak).spec_id)  # fmt: skip
    rejected = op(workspace, operation="spec_reject",
                  spec_id=measurement.current(workspace, peak).spec_id)  # fmt: skip
    assert measurement.current(workspace, peak).spec_id == rejected["spec_id"]


# --- user relationships and guards -----------------------------------------------------


def test_a_users_implication_is_confirmed_never_overwritten(workspace, fake):
    total, peak = "960011", "960012"
    market(
        workspace,
        fake,
        total,
        "950101",
        question="Will 22+ ships transit the Bab el-Mandeb Strait week of November 30?",
    )
    market(workspace, fake, peak, "950102",
           question="Will 4+ ships transit the Bab el-Mandeb Strait on any day week of "
                    "November 30?")  # fmt: skip
    workspace.relate(total, peak, "implication", "My own reasoning")
    propose_and_verify(workspace, total)
    spec_id = op(workspace, operation="spec_propose", market=peak)["proposals"][0]["spec_id"]
    report = op(workspace, operation="spec_verify", spec_id=spec_id)["derivations"]
    assert [c["rule"] for c in report["confirming"]] == ["sum_to_max"]
    [rel] = workspace.relationship_details(total)
    assert rel.explanation == "My own reasoning" and rel.verified_at is None
    assert rel.derived_rule is None


def test_derived_relationships_follow_their_specs_only(workspace, fake):
    total, _ = weekly_pair(workspace, fake)
    [rel] = derived(workspace, total)
    for verified in (True, False):
        with pytest.raises(ValueError, match="derived from measurement specs"):
            workspace.set_relationship_verified(rel.relationship_id, verified)
    # Re-relating the pair makes it the user's assertion: unverified, and never re-derived over.
    workspace.relate("960011", "960012", "implication", "derived:sum_to_max:1,2")
    [mine] = workspace.relationship_details("960011")
    assert mine.derived_rule is None and mine.verified_at is None
    report = derive.sync(workspace)
    assert [c["rule"] for c in report["confirming"]] == ["sum_to_max"]
    assert workspace.relationship_details("960011")[0].verified_at is None


def test_contradictory_verified_constraints_are_a_clear_error(workspace, fake):
    """M03 backlog: no feasible scenario raised on an empty min(); now it names the cause."""
    a, b = "960041", "960042"
    add_market(workspace, fake, yes_no_market(a, "A?"))
    add_market(workspace, fake, yes_no_market(b, "B?"))
    for kind, first, second in (("exhaustive", a, b), ("implication", a, b),
                                ("implication", b, a), ("mutually_exclusive", a, b)):  # fmt: skip
        workspace.relate(first, second, kind, "test")
    for detail in workspace.relationship_details(a):
        workspace.set_relationship_verified(detail.relationship_id, True)
    with pytest.raises(ValueError, match="contradict each other"):
        op(workspace, operation="scenarios", market_ids=[a, b])
    with pytest.raises(ValueError, match="contradict each other"):
        scenario_space(build_constraints(workspace, [a, b]), [a, b])
    with pytest.raises(ValueError, match="contradict each other"):
        analyze_hedge(workspace, PrimaryInput(market=a, side="YES", shares=1, entry_price=0.5),
                      candidates=[b], sizing=SizingInput(mode="shares", value=1))  # fmt: skip


# --- packets and isolation -------------------------------------------------------------


def test_specs_leave_packet_v1_unchanged(workspace, fake):
    market(workspace, fake, "960001", "950101")
    before = render(freeze(workspace, market="960001", generated_at=AT))
    propose_and_verify(workspace, "960001")
    after = render(freeze(workspace, market="960001", generated_at=AT))
    assert after == before
    for content in after.values():
        assert "observable_key" not in content and "rule_quote" not in content


@pytest.mark.parametrize(
    "payload",
    [
        {"operation": "spec_set", "market": "1", "spec": {"wallet": "x"}},
        {"operation": "specs", "market_ids": ["1"], "private_key": "x"},
        {"operation": "spec_verify", "spec_id": 0},
    ],
)
def test_spec_requests_are_strict(payload):
    with pytest.raises(ValueError):
        Request.model_validate(payload)


def test_cli_spec_operations(workspace, fake, monkeypatch, capsys, tmp_path):
    from polyberg.cli import main

    market(workspace, fake, "960001", "950101")
    path = workspace.store.path if hasattr(workspace.store, "path") else None
    if path is None:
        pytest.skip("store path unavailable")
    assert main(["research", "spec-propose", "--db", str(path), "--market", "960001"]) == 0
    spec_id = json.loads(capsys.readouterr().out)["proposals"][0]["spec_id"]
    assert main(["research", "spec-verify", "--db", str(path), str(spec_id)]) == 0
    capsys.readouterr()
    assert main(["research", "specs", "--db", str(path), "960001"]) == 0
    [entry] = json.loads(capsys.readouterr().out)["specs"]
    assert entry["current"]["effective"] == "verified"
    quote = entry["current"]["rule_quote"]
    assert main(["research", "spec-set", "--db", str(path), "960001",
                 "--observable-key", "portwatch:bab_el_mandeb:transit_calls",
                 "--aggregation", "SUM", "--window-start", "2026-11-30",
                 "--window-end", "2026-12-06", "--operator", ">=", "--threshold", "180",
                 "--revision-policy", "final_published", "--vessel-scope", SCOPE,
                 "--rule-quote", quote]) == 0  # fmt: skip
    assert json.loads(capsys.readouterr().out)["spec_id"] > spec_id
    assert main(["research", "observables", "--db", str(path)]) == 0
    assert "portwatch:bab_el_mandeb" in capsys.readouterr().out


def test_derivation_rules_are_pure_functions_of_two_specs():
    """Each named rule only reads its two specs; a direct check of the ceiling arithmetic."""
    base = dict(spec_id=1, market_id="m1", rules_version_id=1, rules_sha256="h", status="verified",
                identity_sha256="q",
                source="manual", created_at="t", observable_key="portwatch:hormuz:transit_calls",
                window_start="2026-05-11", window_end="2026-05-17", operator=">=",
                revision_policy="final_published", vessel_scope=SCOPE, rule_quote="q")  # fmt: skip
    total = measurement.Spec(**base, aggregation="SUM", threshold=22)
    for peak_threshold, holds in ((4, True), (3.5, True), (5, False)):
        peak = measurement.Spec(**{**base, "spec_id": 2, "market_id": "m2"}, aggregation="MAX",
                                threshold=peak_threshold)  # fmt: skip
        assert derive.sum_to_max(total, peak).implies is holds
    strict = measurement.Spec(**{**base, "spec_id": 3, "market_id": "m3", "operator": ">"},
                              aggregation="MAX", threshold=3)  # fmt: skip
    assert derive.sum_to_max(total, strict).implies  # > 3 is >= 4 for whole counts


def test_proposing_again_keeps_an_identical_verified_spec(workspace, fake):
    """Re-running the parser must not demote a verified spec it would only repeat."""
    total, peak = weekly_pair(workspace, fake)
    verified = measurement.current(workspace, peak).spec_id
    result = op(workspace, operation="spec_propose", market=peak)
    assert result["proposals"][0]["spec_id"] == verified
    assert measurement.current(workspace, peak).status == "verified"
    assert derived(workspace, total)[0].verified_at


# --- round 1 review regressions ----------------------------------------------------------

HORMUZ = "portwatch:hormuz:transit_calls"


def manual(w: Workspace, mid: str, **fields) -> int:
    """Set and verify a manual spec quoting the market's whole first rules sentence."""
    text = measurement.current_rules(w, mid)[1].text
    base = dict(observable_key=HORMUZ, window_start="2026-05-11", window_end="2026-05-17",
                operator=">=", revision_policy="final_published", vessel_scope="tanker",
                rule_quote=text.split("\n")[0])  # fmt: skip
    sid = op(w, operation="spec_set", market=mid, spec=SpecFields(**{**base, **fields}))["spec_id"]
    return op(w, operation="spec_verify", spec_id=sid)["spec_id"]


def hormuz_pair(w: Workspace, fake: FakePublic, rounding: str | None) -> tuple[str, str]:
    total, peak = "960051", "960052"
    market(w, fake, total, "950113", question="Will 22 or more ships transit the Strait of "
           "Hormuz between May 11-May 17?")  # fmt: skip
    market(w, fake, peak, "950113", question="Will 4+ ships transit the Strait of Hormuz on any "
           "day between May 11-May 17?")  # fmt: skip
    manual(w, total, aggregation="SUM", threshold=22, rounding=rounding)
    manual(w, peak, aggregation="MAX", threshold=4, rounding=rounding)
    return total, peak


def test_r1_hormuz_weekly_total_and_peak_through_scenarios_and_hedge(workspace, fake):
    """Non-blocking item: pin the brief's Hormuz example itself."""
    total, peak = hormuz_pair(workspace, fake, None)
    assert [d.derived_rule for d in derived(workspace, total)] == ["sum_to_max"]
    assert len(op(workspace, operation="scenarios", market_ids=[total, peak])["scenarios"]) == 3
    for ask, arbitrage in ((0.5, True), (0.75, False)):
        book(fake, peak, "YES", asks=[(ask, 1000)])
        analysis = analyze_hedge(
            workspace, PrimaryInput(market=total, side="NO", shares=100, entry_price=0.30),
            candidates=[peak], fee_rate=0, sizing=SizingInput(mode="shares", value=100),
        )  # fmt: skip
        yes = next(c for c in analysis.candidates if c.market == peak and c.side == "YES")
        assert (yes.kind == "guaranteed_arbitrage") is arbitrage


def test_r1_rounded_counts_never_use_the_count_rules(workspace, fake):
    """Finding 1: seven days of 4 round to a total of 30 and a peak of 0 'to the nearest ten'."""
    total, peak = hormuz_pair(workspace, fake, "nearest ten")
    assert derived(workspace, total) == []
    assert len(op(workspace, operation="scenarios", market_ids=[total, peak])["scenarios"]) == 4
    [entry] = op(workspace, operation="specs", market_ids=[total])["specs"]
    assert "rounding" in entry["derivations"][0]["reason"]


def test_r1_event_proposal_keeps_specs_and_implications_consistent(workspace, fake):
    """Finding 2: a market without rules in the event no longer aborts half-way."""
    total, peak = "960011", "960012"
    raw = RULES["950101"]
    add_market_in_event(workspace, fake, total, {**raw, "question": raw["question"].replace(
        "175+", "22+")}, "860001")  # fmt: skip
    market(workspace, fake, peak, "950102", question="Will 4+ ships transit the Bab el-Mandeb "
           "Strait on any day week of November 30?")  # fmt: skip
    current = measurement.current(workspace, total)
    assert current is None
    fields = parse(raw["question"].replace("175+", "22+"), raw["description"], None).fields
    sid = op(workspace, operation="spec_set", market=total,
             spec=fields.model_copy(update={"window_start": "2026-11-30", "note": "manual"}))[
        "spec_id"]  # fmt: skip
    op(workspace, operation="spec_verify", spec_id=sid)
    propose_and_verify(workspace, peak)
    add_market(workspace, fake, yes_no_market("960013", "No rules?", description=None), "860001")
    result = op(workspace, operation="spec_propose", event="860001")
    by_market = {p["market_id"]: p for p in result["proposals"]}
    assert by_market["960013"]["spec_id"] is None and "no current rules" in by_market[
        "960013"]["reason"]  # fmt: skip
    assert "verified" in by_market[total]["reason"]  # a verified current spec is kept
    assert measurement.current(workspace, total).status == "verified"
    assert len(op(workspace, operation="scenarios", market_ids=[total, peak])["scenarios"]) == 3


def failing_history(monkeypatch, action: str) -> None:
    original = Store.history

    def history(self, market_id, act, detail):
        if act == action:
            raise sqlite3.OperationalError("database or disk is full")
        return original(self, market_id, act, detail)

    monkeypatch.setattr(Store, "history", history)


def test_r1_a_failed_sync_rolls_back_the_rules_change(workspace, fake, monkeypatch):
    """Finding 2: the refresh and its implication updates commit together or not at all."""
    total, peak = weekly_pair(workspace, fake)
    failing_history(monkeypatch, "derived_relationship_removed")
    with pytest.raises(sqlite3.OperationalError):
        market(workspace, fake, peak, "950102", description=RULES["950102"]["description"]
               + "\n\nAn added clarification.", question="Will 4+ ships transit the Bab "
               "el-Mandeb Strait on any day week of November 30?")  # fmt: skip
    [entry] = op(workspace, operation="specs", market_ids=[peak])["specs"]
    assert not entry["current"]["stale"]
    assert derived(workspace, total)[0].verified_at
    assert len(op(workspace, operation="scenarios", market_ids=[total, peak])["scenarios"]) == 3


def test_r1_a_failed_sync_rolls_back_the_spec_change(workspace, fake, monkeypatch):
    total, peak = weekly_pair(workspace, fake)
    failing_history(monkeypatch, "derived_relationship_removed")
    with pytest.raises(sqlite3.OperationalError):
        op(workspace, operation="spec_reject", spec_id=measurement.current(workspace, peak).spec_id)
    assert measurement.current(workspace, peak).status == "verified"
    assert derived(workspace, total)[0].verified_at


def test_r1_explicit_single_vessel_scopes_are_read_not_erased():
    """Finding 3: 'tanker ships' and 'container ships' are different scopes."""
    raw = RULES["950101"]
    listed = "container, dry bulk, roll-on/roll-off, general cargo, and tanker ships"
    assert listed in raw["description"]
    tanker = parse(raw["question"], raw["description"].replace(listed, "tanker ships"), None)
    other = RULES["950102"]
    container = parse(
        other["question"], other["description"].replace(listed, "container ships"), None
    )
    assert tanker.fields.vessel_scope == "tanker"
    assert container.fields.vessel_scope == "container"
    unread = parse(raw["question"], raw["description"].replace(listed, "most large ships"), None)
    assert unread.fields is None and "vessel" in unread.reason


def test_r1_invalid_dates_decline_with_a_reason(workspace, fake):
    raw = RULES["950101"]
    bad = raw["description"].replace("November 30, 2026", "November 31, 2026", 1)
    proposal = parse(raw["question"], bad, raw["startDate"])
    assert proposal.fields is None and "could not be read" in proposal.reason
    market(workspace, fake, "960001", "950101", description=bad)
    result = op(workspace, operation="spec_propose", market="960001")
    assert result["proposals"][0]["spec_id"] is None


def test_r1_user_implications_with_any_text_stay_the_users(workspace, fake):
    """Finding 4: ownership is a column, not the explanation's prefix."""
    total, peak = "960011", "960012"
    market(
        workspace,
        fake,
        total,
        "950101",
        question="Will 22+ ships transit the Bab el-Mandeb Strait week of November 30?",
    )
    market(workspace, fake, peak, "950102",
           question="Will 4+ ships transit the Bab el-Mandeb Strait on any day week of "
                    "November 30?")  # fmt: skip
    workspace.relate(total, peak, "implication", "derived: my weekly-count reasoning")
    [rel] = workspace.relationship_details(total)
    workspace.set_relationship_verified(rel.relationship_id, True)
    market(workspace, fake, peak, "950102", description=RULES["950102"]["description"] + " ",
           question="Will 4+ ships transit the Bab el-Mandeb Strait on any day week of "
                    "November 30?")  # fmt: skip
    [rel] = workspace.relationship_details(total)
    assert rel.verified_at and rel.derived_rule is None
    propose_and_verify(workspace, total)
    report = op(workspace, operation="spec_verify", spec_id=op(
        workspace, operation="spec_propose", market=peak)["proposals"][0]["spec_id"]
    )["derivations"]  # fmt: skip
    assert [c["rule"] for c in report["confirming"]] == ["sum_to_max"]
    [rel] = workspace.relationship_details(total)
    assert rel.verified_at and rel.explanation == "derived: my weekly-count reasoning"


def test_r1_pre_upgrade_relationships_are_user_owned(tmp_path, monkeypatch):
    path = tmp_path / "v4rel.sqlite3"
    with monkeypatch.context() as patch:
        patch.setattr(storage, "MIGRATIONS", storage.MIGRATIONS[:4])
        Store(path).close()
    with Store(path) as store:
        columns = {r["name"] for r in store.all("PRAGMA table_info(relationships)")}
        assert "derivation" in columns


def test_r1_derived_rows_leave_packet_v1_byte_identical(workspace, fake):
    """Finding 5: a verified pair derives a row; packets never show it."""
    total, peak = "960011", "960012"
    market(
        workspace,
        fake,
        total,
        "950101",
        question="Will 22+ ships transit the Bab el-Mandeb Strait week of November 30?",
    )
    market(workspace, fake, peak, "950102",
           question="Will 4+ ships transit the Bab el-Mandeb Strait on any day week of "
                    "November 30?")  # fmt: skip
    before = render(freeze(workspace, market=total, generated_at=AT))
    propose_and_verify(workspace, total)
    propose_and_verify(workspace, peak)
    assert derived(workspace, total)
    assert render(freeze(workspace, market=total, generated_at=AT)) == before


# --- round 2 review regressions ----------------------------------------------------------

LISTED = "container, dry bulk, roll-on/roll-off, general cargo, and tanker ships"


@pytest.mark.parametrize(
    "replacement",
    [
        "container, dry bulk, roll-on/roll-off, general cargo and tanker ships of at least "
        "50,000 deadweight tonnes",
        "tanker ships flagged in Panama",
        "container ships, excluding feeders",
    ],
)
def test_r2_a_qualified_vessel_scope_declines(replacement):
    """Round 2: a list followed by a restriction is not the bare list."""
    for fixture in ("950101", "950102"):
        raw = RULES[fixture]
        assert LISTED in raw["description"]
        proposal = parse(raw["question"], raw["description"].replace(LISTED, replacement), None)
        assert proposal.fields is None and "vessel scope" in proposal.reason


def test_r2_qualified_scope_keeps_all_four_scenarios(workspace, fake):
    total, peak = "960011", "960012"
    limited = ("container, dry bulk, roll-on/roll-off, general cargo and tanker ships of at "
               "least 50,000 deadweight tonnes")  # fmt: skip
    market(
        workspace,
        fake,
        total,
        "950101",
        question="Will 22+ ships transit the Bab el-Mandeb Strait week of November 30?",
    )
    market(workspace, fake, peak, "950102",
           description=RULES["950102"]["description"].replace(LISTED, limited),
           question="Will 4+ ships transit the Bab el-Mandeb Strait on any day week of "
                    "November 30?")  # fmt: skip
    propose_and_verify(workspace, total)
    result = op(workspace, operation="spec_propose", market=peak)["proposals"][0]
    assert result["spec_id"] is None and "vessel scope" in result["reason"]
    assert len(op(workspace, operation="scenarios", market_ids=[total, peak])["scenarios"]) == 4


def test_r2_a_populated_schema_four_upgrade_keeps_user_implications(tmp_path, fake):
    """Non-blocking: a verified 'derived: …' user row survives the upgrade and a sync."""
    path = tmp_path / "v4populated.sqlite3"
    total, peak = "960011", "960012"
    with Store(path) as store:
        w = Workspace(store, PublicClient(fake, fake, fake))
        market(
            w,
            fake,
            total,
            "950101",
            question="Will 22+ ships transit the Bab el-Mandeb Strait week of November 30?",
        )
        market(w, fake, peak, "950102", question="Will 4+ ships transit the Bab el-Mandeb "
               "Strait on any day week of November 30?")  # fmt: skip
    # Roll the file back to schema 4's shape, holding the user's verified row the way schema 4
    # stored it (no derivation column), then reopen so migration 5 runs on populated data.
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA user_version = 4")
        conn.execute("ALTER TABLE relationships DROP COLUMN derivation")
        conn.execute(
            "INSERT INTO relationships(from_market,to_market,kind,explanation,created_at,"
            "verified_at) VALUES (?,?,'implication','derived: my weekly-count reasoning','t',"
            "'2026-12-01T00:00:00+00:00')",
            (total, peak),
        )
        conn.execute("DROP TABLE measurement_specs")  # migration 5 re-creates it
        conn.execute("DROP TABLE hedge_studies")  # and migration 6 this one
        conn.execute("DROP VIEW observation_latest")  # and migration 7 these
        conn.execute("DROP VIEW observation_vintages")
        conn.execute("DROP TABLE observations")
        conn.execute("DROP TABLE observation_imports")
        conn.execute("DROP TABLE outcome_depth")  # migration 8
        conn.execute("DROP TABLE market_rewards")  # migration 9
        conn.execute("DROP TABLE refresh_manifests")  # migration 10
        conn.execute("DROP TABLE refresh_runs")
        conn.execute("DROP INDEX snapshots_by_market")
    with Store(path) as store:
        assert store.db.execute("PRAGMA user_version").fetchone()[0] == storage.MIGRATIONS[-1][0]
        w = Workspace(store, PublicClient(fake, fake, fake))
        propose_and_verify(w, total)
        report = op(w, operation="spec_verify", spec_id=op(
            w, operation="spec_propose", market=peak)["proposals"][0]["spec_id"]
        )["derivations"]  # fmt: skip
        assert [c["rule"] for c in report["confirming"]] == ["sum_to_max"]
        [rel] = w.relationship_details(total)
        assert rel.explanation == "derived: my weekly-count reasoning"
        assert rel.verified_at == "2026-12-01T00:00:00+00:00" and rel.derived_rule is None


# --- round 3 review regressions ----------------------------------------------------------

DAILY_END = "that IMF PortWatch publishes for each date."


@pytest.mark.parametrize(
    "fixture, anchor, extra",
    [
        ("950102", DAILY_END, " Only ships of at least 50,000 deadweight tonnes count toward "
         "this market."),
        ("950101", DAILY_END, " Vessels flagged in Panama are excluded."),
        ("950111", "tanker ships.", " Only tanker transits count for this market."),
        ("950122", "tanker ships.", "\n\nLNG carriers are not counted."),
        ("950142", "Ships not reported by IMF Portwatch will not be considered.",
         " Container ships under 1,000 TEU are excluded."),
    ],
)  # fmt: skip
def test_r3_a_restriction_in_any_later_sentence_declines(fixture, anchor, extra):
    """Round 3: every sentence about which ships count must be one the parser reads."""
    raw = RULES[fixture]
    assert anchor in raw["description"]
    text = raw["description"].replace(anchor, anchor + extra, 1)
    proposal = parse(raw["question"], text, raw["startDate"])
    assert proposal.fields is None and "vessel" in proposal.reason


def test_r3_separate_sentence_restriction_keeps_four_scenarios_and_true_loss(workspace, fake):
    total, peak = "960011", "960012"
    rules = RULES["950102"]["description"].replace(
        DAILY_END, DAILY_END + " Only ships of at least 50,000 deadweight tonnes count toward "
        "this market."
    )  # fmt: skip
    market(
        workspace,
        fake,
        total,
        "950101",
        question="Will 22+ ships transit the Bab el-Mandeb Strait week of November 30?",
    )
    market(workspace, fake, peak, "950102", description=rules,
           question="Will 4+ ships transit the Bab el-Mandeb Strait on any day week of "
                    "November 30?")  # fmt: skip
    propose_and_verify(workspace, total)
    proposal = op(workspace, operation="spec_propose", market=peak)["proposals"][0]
    assert proposal["spec_id"] is None and "vessel" in proposal["reason"]
    assert derived(workspace, total) == []
    assert len(op(workspace, operation="scenarios", market_ids=[total, peak])["scenarios"]) == 4
    book(fake, peak, "YES", asks=[(0.50, 1000)])
    result = op(workspace, operation="hedge", candidates=[peak], fee_rate=0,
                primary=dict(market=total, side="NO", shares=100, entry_price=0.30),
                sizing=dict(mode="shares", value=100))  # fmt: skip
    yes = next(c for c in result["candidates"] if c["side"] == "YES")
    assert yes["kind"] != "guaranteed_arbitrage" and yes["min_pnl"] == pytest.approx(-80)


# --- round 4 review regressions ----------------------------------------------------------


@pytest.mark.parametrize(
    "extra",
    [
        " Only northbound transits count toward this market.",
        " Only transits by Maersk count.",
        " Transits on public holidays are excluded.",
        "\n\nNote: the figure for the first date of the period is not used.",
    ],
)
def test_r4_any_unrecognised_sentence_declines(extra):
    """Round 4: a restriction without a vessel word is still a sentence the parser cannot read."""
    for fixture in ("950101", "950102", "950131", "950142"):
        raw = RULES[fixture]
        text = raw["description"].replace("\n\n", extra + "\n\n", 1)
        proposal = parse(raw["question"], text, raw["startDate"])
        assert proposal.fields is None, fixture
        assert "does not read" in proposal.reason


def test_r4_northbound_peak_keeps_four_scenarios_and_true_loss(workspace, fake):
    total, peak = "960011", "960012"
    rules = RULES["950102"]["description"].replace(
        DAILY_END, DAILY_END + " Only northbound transits count toward this market.", 1
    )
    market(
        workspace,
        fake,
        total,
        "950101",
        question="Will 22+ ships transit the Bab el-Mandeb Strait week of November 30?",
    )
    market(workspace, fake, peak, "950102", description=rules,
           question="Will 4+ ships transit the Bab el-Mandeb Strait on any day week of "
                    "November 30?")  # fmt: skip
    propose_and_verify(workspace, total)
    proposal = op(workspace, operation="spec_propose", market=peak)["proposals"][0]
    assert proposal["spec_id"] is None and "northbound" in proposal["reason"]
    assert len(op(workspace, operation="scenarios", market_ids=[total, peak])["scenarios"]) == 4
    book(fake, peak, "YES", asks=[(0.50, 1000)])
    result = op(workspace, operation="hedge", candidates=[peak], fee_rate=0,
                primary=dict(market=total, side="NO", shares=100, entry_price=0.30),
                sizing=dict(mode="shares", value=100))  # fmt: skip
    yes = next(c for c in result["candidates"] if c["side"] == "YES")
    assert yes["kind"] != "guaranteed_arbitrage" and yes["min_pnl"] == pytest.approx(-80)


def test_r4_every_real_fixture_reads_completely():
    """The allowlist covers the checked-in real texts: no supported fixture declines."""
    for fixture in EXPECTED:
        raw = RULES[fixture]
        assert parse(raw["question"], raw["description"], raw["startDate"]).fields, fixture


# --- round 5 review regressions ----------------------------------------------------------


def _override() -> str:
    return " Where " + RULES["950133"]["description"].rsplit(" Where ", 1)[1]


def test_r5_conflicting_rounding_clauses_decline():
    """Round 5: chart settlement plus an 'unrounded value will be used' override."""
    raw = RULES["950131"]
    proposal = parse(raw["question"], raw["description"] + _override(), raw["startDate"])
    assert proposal.fields is None and "rounding" in proposal.reason


def test_r5_conflicting_rounding_keeps_the_losing_scenario(workspace, fake):
    a, b = "960011", "960012"
    market(workspace, fake, a, "950131")
    market(workspace, fake, b, "950131", description=RULES["950131"]["description"] + _override())
    propose_and_verify(workspace, a)
    proposal = op(workspace, operation="spec_propose", market=b)["proposals"][0]
    assert proposal["spec_id"] is None and "rounding" in proposal["reason"]
    keys = [s["key"] for s in op(workspace, operation="scenarios", market_ids=[a, b])["scenarios"]]
    assert a in keys and len(keys) == 4  # A YES / B NO stays possible
    book(fake, b, "YES", asks=[(0.50, 1000)])
    result = op(workspace, operation="hedge", candidates=[b], fee_rate=0,
                primary=dict(market=a, side="NO", shares=100, entry_price=0.30),
                sizing=dict(mode="shares", value=100))  # fmt: skip
    yes = next(c for c in result["candidates"] if c["side"] == "YES")
    assert yes["kind"] != "guaranteed_arbitrage" and yes["min_pnl"] == pytest.approx(-80)


# --- round 6 review regressions ----------------------------------------------------------

HALF_UP = "Any more granular" + RULES["950132"]["description"].split(" Any more granular", 1)[1]


@pytest.mark.parametrize(
    "layout",
    [
        lambda d: d,
        lambda d: d.replace(". If the chart", ".\n\nIf the chart"),  # a paragraph break
        lambda d: d.replace(". If the chart", ".  If the chart"),  # two spaces
        lambda d: d.replace(" If the chart is unavailable, the downloadable figure, rounded to "
                            "the nearest whole number, will be used.", ""),  # settlement alone
    ],
)  # fmt: skip
def test_r6_chart_and_half_up_conflict_whatever_the_layout(layout):
    raw = RULES["950131"]
    text = layout(raw["description"])
    proposal = parse(raw["question"], text + " " + HALF_UP, raw["startDate"])
    assert proposal.fields is None and "rounding" in proposal.reason


def test_r6_chart_rounding_survives_a_paragraph_break():
    raw = RULES["950131"]
    text = raw["description"].replace(". If the chart", ".\n\nIf the chart")
    assert parse(raw["question"], text, raw["startDate"]).fields.rounding == "whole_number_chart"


def test_r6_paragraph_break_conflict_keeps_the_losing_scenario(workspace, fake):
    a, b = "960011", "960012"
    market(workspace, fake, a, "950131")
    split = RULES["950131"]["description"].replace(". If the chart", ".\n\nIf the chart")
    market(workspace, fake, b, "950131", description=split + " " + HALF_UP)
    propose_and_verify(workspace, a)
    proposal = op(workspace, operation="spec_propose", market=b)["proposals"][0]
    assert proposal["spec_id"] is None and "rounding" in proposal["reason"]
    keys = [s["key"] for s in op(workspace, operation="scenarios", market_ids=[a, b])["scenarios"]]
    assert a in keys and len(keys) == 4


# --- round 7 review regressions ----------------------------------------------------------


def retitle(w: Workspace, fake: FakePublic, mid: str, old: str, new: str) -> None:
    """A title-only Gamma correction, ingested like a refresh would."""
    raw = dict(fake.markets[mid])
    raw["question"] = raw["question"].replace(old, new)
    add_market(w, fake, raw)


def test_r7_a_title_correction_makes_the_spec_stale(workspace, fake):
    """Round 7: the threshold came from the title, so a new title must withdraw the spec."""
    total, peak = weekly_pair(workspace, fake)
    retitle(workspace, fake, peak, "4+", "5+")
    [entry] = op(workspace, operation="specs", market_ids=[peak])["specs"]
    assert entry["current"]["effective"] == "stale"
    assert "title" in entry["current"]["stale_reason"] and entry["current"]["identity_stale"]
    assert derived(workspace, total)[0].verified_at is None
    keys = [s["key"] for s in op(workspace, operation="scenarios",
                                 market_ids=[total, peak])["scenarios"]]  # fmt: skip
    assert total in keys and len(keys) == 4
    book(fake, peak, "YES", asks=[(0.50, 1000)])
    result = op(workspace, operation="hedge", candidates=[peak], fee_rate=0,
                primary=dict(market=total, side="NO", shares=100, entry_price=0.30),
                sizing=dict(mode="shares", value=100))  # fmt: skip
    yes = next(c for c in result["candidates"] if c["side"] == "YES")
    assert yes["kind"] != "guaranteed_arbitrage" and yes["min_pnl"] == pytest.approx(-80)


def test_r7_a_retitled_spec_needs_a_fresh_proposal(workspace, fake):
    total, peak = weekly_pair(workspace, fake)
    retitle(workspace, fake, peak, "4+", "5+")
    with pytest.raises(ValueError, match="title or trading start changed"):
        op(workspace, operation="spec_verify", spec_id=measurement.current(workspace, peak).spec_id)
    proposal = op(workspace, operation="spec_propose", market=peak)["proposals"][0]
    assert proposal["spec_id"] and measurement.current(workspace, peak).threshold == 5
    op(workspace, operation="spec_verify", spec_id=proposal["spec_id"])
    # >= 22 over 7 days only guarantees a day of 4, so >= 5 is not implied.
    assert all(d.verified_at is None for d in derived(workspace, total))


def test_r7_wrapped_boilerplate_still_reads():
    """Non-blocking: whitespace wrapping inside a known sentence changes nothing."""
    raw = RULES["950142"]
    sentence = "Revisions to previously published data points made within this market’s timeframe"
    assert sentence in raw["description"]
    wrapped = raw["description"].replace(sentence, sentence.replace(" made ", "\nmade "))
    before = parse(raw["question"], raw["description"], raw["startDate"]).fields
    after = parse(raw["question"], wrapped, raw["startDate"]).fields
    assert after == before


# --- round 8 review regressions ----------------------------------------------------------


def restart(w: Workspace, fake: FakePublic, mid: str, start: str) -> None:
    """A trading-start-only Gamma correction, ingested like a refresh would."""
    add_market(w, fake, {**fake.markets[mid], "startDate": start})


def containment_pair(w: Workspace, fake: FakePublic) -> tuple[str, str]:
    a, b = "960021", "960022"
    market(w, fake, a, "950141", question=REACH_60 + "January 31?",
           startDate="2026-12-10T00:00:00Z")  # fmt: skip
    market(w, fake, b, "950141", question=REACH_60 + "January 31?",
           startDate="2026-11-25T00:00:00Z")  # fmt: skip
    propose_and_verify(w, a)
    propose_and_verify(w, b)
    assert derived(w, a)[0].verified_at is not None  # a's later window implies b's
    return a, b


def test_r8_a_trading_start_correction_makes_the_spec_stale(workspace, fake):
    """Round 8: the window starts at trading start, so a new start withdraws the spec."""
    a, b = containment_pair(workspace, fake)
    restart(workspace, fake, b, "2026-12-20T00:00:00Z")
    current = op(workspace, operation="specs", market_ids=[b])["specs"][0]["current"]
    assert current["effective"] == "stale" and "trading start" in current["stale_reason"]
    assert current["identity_stale"]
    assert derived(workspace, a)[0].verified_at is None
    keys = [s["key"] for s in op(workspace, operation="scenarios", market_ids=[a, b])["scenarios"]]
    assert a in keys and len(keys) == 4
    book(fake, b, "YES", asks=[(0.50, 1000)])
    result = op(workspace, operation="hedge", candidates=[b], fee_rate=0,
                primary=dict(market=a, side="NO", shares=100, entry_price=0.30),
                sizing=dict(mode="shares", value=100))  # fmt: skip
    yes = next(c for c in result["candidates"] if c["side"] == "YES")
    assert yes["kind"] != "guaranteed_arbitrage" and yes["min_pnl"] == pytest.approx(-80)
    with pytest.raises(ValueError, match="trading start"):
        op(workspace, operation="spec_verify", spec_id=current["spec_id"])


def test_r8_propose_refreshes_a_stale_spec_with_identical_fields(workspace, fake):
    """Non-blocking: a title edit that changes no parsed field still gets a fresh row."""
    mid = "960031"
    market(workspace, fake, mid, "950142")
    old = propose_and_verify(workspace, mid)
    add_market(workspace, fake, {**fake.markets[mid],
                                 "question": fake.markets[mid]["question"] + " "})  # fmt: skip
    proposal = op(workspace, operation="spec_propose", market=mid)["proposals"][0]
    assert proposal["spec_id"] not in (None, old)
    op(workspace, operation="spec_verify", spec_id=proposal["spec_id"])
    assert measurement.view(workspace, measurement.current(workspace, mid)).effective == "verified"


# --- round 9 review regressions ----------------------------------------------------------


def test_r9_rejecting_an_identity_stale_spec_does_not_make_it_verifiable(workspace, fake):
    """Round 9: reject keeps the reviewed spec's identity, so verify is still refused."""
    a, b = containment_pair(workspace, fake)
    restart(workspace, fake, b, "2026-12-20T00:00:00Z")
    stale = op(workspace, operation="specs", market_ids=[b])["specs"][0]["current"]
    rejected = op(workspace, operation="spec_reject", spec_id=stale["spec_id"])
    with pytest.raises(ValueError, match="trading start"):
        op(workspace, operation="spec_verify", spec_id=rejected["spec_id"])
    assert derived(workspace, a)[0].verified_at is None
    keys = [s["key"] for s in op(workspace, operation="scenarios", market_ids=[a, b])["scenarios"]]
    assert a in keys and len(keys) == 4
    book(fake, b, "YES", asks=[(0.50, 1000)])
    result = op(workspace, operation="hedge", candidates=[b], fee_rate=0,
                primary=dict(market=a, side="NO", shares=100, entry_price=0.30),
                sizing=dict(mode="shares", value=100))  # fmt: skip
    yes = next(c for c in result["candidates"] if c["side"] == "YES")
    assert yes["kind"] != "guaranteed_arbitrage" and yes["min_pnl"] == pytest.approx(-80)


def test_r9_a_start_timestamp_reformat_keeps_the_spec_current(workspace, fake):
    """Non-blocking: only the date the parser reads binds the spec."""
    a, b = containment_pair(workspace, fake)
    restart(workspace, fake, b, "2026-11-25T08:30:00.000Z")
    assert measurement.view(workspace, measurement.current(workspace, b)).effective == "verified"
    assert derived(workspace, a)[0].verified_at is not None
    restart(workspace, fake, b, "2026-11-26T00:00:00Z")
    assert measurement.view(workspace, measurement.current(workspace, b)).identity_stale
