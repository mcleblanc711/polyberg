"""M05: research packet v2 (context), saved hedge studies and affected contracts.

The scene combines the M03 election pair, the M04 weekly specs, correlated shipping routes, a
causal agreement → normalization hypothesis, a catalyst, and central-bank markets that share a
manual observable.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import jsonschema
import pytest
from pydantic import ValidationError
from test_research_hedging import (
    AT,
    SECOND,
    THIRD,
    FakePublic,
    add_market,
    book,
    election,
    yes_no_market,
)
from test_research_specs import weekly_pair
from test_research_venues import T25, venued  # noqa: F401, F811  (fixture)

from polyberg.cli import main
from polyberg.research import storage
from polyberg.research.affected import affected
from polyberg.research.models import ResearchPacketV2, Source
from polyberg.research.packets import export_packet, freeze, load_frozen, render, verify_export
from polyberg.research.public import PublicClient
from polyberg.research.service import Request, dispatch
from polyberg.research.storage import Store
from polyberg.research.venues import links
from polyberg.research.workspace import Workspace

GOLDEN = Path(__file__).parent / "fixtures/research_packets/v1_scene.json"
SUEZ, BAB, AGREEMENT = "970001", "970002", "970003"
MARCH, JUNE, BEHAVIOUR = "980001", "980002", "980003"
SOURCE = "https://example.invalid/analysis"


@pytest.fixture
def fake():
    return FakePublic()


CLOCK_MODULES = ("workspace", "storage", "measurement", "derive", "models")


def pin_clock(monkeypatch) -> None:
    """Records carry creation times; a golden needs them fixed."""
    import importlib

    for name in CLOCK_MODULES:
        module = importlib.import_module(f"polyberg.research.{name}")
        monkeypatch.setattr(module, "utcnow", lambda: AT)


@pytest.fixture
def workspace(tmp_path, fake, monkeypatch):
    pin_clock(monkeypatch)
    with Store(tmp_path / "research.sqlite3") as store:
        fake.store = store
        yield Workspace(store, PublicClient(fake, fake, fake))


def op(w: Workspace, **request) -> dict:
    return dispatch(w, Request(**request))


def central_bank_spec(window_end: str) -> dict:
    return {
        "observable_key": "fed:target_range:upper_bound",
        "aggregation": "MIN",
        "window_end": window_end,
        "operator": "<",
        "threshold": 4.5,
        "revision_policy": "final_published",
        "vessel_scope": "not applicable",
        "rule_quote": "Synthetic rules.",
        "note": "manual observable shared by policy-rate markets",
    }


def scene(w: Workspace, fake: FakePublic) -> list[str]:
    """Every M05 fixture in one workspace; returns the market IDs in it."""
    election(w, fake)
    total, peak = weekly_pair(w, fake)
    add_market(w, fake, yes_no_market(SUEZ, "Suez Canal transits normal by March?"))
    add_market(w, fake, yes_no_market(BAB, "Bab el-Mandeb transits normal by March?"))
    add_market(w, fake, yes_no_market(AGREEMENT, "Red Sea diplomatic agreement by February?"))
    w.relate(SUEZ, BAB, "correlated", "Both routes respond to the same security risk", SOURCE)
    w.relate(AGREEMENT, BAB, "causal", "An agreement may restore traffic", SOURCE)
    w.add_entry(
        SUEZ,
        "catalyst",
        "Naval escort review due 2027-01-15",
        [Source(url="https://example.invalid/escort", published_at="2026-12-01T00:00:00Z")],
    )
    add_market(w, fake, yes_no_market(MARCH, "Fed upper bound below 4.5% after March?"))
    add_market(w, fake, yes_no_market(JUNE, "Fed upper bound below 4.5% after June?"))
    add_market(w, fake, yes_no_market(BEHAVIOUR, "Fed signals cuts at December meeting?"))
    op(w, operation="spec_set", market=MARCH, spec=central_bank_spec("2027-03-31"))
    op(w, operation="spec_set", market=JUNE, spec=central_bank_spec("2027-06-30"))
    w.relate(MARCH, JUNE, "implication", "Rates below 4.5% after March stay so by June", SOURCE)
    rid = next(d.relationship_id for d in w.relationship_details(MARCH) if d.to_market == JUNE)
    w.set_relationship_verified(rid, True)
    w.relate(BEHAVIOUR, MARCH, "implication", "Behavioural: signals usually precede cuts")
    for mid in (SUEZ, BAB, MARCH):
        book(fake, mid, "YES", asks=[(0.4, 500)], bids=[(0.38, 500)])
    return [THIRD, SECOND, total, peak, SUEZ, BAB, AGREEMENT, MARCH, JUNE, BEHAVIOUR]


def digests(files: dict[str, str]) -> dict[str, str]:
    return {name: hashlib.sha256(text.encode()).hexdigest() for name, text in sorted(files.items())}


def test_v1_packet_is_byte_identical_to_before_m05(workspace, fake):
    """The golden was written by the code before M05 (feat/m04-measurement-specs, 3b2e92e)."""
    ids = scene(workspace, fake)
    frozen = freeze(workspace, market_ids=ids, generated_at=AT)
    assert frozen.packet.schema_version == "polyberg_research_packet_v1"
    assert {"packet_id": frozen.packet_id, "files": digests(render(frozen))} == json.loads(
        GOLDEN.read_text(encoding="utf-8")
    )


# --- helpers ----------------------------------------------------------------------------


def v2(w: Workspace, ids: list[str]):
    return freeze(w, market_ids=ids, generated_at=AT, context=True)


def all_text(frozen) -> str:
    return "\n".join(render(frozen).values())


def scenario_count(w: Workspace, ids: list[str]) -> int:
    return len(op(w, operation="scenarios", market_ids=ids)["scenarios"])


# --- packet v2: shape, schema, export ---------------------------------------------------


def test_v2_carries_v1_unchanged_plus_context_and_matches_its_schema(workspace, fake):
    ids = scene(workspace, fake)
    one = freeze(workspace, market_ids=ids, generated_at=AT)
    two = v2(workspace, ids)
    data = two.packet.model_dump(mode="json")
    assert list(data)[:-1] == list(one.packet.model_dump(mode="json"))
    assert list(data)[-1] == "context"
    first = {k: v for k, v in data.items() if k not in ("schema_version", "context")}
    assert first == {k: v for k, v in one.packet.model_dump(mode="json").items()
                     if k != "schema_version"}  # fmt: skip
    assert data["schema_version"] == "polyberg_research_packet_v2"
    schema = json.loads(Path("schemas/research_packet_v2.schema.json").read_text(encoding="utf-8"))
    assert schema == ResearchPacketV2.model_json_schema()
    jsonschema.Draft202012Validator(schema).validate(data)
    data["context"]["constraints"][0]["wallet"] = "x"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(data, schema)


def test_v2_export_round_trips_and_load_reads_either_version(workspace, fake, tmp_path):
    ids = scene(workspace, fake)
    for context in (False, True):
        frozen = freeze(workspace, market_ids=ids, generated_at=AT, context=context)
        exported = export_packet(workspace, frozen, tmp_path / "exports")
        manifest = verify_export(Path(exported["directory"]))
        assert manifest["packet_id"] == frozen.packet_id
        assert load_frozen(workspace, frozen.packet_id) == frozen
    v2_dir = tmp_path / "exports" / v2(workspace, ids).packet_id
    shared = v2_dir / "shared.md"
    shared.write_text(shared.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(ValueError):
        verify_export(v2_dir)


def test_packet_id_changes_with_any_context_input_and_is_stable_otherwise(workspace, fake):
    ids = [SUEZ, BAB]
    scene(workspace, fake)
    first = v2(workspace, ids).packet_id
    assert v2(workspace, ids).packet_id == first
    v1_before = freeze(workspace, market_ids=ids, generated_at=AT).packet_id
    # A catalyst on a related, unselected market changes only the v2 context.
    workspace.add_entry(AGREEMENT, "catalyst", "Talks scheduled", [])
    second = v2(workspace, ids).packet_id
    assert second != first
    assert freeze(workspace, market_ids=ids, generated_at=AT).packet_id == v1_before
    workspace.relate(SUEZ, MARCH, "same_topic", "Both priced off risk sentiment")
    assert v2(workspace, ids).packet_id not in (first, second)


def test_freeze_with_context_reads_no_network_and_writes_only_the_snapshot(workspace, fake):
    ids = scene(workspace, fake)
    calls = len(fake.calls)
    before = workspace.store.one("SELECT count(*) AS n FROM packet_snapshots")["n"]
    v2(workspace, ids)
    assert len(fake.calls) == calls
    assert workspace.store.one("SELECT count(*) AS n FROM packet_snapshots")["n"] == before + 1


# --- acceptance scenarios ---------------------------------------------------------------


def test_correlated_routes_are_context_and_keep_four_scenarios(workspace, fake):
    scene(workspace, fake)
    context = v2(workspace, [SUEZ, BAB]).packet.context
    assert context.constraints == []
    [item] = context.relationships.probabilistic
    assert (item.kind, item.from_market, item.to_market) == ("correlated", SUEZ, BAB)
    assert item.explanation == "Both routes respond to the same security risk"
    assert (
        item.source_url == SOURCE and item.reason == "probabilistic relationships never constrain"
    )
    assert scenario_count(workspace, [SUEZ, BAB]) == 4
    body = render(v2(workspace, [SUEZ, BAB]))["shared.md"]
    section = body.split("## Context relationships (not constraints)")[1].split("\n## ")[0]
    assert "(correlated; probabilistic relationships never constrain)" in section
    assert f"Source: {SOURCE}" in section


def test_agreement_to_normalization_is_a_hypothesis_with_four_scenarios(workspace, fake):
    scene(workspace, fake)
    frozen = v2(workspace, [AGREEMENT, BAB])
    [item] = frozen.packet.context.relationships.hypothesis
    assert (item.kind, item.from_market, item.to_market) == ("causal", AGREEMENT, BAB)
    assert scenario_count(workspace, [AGREEMENT, BAB]) == 4
    body = render(frozen)["shared.md"]
    assert "### Hypothesis" in body and f"{AGREEMENT} → {BAB} (causal;" in body
    assert "context relationships are hypotheses" in render(frozen)["claude.md"]


def test_central_bank_siblings_and_only_verified_implications_prune(workspace, fake):
    scene(workspace, fake)
    ids = [MARCH, JUNE, BEHAVIOUR]
    context = v2(workspace, ids).packet.context
    [group] = context.observables
    assert group.observable_key == "fed:target_range:upper_bound"
    assert [(m.market_id, m.selected) for m in group.markets] == [(MARCH, True), (JUNE, True)]
    assert [c.members for c in context.constraints] == [[MARCH, JUNE]]
    [unverified] = context.relationships.deterministic
    assert (unverified.from_market, unverified.reason) == (BEHAVIOUR, "unverified")
    assert scenario_count(workspace, ids) == 6  # March ⇒ June removes 2 of 8; behaviour none


def test_specs_carry_stale_flags_and_related_markets_their_quotes(workspace, fake):
    ids = scene(workspace, fake)
    total, peak = ids[2], ids[3]
    context = v2(workspace, [total, SUEZ]).packet.context
    [spec] = context.specs
    assert (spec.market_id, spec.effective, spec.stale) == (total, "verified", False)
    related = {m.market_id: m for m in context.related_markets}
    assert set(related) == {peak, BAB}
    assert [lk.kind for lk in related[peak].links] == ["implication", "shared_observable"]
    bab = related[BAB]
    assert bab.retrieved_at == AT and bab.quotes
    assert [(lk.selected_market, lk.kind, lk.verified) for lk in bab.links] == [
        (SUEZ, "correlated", False)
    ]
    assert [(c.market_id, c.text) for c in context.catalysts] == [
        (SUEZ, "Naval escort review due 2027-01-15")
    ]


def test_v2_sections_have_fixed_headings_in_order_and_say_none(workspace, fake):
    add_market(workspace, fake, yes_no_market("990100", "A lone market?"))
    body = render(v2(workspace, ["990100"]))["shared.md"]
    headings = [
        "## Verified constraints",
        "## Context relationships (not constraints)",
        "## Measurement specs and shared observables",
        "## Related markets",
        "## Catalysts",
        "## Saved hedge studies",
        "## Other venues (information only)",
        "## Complete evidence and provenance",
    ]
    positions = [body.index(h) for h in headings]
    assert positions == sorted(positions)
    for start, end in zip(headings, headings[1:-1] + [headings[-1]], strict=False):
        if start == end:
            continue
        assert "\nnone\n" in body[body.index(start) : body.index(end)]
    assert body.index("## A lone market?") < positions[0]


def test_v2_instructions_ask_the_eight_questions_and_v1_does_not(workspace, fake):
    ids = scene(workspace, fake)
    two = render(v2(workspace, ids))
    one = render(freeze(workspace, market_ids=ids, generated_at=AT))
    for target in ("gpt.md", "claude.md"):
        assert "8. Is there hidden concentration?" in two[target]
        assert "Which related contracts pay under those failures?" in two[target]
        assert "hidden concentration" not in one[target]


# --- saved hedge studies ----------------------------------------------------------------


def save_study(w: Workspace, note: str | None = "baseline study") -> dict:
    return op(
        w,
        operation="hedge_save",
        primary=dict(market=THIRD, side="YES", shares=100, entry_price=0.6),
        candidates=[SECOND],
        sizing=dict(mode="shares", value=100),
        fee_rate=0,
        text=note,
    )


def test_saved_studies_are_stored_immutable_and_rendered_with_uncovered(workspace, fake):
    scene(workspace, fake)
    saved = save_study(workspace)
    [stored] = op(workspace, operation="hedge_studies", market=THIRD)["studies"]
    assert stored["summary"]["study_id"] == saved["study_id"]
    assert stored["result"] == saved["result"]
    assert stored["inputs"]["primary"]["market"] == THIRD
    for statement in ("UPDATE hedge_studies SET note='x'", "DELETE FROM hedge_studies"):
        with pytest.raises(sqlite3.IntegrityError, match="Immutable research record"):
            workspace.db.execute(statement)
    frozen = v2(workspace, [THIRD])
    [study] = frozen.packet.context.hedge_studies
    candidate = next(
        c for c in saved["result"]["candidates"] if c["market"] == SECOND and c["side"] == "YES"
    )
    yes = next(c for c in study.candidates if c.market == SECOND and c.side == "YES")
    assert yes.uncovered == candidate["uncovered"] and yes.uncovered
    body = render(frozen)["shared.md"]
    section = body.split("## Saved hedge studies")[1].split("\n## ")[0]
    assert f"### Study {saved['study_id']} on {THIRD} — baseline study" in section
    labels = {row["key"]: row["label"] for row in candidate["scenarios"]}
    assert yes.uncovered_labels == [labels[key] for key in yes.uncovered]
    shown = "; ".join(
        f"{lb} [{k}]" for lb, k in zip(yes.uncovered_labels, yes.uncovered, strict=True)
    )
    assert f"uncovered scenarios: {shown}" in section
    history = op(workspace, operation="history", market=THIRD)["history"]
    assert history[-1]["action"] == "hedge_study_saved"


def test_a_resave_is_a_new_study_and_a_tampered_result_is_refused(workspace, fake):
    scene(workspace, fake)
    first = save_study(workspace)["study_id"]
    second = save_study(workspace, None)["study_id"]
    assert second == first + 1
    workspace.db.execute("DROP TRIGGER immutable_hedge_studies_update")
    workspace.db.execute("UPDATE hedge_studies SET result='{}' WHERE study_id=?", (first,))
    with pytest.raises(ValueError, match="does not match its hash"):
        op(workspace, operation="hedge_studies", market=THIRD)
    with pytest.raises(ValueError, match="does not match its hash"):
        v2(workspace, [THIRD])


def test_version_five_database_upgrades_to_six(tmp_path, monkeypatch):
    path = tmp_path / "v5.sqlite3"
    with monkeypatch.context() as patch:
        patch.setattr(storage, "MIGRATIONS", storage.MIGRATIONS[:5])
        Store(path).close()
    with Store(path) as store:
        assert store.db.execute("PRAGMA user_version").fetchone()[0] == storage.MIGRATIONS[-1][0]
        columns = {r["name"] for r in store.all("PRAGMA table_info(hedge_studies)")}
        assert columns == {"study_id", "market_id", "inputs", "result", "result_sha256",
                           "computed_at", "note"}  # fmt: skip


# --- affected contracts -----------------------------------------------------------------

CHAIN = ["990001", "990002", "990003", "990004"]


def chain(w: Workspace, fake: FakePublic) -> None:
    """990001 —related— 990002 —causal→ 990003 —same_topic— 990004, plus 990003 → 990001."""
    for mid in CHAIN:
        add_market(w, fake, yes_no_market(mid, f"Chain market {mid}?"))
    w.relate(CHAIN[0], CHAIN[1], "related", "one")
    w.relate(CHAIN[1], CHAIN[2], "causal", "two")
    w.relate(CHAIN[2], CHAIN[3], "same_topic", "three")
    w.relate(CHAIN[2], CHAIN[0], "prerequisite", "cycle back")


def reached(result: dict) -> dict[str, list[tuple[str, str, str]]]:
    return {a["market_id"]: [(s["from"], s["to"], s["kind"]) for s in a["path"]]
            for a in result["affected"]}  # fmt: skip


def test_affected_follows_every_class_to_the_depth_and_ends_on_cycles(workspace, fake):
    chain(workspace, fake)
    one = op(workspace, operation="affected", market=CHAIN[0], depth=1)
    assert reached(one) == {
        CHAIN[1]: [(CHAIN[0], CHAIN[1], "related")],
        CHAIN[2]: [(CHAIN[0], CHAIN[2], "prerequisite")],
    }
    default = op(workspace, operation="affected", market=CHAIN[0])
    assert default["depth"] == 2
    assert reached(default)[CHAIN[3]] == [
        (CHAIN[0], CHAIN[2], "prerequisite"),
        (CHAIN[2], CHAIN[3], "same_topic"),
    ]
    first = default["affected"][0]["path"][0]
    assert (first["relationship_class"], first["direction"]) == ("context", "forward")
    from_end = op(workspace, operation="affected", market=CHAIN[3], depth=3)
    assert [a["distance"] for a in from_end["affected"]] == [1, 2, 2]
    assert [s["direction"] for s in from_end["affected"][1]["path"]] == ["reverse", "forward"]
    assert CHAIN[3] not in reached(from_end)


def test_affected_reaches_a_three_hop_market_only_at_depth_three(workspace, fake):
    line = ["991001", "991002", "991003", "991004"]
    for mid in line:
        add_market(workspace, fake, yes_no_market(mid, f"Line market {mid}?"))
    for a, b, kind in zip(line, line[1:], ["related", "correlated", "causal"], strict=False):
        workspace.relate(a, b, kind, kind)
    assert line[3] not in reached(op(workspace, operation="affected", market=line[0], depth=2))
    three = op(workspace, operation="affected", market=line[0], depth=3)
    assert reached(three)[line[3]] == [
        (line[0], line[1], "related"),
        (line[1], line[2], "correlated"),
        (line[2], line[3], "causal"),
    ]
    assert [a["distance"] for a in three["affected"]] == [1, 2, 3]


def test_affected_skips_withdrawn_derived_implications(workspace, fake):
    chain(workspace, fake)
    workspace.db.execute(
        "INSERT INTO relationships(from_market,to_market,kind,explanation,created_at,derivation)"
        " VALUES (?,?,'implication','derived and withdrawn',?,'max_to_sum:1,2')",
        (CHAIN[3], CHAIN[0], AT),
    )
    paths = reached(op(workspace, operation="affected", market=CHAIN[3], depth=1))
    assert paths == {CHAIN[2]: [(CHAIN[3], CHAIN[2], "same_topic")]}


def test_affected_depth_is_bounded(workspace, fake):
    chain(workspace, fake)
    for depth in (0, 4):
        with pytest.raises(ValidationError):
            Request(operation="affected", market=CHAIN[0], depth=depth)
        with pytest.raises(ValueError, match="between 1 and 3"):
            affected(workspace, CHAIN[0], depth)


def test_affected_follows_shared_observables(workspace, fake):
    scene(workspace, fake)
    paths = reached(op(workspace, operation="affected", market=JUNE, depth=1))
    assert paths == {MARCH: [(JUNE, MARCH, "implication")]}
    op(workspace, operation="spec_set", market=BEHAVIOUR, spec=central_bank_spec("2026-12-31"))
    paths = reached(op(workspace, operation="affected", market=JUNE, depth=1))
    assert paths[BEHAVIOUR] == [(JUNE, BEHAVIOUR, "shared_observable")]


# --- isolation and CLI ------------------------------------------------------------------


def test_v2_packets_and_studies_carry_no_account_shaped_keys(workspace, fake):
    ids = scene(workspace, fake)
    save_study(workspace)
    text = all_text(v2(workspace, ids))
    for forbidden in ['"wallet"', '"positions"', '"open_orders"', '"balance"', '"position"']:
        assert forbidden not in text
    stored = workspace.store.all("SELECT inputs, result FROM hedge_studies")
    for row in stored:
        for forbidden in ['"positions"', '"balance"', '"wallet"']:
            assert forbidden not in row["inputs"] + row["result"]


def test_v2_venues_are_cached_information_only(venued):  # noqa: F811
    w, adjacent, _ = venued
    links.link(w, "900001", "kalshi", T25, relation="same", orientation="same")
    calls = len(adjacent.calls)
    frozen = freeze(w, market="900001", generated_at=AT, context=True)
    assert len(adjacent.calls) == calls
    [venue] = frozen.packet.context.venues
    link = venue.comparison.link
    assert (link.venue, link.relation, venue.information_only) == ("kalshi", "same", True)
    assert venue.comparison.gap_pp == 4.0
    body = render(frozen)["shared.md"]
    assert "## Other venues (information only)" in body and f"↔ kalshi {T25}" in body


def test_cli_builds_v2_saves_studies_and_lists_affected(workspace, fake, tmp_path, capsys):
    ids = scene(workspace, fake)
    db = ["--db", str(workspace.store.path)]
    assert main([*db, "research", "affected", SUEZ, "--depth", "1"]) == 0
    assert json.loads(capsys.readouterr().out)["affected"][0]["market_id"] == BAB
    assert (
        main(
            [
                *db,
                "research",
                "hedge-save",
                THIRD,
                "--side",
                "YES",
                "--shares",
                "100",
                "--entry-price",
                "0.6",
                "--candidate",
                SECOND,
                "--sizing",
                "shares",
                "--size",
                "100",
                "--fee-rate",
                "0",
                "--note",
                "cli",
            ]
        )  # fmt: skip
        == 0
    )
    assert json.loads(capsys.readouterr().out)["study_id"] == 1
    assert main([*db, "research", "hedge-studies", THIRD]) == 0
    assert json.loads(capsys.readouterr().out)["studies"][0]["summary"]["note"] == "cli"
    out = tmp_path / "packets"
    assert main([*db, "packet", "build", "--market", ids[0], "--context",
                 "--output-dir", str(out)]) == 0  # fmt: skip
    result = json.loads(capsys.readouterr().out)
    assert result["packet"]["schema_version"] == "polyberg_research_packet_v2"
    assert main([*db, "packet", "build", "--market", ids[0], "--output-dir", str(out)]) == 0
    assert json.loads(capsys.readouterr().out)["packet"]["schema_version"].endswith("_v1")


# --- round 1 review regressions ---------------------------------------------------------


def test_r1_a_study_refuses_probability_keys_that_name_no_scenario(workspace, fake):
    """Round 1: an account-shaped (or any unknown) probability key is never stored."""
    scene(workspace, fake)
    for probabilities in ({"balance": 0.5}, {"none": 0.5, "wallet": 0.1}):
        with pytest.raises(ValueError, match="name no scenario"):
            op(
                workspace,
                operation="hedge_save",
                primary=dict(market=THIRD, side="YES", shares=100, entry_price=0.6),
                candidates=[SECOND],
                sizing=dict(mode="shares", value=100),
                fee_rate=0,
                scenario_probabilities=probabilities,
            )
    assert workspace.store.one("SELECT count(*) AS n FROM hedge_studies")["n"] == 0
    saved = op(
        workspace,
        operation="hedge_save",
        primary=dict(market=THIRD, side="YES", shares=100, entry_price=0.6),
        candidates=[SECOND],
        sizing=dict(mode="shares", value=100),
        fee_rate=0,
        scenario_probabilities={"none": 0.5, THIRD: 0.3, SECOND: 0.2},
    )
    [stored] = op(workspace, operation="hedge_studies", market=THIRD)["studies"]
    assert stored["summary"]["study_id"] == saved["study_id"]
    assert stored["inputs"]["scenario_probabilities"] == {"none": 0.5, THIRD: 0.3, SECOND: 0.2}


def test_r1_v2_venues_carry_the_link_and_its_rule_provenance(venued, monkeypatch):  # noqa: F811
    """Round 1: the confirmed link and the cached comparison's rules reach the packet."""
    from test_research_venues import SEARCH, adjacent_detail

    w, adjacent, _ = venued
    monkeypatch.setattr(links, "utcnow", lambda: AT)
    links.link(w, "900001", "kalshi", T25, relation="same", orientation="same", note="same week")
    before = freeze(w, market="900001", generated_at=AT, context=True)
    [venue] = before.packet.context.venues
    comparison = venue.comparison
    assert (comparison.link.external_id, comparison.link.external_outcome) == (T25, "yes")
    assert comparison.rules is not None and not comparison.rules_changed_since_link
    changed = "Resolves Yes if the final audit confirms the threshold."
    adjacent.routes[f"{SEARCH}/kalshi:{T25}"] = adjacent_detail(rules_primary=changed)
    links.compare(w, "900001", refetch=True)
    calls = len(adjacent.calls)
    after = freeze(w, market="900001", generated_at=AT, context=True)
    assert len(adjacent.calls) == calls  # freeze reads the cache only
    assert after.packet_id != before.packet_id
    [venue] = after.packet.context.venues
    assert venue.comparison.rules_changed_since_link
    assert venue.comparison.rules.primary == changed
    files = render(after)
    assert T25 in files["canonical.json"]
    body = files["shared.md"].split("## Other venues (information only)")[1].split("\n## ")[0]
    assert f"kalshi {T25} outcome yes" in body
    assert "the rules changed since the link was confirmed" in body
    assert changed in body and "Note: same week" in body
