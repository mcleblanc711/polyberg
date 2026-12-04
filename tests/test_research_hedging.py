"""M03: verified relationships as constraints, executable prices and the hedge explorer.

All markets, events and books are synthetic, with invented IDs. Nothing touches the network.
"""

from __future__ import annotations

import copy
import io
import json
import re
import sqlite3
import sys

import pytest
from pydantic import ValidationError

from polyberg.cli import main
from polyberg.research import storage
from polyberg.research.constraints import build_constraints, scenario_key, scenario_space
from polyberg.research.execution import FeeTerms, shares_for_budget, vwap_for_shares
from polyberg.research.hedging import PrimaryInput, SizingInput, analyze_hedge
from polyberg.research.models import BookLevel, Discovery, EventFlags
from polyberg.research.packets import freeze, render
from polyberg.research.public import PublicClient, normalize_event, normalize_market
from polyberg.research.service import Request, dispatch
from polyberg.research.storage import Store
from polyberg.research.workspace import Workspace

AT = "2026-12-04T12:00:00+00:00"
THIRD, SECOND = "910003", "910002"


def yes_no_market(mid: str, question: str, **extra) -> dict:
    return {
        "id": mid,
        "slug": f"synthetic-{mid}",
        "question": question,
        "conditionId": "0x" + f"{int(mid):064x}",
        "active": True,
        "closed": False,
        "version": "v1",
        "outcomes": '["Yes", "No"]',
        "clobTokenIds": f'["{mid}1", "{mid}0"]',
        "outcomePrices": '["0.5", "0.5"]',
        "description": "Synthetic rules.",
        **extra,
    }


def levels(*pairs: tuple[float, float]) -> list[dict]:
    return [{"price": str(p), "size": str(s)} for p, s in pairs]


class FakePublic:
    """Gamma and CLOB in one: markets by ID, events by ID, books by token."""

    def __init__(self) -> None:
        self.markets: dict[str, dict] = {}
        self.events: dict[str, dict] = {}
        self.books: dict[str, dict] = {}
        self.store: Store | None = None
        self.calls: list[str] = []

    def get_json(self, path, params=None, headers=None):
        if self.store is not None:
            assert not self.store.db.in_transaction, "Network called in a transaction"
        self.calls.append(path)
        if path == "/book":
            book = self.books.get(params["token_id"], {"bids": [], "asks": []})
            return {"asset_id": params["token_id"], "timestamp": "1793016000000", **book}
        if path.startswith("/markets/"):
            return copy.deepcopy(self.markets[path.split("/")[-1]])
        if path.startswith("/events/"):
            return copy.deepcopy(self.events[path.split("/")[-1]])
        raise AssertionError(f"Unexpected public endpoint: {path}")


@pytest.fixture
def fake():
    return FakePublic()


@pytest.fixture
def workspace(tmp_path, fake):
    with Store(tmp_path / "research.sqlite3") as store:
        fake.store = store
        yield Workspace(store, PublicClient(fake, fake, fake))


def add_market(w: Workspace, fake: FakePublic, raw: dict, event_id: str | None = None) -> None:
    fake.markets[raw["id"]] = raw
    w.ingest(Discovery(markets=[normalize_market(raw, AT, event_id)]))


def add_event(
    w: Workspace,
    fake: FakePublic,
    event_id: str,
    markets: list[dict],
    *,
    neg_risk: bool | None = True,
    augmented: bool | None = False,
    ingest: int | None = None,
) -> None:
    raw = {
        "id": event_id,
        "slug": f"event-{event_id}",
        "title": f"Event {event_id}",
        "markets": markets,
        "negRisk": neg_risk,
        "negRiskAugmented": augmented,
    }
    fake.events[event_id] = raw
    for market in markets:
        fake.markets[market["id"]] = market
    event, collected = normalize_event(raw, AT)
    collected = collected[:ingest]  # an event whose markets are not all in the workspace
    flags = EventFlags(event_id=event_id, neg_risk=neg_risk, neg_risk_augmented=augmented)
    w.ingest(Discovery(events=[event], markets=collected, event_flags=[flags]))


def book(fake: FakePublic, mid: str, side: str, *, bids=(), asks=()) -> None:
    token = f"{mid}1" if side == "YES" else f"{mid}0"
    fake.books[token] = {"bids": levels(*bids), "asks": levels(*asks)}


def election(w: Workspace, fake: FakePublic, *, verified: bool = True) -> int:
    """'Party finishes 3rd' and '2nd', in different events, mutually exclusive."""
    add_market(w, fake, yes_no_market(THIRD, "Party finishes 3rd?"), None)
    add_market(w, fake, yes_no_market(SECOND, "Party finishes 2nd?"), None)
    w.relate(THIRD, SECOND, "mutually_exclusive", "A party has one finishing place")
    rid = w.relationship_details(THIRD)[0].relationship_id
    if verified:
        w.set_relationship_verified(rid, True)
    book(fake, THIRD, "YES", bids=[(0.58, 1000)])
    book(fake, SECOND, "YES", asks=[(0.05, 60), (0.2, 1000)])
    return rid


PRIMARY = PrimaryInput(market=THIRD, side="YES", shares=100, entry_price=0.60)


def candidate(analysis, market, side="YES"):
    return next(c for c in analysis.candidates if c.market == market and c.side == side)


# --- storage, schema 4 ----------------------------------------------------------------


def test_version_three_database_upgrades_to_four_and_reopens_without_writes(tmp_path, monkeypatch):
    path = tmp_path / "v3.sqlite3"
    with monkeypatch.context() as patch:
        patch.setattr(storage, "MIGRATIONS", storage.MIGRATIONS[:3])
        Store(path).close()
    with Store(path) as store:
        assert store.db.execute("PRAGMA user_version").fetchone()[0] == storage.MIGRATIONS[-1][0]
        columns = {r["name"] for r in store.all("PRAGMA table_info(relationships)")}
        assert "verified_at" in columns
        columns = {r["name"] for r in store.all("PRAGMA table_info(events)")}
        assert {"neg_risk", "neg_risk_augmented"} <= columns
    before = path.stat().st_mtime_ns
    with Store(path):
        assert path.stat().st_mtime_ns == before


def test_failed_fourth_migration_rolls_back_to_version_three(tmp_path, monkeypatch):
    path = tmp_path / "broken4.sqlite3"
    first = storage.MIGRATIONS[:3]
    with monkeypatch.context() as patch:
        patch.setattr(storage, "MIGRATIONS", first)
        Store(path).close()
    monkeypatch.setattr(
        storage,
        "MIGRATIONS",
        [*first, (4, "ALTER TABLE relationships ADD COLUMN verified_at TEXT; BROKEN;")],
    )
    with pytest.raises(sqlite3.OperationalError):
        Store(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 3
        columns = {r[1] for r in conn.execute("PRAGMA table_info(relationships)")}
        assert "verified_at" not in columns


def test_event_refresh_records_neg_risk_flags_as_columns(workspace, fake):
    add_event(workspace, fake, "810001", [yes_no_market("910101", "A?")], augmented=None)
    assert workspace.event_flags("810001") == EventFlags(
        event_id="810001", neg_risk=True, neg_risk_augmented=None
    )
    data = workspace.store.one("SELECT data FROM events WHERE event_id='810001'")["data"]
    assert "neg_risk" not in data and "negRisk" not in data


def test_public_resolve_reads_neg_risk_only_from_full_event_retrievals(fake):
    fake.events["810002"] = {
        "id": "810002",
        "slug": "e",
        "title": "E",
        "negRisk": True,
        "negRiskAugmented": "yes",
        "markets": [yes_no_market("910201", "B?")],
    }
    discovery = PublicClient(fake, fake, fake).resolve("event:810002")
    assert discovery.event_flags == [
        EventFlags(event_id="810002", neg_risk=True, neg_risk_augmented=None)
    ]


# --- relationship verification ---------------------------------------------------------


def test_verify_unverify_history_and_reupsert_clears_verification(workspace, fake):
    rid = election(workspace, fake)
    detail = workspace.relationship_details(THIRD)[0]
    assert detail.verified_at is not None
    assert (detail.relationship_class, detail.role) == ("deterministic", "constraint")
    actions = [h["action"] for h in workspace.store.all("SELECT action FROM workspace_history")]
    assert actions.count("relationship_verified") == 2  # one row per market
    workspace.relate(SECOND, THIRD, "mutually_exclusive", "Re-stated")
    assert workspace.relationship_details(THIRD)[0].verified_at is None
    workspace.set_relationship_verified(rid, True)
    workspace.set_relationship_verified(rid, False)
    detail = workspace.relationship_details(THIRD)[0]
    assert (detail.verified_at, detail.role) == (None, "context")
    assert "relationship_unverified" in [
        h["action"] for h in workspace.store.all("SELECT action FROM workspace_history")
    ]


def test_only_deterministic_kinds_can_be_verified(workspace, fake):
    election(workspace, fake, verified=False)
    workspace.relate(THIRD, SECOND, "correlated", "Shared drivers")
    correlated = next(d for d in workspace.relationship_details(THIRD) if d.kind == "correlated")
    assert correlated.relationship_class == "probabilistic"
    with pytest.raises(ValueError, match="Only mutually_exclusive"):
        workspace.set_relationship_verified(correlated.relationship_id, True)
    with pytest.raises(ValueError, match="Unknown relationship"):
        workspace.set_relationship_verified(999, True)


def test_packet_v1_is_unchanged_by_verification_and_flags(workspace, fake):
    rid = election(workspace, fake, verified=False)
    for mid in (THIRD, SECOND):
        workspace.set_followed(mid, True)
    before = render(freeze(workspace, generated_at=AT))
    workspace.set_relationship_verified(rid, True)
    after = render(freeze(workspace, generated_at=AT))
    assert after == before
    for content in after.values():
        assert "verified_at" not in content and "relationship_class" not in content


def test_research_responses_carry_relationship_details(workspace, fake):
    election(workspace, fake)
    shown = dispatch(workspace, Request(operation="show", market=THIRD))
    (relationship,) = shown["relationships"]
    assert relationship["relationship_class"] == "deterministic"
    assert relationship["role"] == "constraint"
    assert relationship["verified_at"]
    listed = dispatch(workspace, Request(operation="list", all_markets=True))
    assert all("role" in r for m in listed["markets"] for r in m["relationships"])


# --- constraints ----------------------------------------------------------------------


def test_verified_kinds_map_to_constraints_and_others_are_context(workspace, fake):
    election(workspace, fake)
    add_market(workspace, fake, yes_no_market("910004", "Party finishes 4th?"))
    workspace.relate(THIRD, "910004", "exhaustive", "Fictional exhaustive pair")
    workspace.relate("910004", SECOND, "implication", "Fictional implication")
    workspace.relate(THIRD, "910004", "causal", "A hypothesis")
    for d in workspace.relationship_details("910004"):
        if d.kind in {"exhaustive", "implication"}:
            workspace.set_relationship_verified(d.relationship_id, True)
    result = build_constraints(workspace, [THIRD, SECOND, "910004"])
    kinds = {(c.kind, c.members) for c in result.constraints}
    assert kinds == {
        ("at_most_one", (SECOND, THIRD)),
        ("at_least_one", (THIRD, "910004")),
        ("implies", ("910004", SECOND)),
    }
    assert all(c.provenance.startswith("relationship ") for c in result.constraints)
    (context,) = result.context
    assert (context.kind, context.relationship_class) == ("causal", "hypothesis")
    assert "never constrain" in context.reason


def test_non_yes_no_markets_are_excluded_with_a_reason(workspace, fake):
    election(workspace, fake)
    bands = yes_no_market("910005", "Band market?", outcomes='["Above", "Below"]')
    add_market(workspace, fake, bands)
    workspace.relate(THIRD, "910005", "mutually_exclusive", "Not Yes/No")
    (rid,) = [d.relationship_id for d in workspace.relationship_details("910005")]
    workspace.set_relationship_verified(rid, True)
    result = build_constraints(workspace, [THIRD, "910005"])
    assert [(e.market_id, e.reason) for e in result.excluded] == [("910005", "not a Yes/No market")]
    # 910005 never constrains; THIRD's verified link to SECOND is followed (a chain).
    assert all("910005" not in c.members for c in result.constraints)
    assert result.contracts == [THIRD, SECOND]
    assert "Yes/No" in result.context[0].reason


@pytest.mark.parametrize(
    ("known", "augmented", "kind", "warning"),
    [
        (3, False, "exactly_one", None),
        (2, False, "at_most_one", "1 of its 3 markets"),
        (3, True, "at_most_one", "outcomes can still be added"),
    ],
)
def test_neg_risk_events(workspace, fake, known, augmented, kind, warning):
    members = [yes_no_market(f"92000{i}", f"Candidate {i} wins?") for i in range(3)]
    add_event(workspace, fake, "820000", members, augmented=augmented, ingest=known)
    result = build_constraints(workspace, ["920000"])
    (constraint,) = result.constraints
    assert constraint.kind == kind
    assert constraint.provenance == "event 820000 (neg-risk)"
    assert len(constraint.members) == known
    if warning:
        assert any(warning in w for w in result.warnings)
    else:
        assert result.warnings == []
    # The requested contract stays first; the event's other markets were added for "exactly one".
    assert result.contracts[0] == "920000" and len(result.contracts) == known


def test_scenario_space_follows_constraint_chains_through_unlegged_markets(workspace, fake):
    ids = ["930001", "930002", "930003"]
    for mid in ids:
        add_market(workspace, fake, yes_no_market(mid, f"Step {mid}?"))
    workspace.relate("930001", "930002", "implication", "a ⇒ x")
    workspace.relate("930002", "930003", "implication", "x ⇒ c")
    for d in workspace.relationship_details("930002"):
        workspace.set_relationship_verified(d.relationship_id, True)
    result = build_constraints(workspace, ids)
    space = scenario_space(result, ["930001", "930003"])
    assert {frozenset(s.yes) for s in space.scenarios} == {
        frozenset({"930001", "930003"}),
        frozenset({"930003"}),
        frozenset(),
    }


# --- execution ------------------------------------------------------------------------


def test_vwap_budget_fees_and_depth():
    asks = [
        BookLevel(price=0.4, size=10, cumulative=10),
        BookLevel(price=0.5, size=10, cumulative=20),
    ]
    fill = vwap_for_shares(asks, 15)
    assert (fill.shares, fill.average_price, fill.insufficient_depth) == (
        15,
        pytest.approx(0.4333333),
        False,
    )
    short = vwap_for_shares(asks, 25)
    assert (short.shares, short.insufficient_depth) == (20, True)
    fee = FeeTerms(rate=0.05)
    charged = vwap_for_shares(asks, 10, fee)
    assert charged.fees == pytest.approx(10 * 0.05 * 0.4 * 0.6)
    assert charged.cost == pytest.approx(4 + 0.12)
    budget = shares_for_budget(asks, charged.cost, fee)
    assert budget.shares == pytest.approx(10) and not budget.insufficient_depth
    assert shares_for_budget(asks, 100, fee).insufficient_depth


# --- the hedge explorer ---------------------------------------------------------------


def test_election_alternative_outcome_is_a_partial_hedge(workspace, fake):
    election(workspace, fake)
    analysis = analyze_hedge(workspace, PRIMARY, sizing=SizingInput(mode="shares", value=60))
    result = candidate(analysis, SECOND)
    assert [r.key for r in result.scenarios] == [THIRD, SECOND, "none"]
    assert [r.combined_lifetime for r in result.scenarios] == pytest.approx([37, -3, -63])
    assert [r.primary_lifetime for r in result.scenarios] == pytest.approx([40, -60, -60])
    assert result.kind == "partial_hedge"
    assert result.uncovered == ["none"] and result.covered == [SECOND]
    assert result.worst_case_change == pytest.approx(-3)
    assert result.hedge_cost == pytest.approx(3) and result.fill.average_price == pytest.approx(
        0.05
    )
    assert result.target_scenario == SECOND and result.target_pnl == pytest.approx(-3)
    assert result.primary_win_pnl == pytest.approx(37)
    # Covered loss reduction (60 → 3) per dollar spent.
    assert result.capital_efficiency == pytest.approx(57 / 3)
    # Incremental P&L is measured from today's exit value (100 at the 0.58 bid).
    assert [r.combined_incremental for r in result.scenarios] == pytest.approx([39, -1, -61])
    assert analysis.fees == "fees: assumed 0% (market payload carries no fee schedule)"
    assert [c.provenance for c in analysis.constraints][0].startswith("relationship ")
    names = [b.name for b in analysis.baselines]
    assert names == ["unchanged", "exit", "reduce"]
    exit_baseline = analysis.baselines[1]
    assert list(exit_baseline.pnl_by_scenario.values()) == pytest.approx([-2, -2])
    assert any("probabilities: not provided" in line for line in analysis.limitations)


def test_unverified_relationship_gives_four_scenarios_and_says_so(workspace, fake):
    election(workspace, fake, verified=False)
    analysis = analyze_hedge(workspace, PRIMARY, sizing=SizingInput(mode="shares", value=60))
    result = candidate(analysis, SECOND)
    assert len(result.scenarios) == 4
    assert any("all 4 combinations" in w for w in result.warnings)
    (context,) = analysis.context
    assert (context.kind, context.verified, context.reason) == (
        "mutually_exclusive",
        False,
        "unverified",
    )


def test_expected_values_only_with_probabilities(workspace, fake):
    election(workspace, fake)
    none = candidate(
        analyze_hedge(workspace, PRIMARY, sizing=SizingInput(mode="shares", value=60)), SECOND
    )
    assert none.probabilities == "not provided"
    assert (none.expected_pnl, none.probability_of_loss, none.expected_shortfall) == (None,) * 3
    probabilities = {THIRD: 0.5, SECOND: 0.3, "none": 0.2}
    given = candidate(
        analyze_hedge(
            workspace,
            PRIMARY,
            sizing=SizingInput(mode="shares", value=60),
            scenario_probabilities=probabilities,
        ),
        SECOND,
    )
    assert given.probabilities == "provided"
    assert given.expected_pnl == pytest.approx(0.5 * 37 + 0.3 * -3 + 0.2 * -63)
    assert given.probability_of_loss == pytest.approx(0.5)
    assert given.expected_shortfall == pytest.approx((0.3 * 3 + 0.2 * 63) / 0.5)
    wrong = candidate(
        analyze_hedge(
            workspace,
            PRIMARY,
            sizing=SizingInput(mode="shares", value=60),
            scenario_probabilities={THIRD: 0.5, SECOND: 0.6, "none": 0.2},
        ),
        SECOND,
    )
    assert wrong.expected_pnl is None and "sum to" in wrong.probabilities


def test_thin_book_is_insufficient_depth_and_never_arbitrage(workspace, fake):
    members = [yes_no_market("940001", "A wins?"), yes_no_market("940002", "B wins?")]
    add_event(workspace, fake, "840000", members)  # complete neg-risk: exactly one
    book(fake, "940002", "YES", asks=[(0.30, 10)])
    primary = PrimaryInput(market="940001", side="YES", shares=10, entry_price=0.40)
    analysis = analyze_hedge(
        workspace, primary, candidates=["940002"], sizing=SizingInput(mode="shares", value=20)
    )
    result = candidate(analysis, "940002")
    # At the 10 shares the book shows, both scenarios net +3: arbitrage at headline prices.
    assert [r.combined_lifetime for r in result.scenarios] == pytest.approx([3, 3])
    assert result.insufficient_depth
    assert result.kind != "guaranteed_arbitrage"
    assert any("insufficient_depth" in w for w in result.warnings)
    assert analysis.candidates[-1].insufficient_depth  # sorted after filled candidates


def test_max_loss_in_target_sizes_the_smallest_hedge_within_one_share(workspace, fake):
    election(workspace, fake)
    fake.markets[SECOND]["feesEnabled"] = True
    fake.markets[SECOND]["feeSchedule"] = {"rate": 0.05, "exponent": 1, "takerOnly": True}
    asks = [(0.05, 20), (0.08, 30), (0.12, 100)]
    book(fake, SECOND, "YES", asks=asks)
    analysis = analyze_hedge(
        workspace,
        PRIMARY,
        candidates=[SECOND],
        sizing=SizingInput(mode="max_loss_in_target", value=20),
    )
    result = candidate(analysis, SECOND)

    def target_pnl(q: float) -> float:
        cost, left = 0.0, q
        for price, size in asks:
            take = min(size, left)
            cost += take * (price + 0.05 * price * (1 - price))
            left -= take
        return -60 + q - cost

    q = result.hedge_shares
    assert target_pnl(q) >= -20 - 1e-6
    assert target_pnl(q - 1) < -20
    assert result.target_pnl == pytest.approx(target_pnl(q), abs=1e-6)
    assert result.closed_form_estimate == pytest.approx(40 / 0.95)
    assert "taker rate 5.00%" in analysis.fees
    assert result.fill.fees > 0


def test_budget_and_min_retained_profit_sizing(workspace, fake):
    election(workspace, fake)
    by_budget = candidate(
        analyze_hedge(
            workspace, PRIMARY, candidates=[SECOND], sizing=SizingInput(mode="budget", value=3)
        ),
        SECOND,
    )
    assert by_budget.hedge_shares == pytest.approx(60)
    retained = candidate(
        analyze_hedge(
            workspace,
            PRIMARY,
            candidates=[SECOND],
            sizing=SizingInput(mode="min_retained_profit", value=35),
        ),
        SECOND,
    )
    # Keeping +35 when the primary wins leaves $5 for the hedge: 60 @ 0.05, then 10 @ 0.20.
    assert retained.primary_win_pnl == pytest.approx(35, abs=1e-4)
    assert retained.hedge_shares == pytest.approx(70, abs=1e-3)


def test_default_candidates_are_linked_and_event_markets(workspace, fake):
    members = [yes_no_market(f"95000{i}", f"Option {i}?") for i in range(3)]
    add_event(workspace, fake, "850000", members)
    add_market(workspace, fake, yes_no_market("950009", "Linked elsewhere?"))
    workspace.relate("950000", "950009", "correlated", "Context only")
    primary = PrimaryInput(market="950000", side="YES", shares=10, entry_price=0.3)
    analysis = analyze_hedge(workspace, primary, sizing=SizingInput(mode="shares", value=1))
    markets = list(dict.fromkeys(c.market for c in analysis.candidates))
    assert set(markets) == {"950009", "950001", "950002"}
    assert {c.side for c in analysis.candidates} == {"YES", "NO"}


# --- operations -----------------------------------------------------------------------


def test_scenarios_operation_returns_constraints_scenarios_and_matrix(workspace, fake):
    election(workspace, fake)
    result = dispatch(
        workspace,
        Request(
            operation="scenarios",
            market_ids=[THIRD, SECOND],
            legs=[{"market": THIRD, "side": "YES", "shares": 100, "price": 0.6}],
        ),
    )
    assert [s["key"] for s in result["scenarios"]] == [THIRD, SECOND, "none"]
    assert [row["net"] for row in result["matrix"]["rows"]] == pytest.approx([40, -60, -60])
    assert result["constraints"][0]["kind"] == "at_most_one"


def test_hedge_and_scenarios_write_nothing(workspace, fake):
    election(workspace, fake)
    before = workspace.store.path.read_bytes()
    dispatch(
        workspace,
        Request(
            operation="hedge", primary=PRIMARY.model_dump(), sizing={"mode": "shares", "value": 60}
        ),
    )
    dispatch(workspace, Request(operation="scenarios", market_ids=[THIRD, SECOND]))
    assert workspace.store.path.read_bytes() == before


@pytest.mark.parametrize(
    "payload",
    [
        {"operation": "hedge", "positions": []},
        {
            "operation": "hedge",
            "primary": {
                "market": THIRD,
                "side": "YES",
                "shares": 1,
                "entry_price": 0.5,
                "wallet": "x",
            },
        },
        {
            "operation": "scenarios",
            "legs": [{"market": THIRD, "side": "YES", "shares": 1, "price": 0.5, "balance": 1}],
        },
        {"operation": "hedge", "open_orders": []},
    ],
)
def test_requests_reject_account_shaped_fields(payload):
    with pytest.raises(ValidationError):
        Request.model_validate(payload)


def test_cli_verify_scenarios_and_hedge(workspace, fake, monkeypatch, capsys):
    rid = election(workspace, fake, verified=False)
    db = str(workspace.store.path)
    monkeypatch.setattr(
        "polyberg.research.workspace.PublicClient", lambda: PublicClient(fake, fake, fake)
    )
    fake.store = None
    assert main(["--db", db, "research", "relationship-verify", str(rid)]) == 0
    capsys.readouterr()
    args = ["--db", db, "research", "scenarios", THIRD, SECOND, "--leg", f"{THIRD}:YES:100:0.6"]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["matrix"]["rows"][0]["net"] == pytest.approx(40)
    args = [
        "--db",
        db,
        "research",
        "hedge",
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
        "60",
        "--probability",
        f"{THIRD}=0.5",
        "--probability",
        f"{SECOND}=0.3",
        "--probability",
        "none=0.2",
    ]
    assert main(args) == 0
    out = json.loads(capsys.readouterr().out)
    first = next(c for c in out["candidates"] if c["side"] == "YES")
    assert first["expected_pnl"] == pytest.approx(5.0)
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO(json.dumps({"operation": "relationship_unverify", "relationship_id": rid})),
    )
    assert main(["--db", db, "research", "rpc"]) == 0


def test_gui_fixture_matches_the_engine(workspace, fake):
    """gui/src/renderer/src/research/fixtures/hedge-election.json is this exact analysis."""
    election(workspace, fake)
    analysis = analyze_hedge(
        workspace, PRIMARY, candidates=[SECOND], sizing=SizingInput(mode="shares", value=60)
    )
    path = "gui/src/renderer/src/research/fixtures/hedge-election.json"

    def scrub(text: str) -> object:  # the provenance names when it was verified
        return json.loads(re.sub(r"verified [0-9T:.+-]+\)", "verified <at>)", text))

    with open(path, encoding="utf-8") as handle:
        assert scrub(handle.read()) == scrub(json.dumps(analysis.model_dump()))


# --- M03 round 1 review findings, each reproduced before the fix -------------------------


PAIR_A, PAIR_B = "940001", "940002"


def complete_pair(w: Workspace, fake: FakePublic) -> None:
    add_event(
        w, fake, "840001", [yes_no_market(PAIR_A, "A wins?"), yes_no_market(PAIR_B, "B wins?")]
    )


def test_r1_exact_break_even_is_not_arbitrage(workspace, fake):
    """Finding 1: $1.80 + $4.20 against a $6 payout nets exactly zero in both scenarios."""
    complete_pair(workspace, fake)
    book(fake, PAIR_B, "YES", asks=[(0.70, 6)])
    primary = PrimaryInput(market=PAIR_A, side="YES", shares=6, entry_price=0.30)
    analysis = analyze_hedge(
        workspace, primary, candidates=[PAIR_B], sizing=SizingInput(mode="shares", value=6)
    )
    yes = candidate(analysis, PAIR_B)
    assert yes.kind != "guaranteed_arbitrage"
    assert [r.combined_lifetime for r in yes.scenarios] == [0.0, 0.0]
    assert yes.min_pnl == 0.0


def test_r1_fees_above_a_dollar_a_share_are_not_clamped(workspace, fake):
    """A level whose price plus fee exceeds $1 costs what it costs."""
    complete_pair(workspace, fake)
    book(fake, PAIR_B, "YES", asks=[(0.99, 10)])
    fake.markets[PAIR_B] = {**fake.markets[PAIR_B], "feesEnabled": True,
                            "feeSchedule": {"rate": 0.05, "exponent": 0}}  # fmt: skip
    primary = PrimaryInput(market=PAIR_A, side="YES", shares=10, entry_price=0.30)
    analysis = analyze_hedge(
        workspace, primary, candidates=[PAIR_B], sizing=SizingInput(mode="shares", value=10)
    )
    yes = candidate(analysis, PAIR_B)
    assert yes.hedge_cost == pytest.approx(10.4)
    assert [r.hedge for r in yes.scenarios] == pytest.approx([-10.4, -0.4])


def test_r1_incomplete_gamma_event_keeps_the_residual_outcome(workspace, fake):
    """Finding 2: a child without an ID makes the event incomplete; never exactly one."""
    children = [yes_no_market(PAIR_A, "A wins?"), yes_no_market(PAIR_B, "B wins?"),
                {"question": "C wins?", "outcomes": '["Yes", "No"]'}]  # fmt: skip
    fake.events["840000"] = {"id": "840000", "slug": "e", "title": "E", "markets": children,
                             "negRisk": True, "negRiskAugmented": False}  # fmt: skip
    for child in children[:2]:
        fake.markets[child["id"]] = child
    workspace.ingest(workspace.public.resolve("event:840000"))
    result = dispatch(workspace, Request(operation="scenarios", market_ids=[PAIR_A, PAIR_B]))
    assert [c["kind"] for c in result["constraints"]] == ["at_most_one"]
    assert len(result["scenarios"]) == 3
    assert any("could not be identified" in w for w in result["warnings"])


def test_r1_max_loss_sizing_finds_the_first_level_that_reaches_the_target(workspace, fake):
    """Finding 3: the second level costs $1.04 a share, so more depth only hurts."""
    election(workspace, fake)
    book(fake, SECOND, "YES", asks=[(0.50, 100), (0.99, 1000)])
    fake.markets[SECOND] = {**fake.markets[SECOND], "feesEnabled": True,
                            "feeSchedule": {"rate": 0.05, "exponent": 0}}  # fmt: skip
    analysis = analyze_hedge(workspace, PRIMARY, candidates=[SECOND],
                             sizing=SizingInput(mode="max_loss_in_target", value=20))  # fmt: skip
    yes = candidate(analysis, SECOND)
    # Target 910002: −60 + q·(1 − 0.55) ≥ −20  ⇒  q = 88.89
    assert yes.hedge_shares == pytest.approx(40 / 0.45, abs=1e-4)
    assert yes.target_pnl == pytest.approx(-20, abs=1e-4)
    assert not yes.insufficient_depth


def test_r1_unreachable_target_sizes_at_the_closest_point(workspace, fake):
    election(workspace, fake)
    book(fake, SECOND, "YES", asks=[(0.50, 10), (0.99, 1000)])
    fake.markets[SECOND] = {**fake.markets[SECOND], "feesEnabled": True,
                            "feeSchedule": {"rate": 0.05, "exponent": 0}}  # fmt: skip
    analysis = analyze_hedge(workspace, PRIMARY, candidates=[SECOND],
                             sizing=SizingInput(mode="max_loss_in_target", value=20))  # fmt: skip
    yes = candidate(analysis, SECOND)
    assert yes.hedge_shares == pytest.approx(10)  # more shares only make the target worse
    assert not yes.insufficient_depth
    assert any("cannot bring the target" in w for w in yes.warnings)


def test_r1_reduce_baseline_uses_the_shares_actually_sold(workspace, fake):
    """Finding 4: 20 of 50 fill, so 80 are kept."""
    election(workspace, fake)
    book(fake, THIRD, "YES", bids=[(0.58, 20)])
    analysis = analyze_hedge(workspace, PRIMARY, candidates=[SECOND],
                             sizing=SizingInput(mode="shares", value=60))  # fmt: skip
    reduce = next(b for b in analysis.baselines if b.name == "reduce")
    assert reduce.pnl_by_scenario[THIRD] == pytest.approx(20 * 0.58 - 12 + 80 * 0.40)  # +31.60
    exit_ = next(b for b in analysis.baselines if b.name == "exit")
    assert exit_.pnl_by_scenario[THIRD] == pytest.approx(20 * 0.58 - 12 + 80 * 0.40)
    assert exit_.warnings


def test_r1_baselines_stay_visible_without_bids(workspace, fake):
    election(workspace, fake)
    book(fake, THIRD, "YES", bids=[])
    analysis = analyze_hedge(workspace, PRIMARY, candidates=[SECOND],
                             sizing=SizingInput(mode="shares", value=60))  # fmt: skip
    by_name = {b.name: b for b in analysis.baselines}
    assert list(by_name) == ["unchanged", "exit", "reduce"]
    for name in ("exit", "reduce"):
        assert by_name[name].available is False
        assert by_name[name].min_pnl is None
        assert any("No visible bids" in w for w in by_name[name].warnings)


def chain(w: Workspace, fake: FakePublic) -> None:
    ids = ["930001", "930002", "930003"]
    for mid in ids:
        add_market(w, fake, yes_no_market(mid, f"Market {mid}?"))
    for a, b in zip(ids, ids[1:], strict=False):
        w.relate(a, b, "implication", "Chain")
    for detail in {d.relationship_id: d for m in ids for d in w.relationship_details(m)}.values():
        w.set_relationship_verified(detail.relationship_id, True)
    book(fake, "930003", "YES", asks=[(0.20, 100)])


def test_r1_scenarios_do_not_depend_on_which_other_candidates_were_named(workspace, fake):
    """Finding 5: 930001 ⇒ 930002 ⇒ 930003 holds whether or not 930002 is a candidate."""
    chain(workspace, fake)
    primary = PrimaryInput(market="930001", side="YES", shares=100, entry_price=0.60)
    probabilities = {"930001+930003": 0.5, "930003": 0.3, "none": 0.2}
    both = analyze_hedge(workspace, primary, candidates=["930002", "930003"],
                         sizing=SizingInput(mode="shares", value=60),
                         scenario_probabilities=probabilities)  # fmt: skip
    alone = analyze_hedge(workspace, primary, candidates=["930003"],
                          sizing=SizingInput(mode="shares", value=60),
                          scenario_probabilities=probabilities)  # fmt: skip
    for analysis in (both, alone):
        yes = candidate(analysis, "930003")
        assert [r.key for r in yes.scenarios] == ["930001+930003", "930003", "none"]
        assert yes.expected_pnl == pytest.approx(26)


def test_r1_excluded_candidates_keep_their_relationships_as_context(workspace, fake):
    """Finding 6."""
    election(workspace, fake)
    raw = yes_no_market("910005", "Turnout band?", outcomes='["Above", "Below"]')
    add_market(workspace, fake, raw)
    workspace.relate(THIRD, "910005", "mutually_exclusive", "Synthetic")
    rid = next(d.relationship_id for d in workspace.relationship_details("910005"))
    workspace.set_relationship_verified(rid, True)
    analysis = analyze_hedge(workspace, PRIMARY, sizing=SizingInput(mode="shares", value=60))
    assert [e.market_id for e in analysis.excluded] == ["910005"]
    assert [c.relationship_id for c in analysis.context] == [rid]
    assert "not a Yes/No market" in analysis.context[0].reason
    assert all("910005" not in c.members for c in analysis.constraints)


def test_r1_candidates_sort_by_final_class_then_efficiency(workspace, fake):
    """Finding 7: a depth-limited full hedge still ranks above a filled no-protection."""
    complete_pair(workspace, fake)
    book(fake, PAIR_B, "YES", asks=[(0.30, 10)])
    book(fake, PAIR_B, "NO", asks=[(0.50, 30)])
    primary = PrimaryInput(market=PAIR_A, side="YES", shares=10, entry_price=0.40)
    analysis = analyze_hedge(workspace, primary, candidates=[PAIR_B],
                             sizing=SizingInput(mode="shares", value=20))  # fmt: skip
    assert [(c.side, c.kind, c.insufficient_depth) for c in analysis.candidates] == [
        ("YES", "full_downside_hedge", True),
        ("NO", "no_protection", False),
    ]


@pytest.mark.parametrize(
    "payload",
    [
        {"operation": "scenarios", "market_ids": [str(900000 + i) for i in range(51)]},
        {"operation": "hedge", "candidates": [str(900000 + i) for i in range(101)]},
        {"operation": "scenarios", "market_ids": [""]},
        {"operation": "hedge", "candidates": ["9" * 201]},
    ],
)
def test_request_list_limits_match_the_desktop_validator(payload):
    """The same limits as validateResearchRequest (gui/src/shared/research.ts)."""
    with pytest.raises(ValidationError):
        Request(**payload)


def test_constraint_chains_add_at_most_max_linked_markets_and_say_so(workspace, fake):
    from polyberg.research.constraints import MAX_LINKED

    ids = [str(950000 + i) for i in range(MAX_LINKED + 3)]
    for mid in ids:
        add_market(workspace, fake, yes_no_market(mid, f"Step {mid}?"))
    for a, b in zip(ids, ids[1:], strict=False):
        workspace.relate(a, b, "implication", "Chain")
    for rid in {d.relationship_id for m in ids for d in workspace.relationship_details(m)}:
        workspace.set_relationship_verified(rid, True)
    result = build_constraints(workspace, [ids[0]])
    assert result.contracts == ids[: MAX_LINKED + 1]
    assert any(f"More than {MAX_LINKED} markets" in w for w in result.warnings)


# --- M03 round 2 review findings, each reproduced before the fix -------------------------


def test_r2_multilevel_decimal_quantities_break_even_exactly(workspace, fake):
    """Finding 1a: 0.1 @ 0.60 + 0.7 @ 0.70 = $0.55; with $0.25 entry the hedge win nets 0."""
    complete_pair(workspace, fake)
    book(fake, PAIR_B, "YES", asks=[(0.60, 0.1), (0.70, 2)])
    primary = PrimaryInput(market=PAIR_A, side="YES", shares=1, entry_price=0.25)
    analysis = analyze_hedge(
        workspace, primary, candidates=[PAIR_B], sizing=SizingInput(mode="shares", value=0.8)
    )
    yes = candidate(analysis, PAIR_B)
    assert yes.hedge_shares == 0.8
    assert yes.min_pnl == 0.0
    assert yes.kind == "full_downside_hedge"


def test_r2_rational_fractional_fee_power_is_exact(workspace, fake):
    """Finding 1b: 0.25 × (0.8 × 0.2) ** 0.5 = 0.1 a share exactly."""
    complete_pair(workspace, fake)
    fake.markets[PAIR_B] = {**fake.markets[PAIR_B], "feesEnabled": True,
                            "feeSchedule": {"rate": 0.25, "exponent": 0.5}}  # fmt: skip
    book(fake, PAIR_B, "YES", asks=[(0.8, 10)])
    primary = PrimaryInput(market=PAIR_A, side="YES", shares=10, entry_price=0.1)
    analysis = analyze_hedge(
        workspace, primary, candidates=[PAIR_B], sizing=SizingInput(mode="shares", value=10)
    )
    yes = candidate(analysis, PAIR_B)
    assert yes.fill.fees == 1.0
    assert yes.min_pnl == 0.0
    assert yes.kind == "full_downside_hedge"


def test_r2_irrational_fee_power_never_reports_arbitrage_from_rounding(workspace, fake):
    """An approximate fee needs a positive lower bound before arbitrage is reported."""
    from fractions import Fraction

    from polyberg.research.execution import FeeTerms

    terms = FeeTerms(0.25, 0.5)
    per, exact = terms.exact_fee(0.7)  # sqrt(0.21) is irrational
    assert not exact and per == Fraction(repr(terms.per_share(0.7)))
    assert terms.exact_fee(0.8) == (Fraction(1, 10), True)
    assert terms.exact_fee(0.5) == (Fraction(1, 8), True)


def test_r2_empty_asks_are_insufficient_depth_for_max_loss(workspace, fake):
    """Finding 3."""
    election(workspace, fake)
    book(fake, SECOND, "YES", asks=[])
    analysis = analyze_hedge(workspace, PRIMARY, candidates=[SECOND],
                             sizing=SizingInput(mode="max_loss_in_target", value=20))  # fmt: skip
    yes = candidate(analysis, SECOND)
    assert yes.hedge_shares == 0
    assert yes.target_pnl == -60
    assert yes.insufficient_depth
    assert not any("costs more than it pays" in w for w in yes.warnings)
    assert any("No visible asks" in w for w in yes.warnings)


def three_events(w: Workspace, fake: FakePublic, size: int = 17) -> list[list[str]]:
    groups = [[str(960000 + 100 * g + i) for i in range(size)] for g in range(3)]
    for g, group in enumerate(groups):
        add_event(w, fake, str(860000 + g), [yes_no_market(m, f"Option {m}?") for m in group])
    return groups


def test_r2_chains_through_large_events_stay_within_the_cap(workspace, fake):
    """Finding 2: A ⇒ B ⇒ C across three 17-market neg-risk events."""
    groups = three_events(workspace, fake)
    a, b, c = (group[0] for group in groups)
    for x, y in [(a, b), (b, c)]:
        workspace.relate(x, y, "implication", "Synthetic verified implication")
    for detail in workspace.relationship_details(b):
        workspace.set_relationship_verified(detail.relationship_id, True)
    result = dispatch(workspace, Request(operation="scenarios", market_ids=[a, c]))
    assert [s["key"] for s in result["scenarios"]] == [f"{a}+{c}", c, "none"]
    book(fake, c, "YES", asks=[(0.2, 100)])
    primary = PrimaryInput(market=a, side="YES", shares=100, entry_price=0.6)
    analysis = analyze_hedge(workspace, primary, candidates=[c],
                             sizing=SizingInput(mode="shares", value=10))  # fmt: skip
    assert [r.key for r in candidate(analysis, c).scenarios] == [f"{a}+{c}", c, "none"]


def test_r2_verified_links_are_followed_through_event_members(workspace, fake):
    """Non-blocking: exactly-one A/B and C/D with B ⇒ D, so C ⇒ A."""
    a, b, c, d = "970001", "970002", "970003", "970004"
    add_event(workspace, fake, "870001", [yes_no_market(a, "A?"), yes_no_market(b, "B?")])
    add_event(workspace, fake, "870002", [yes_no_market(c, "C?"), yes_no_market(d, "D?")])
    workspace.relate(b, d, "implication", "B implies D")
    workspace.set_relationship_verified(workspace.relationship_details(b)[0].relationship_id, True)
    expected = sorted([f"{a}", f"{a}+{c}", "none"])
    for requested in ([a, c], [a, b, c]):
        cs = build_constraints(workspace, requested)
        keys = sorted(scenario_key(s, [a, c]) for s in scenario_space(cs, [a, c]).scenarios)
        # Exactly one of A/B and of C/D: B ⇒ D means C ⇒ A, so {C} without A is impossible
        # and "none" (B and D) is possible.
        assert keys == expected, requested


def test_r2_collapsing_keeps_projections_and_the_cap_fallback_says_so(workspace, fake):
    groups = three_events(workspace, fake, size=5)
    a, b, c = (group[0] for group in groups)
    for x, y in [(a, b), (b, c)]:
        workspace.relate(x, y, "implication", "Synthetic verified implication")
    for detail in workspace.relationship_details(b):
        workspace.set_relationship_verified(detail.relationship_id, True)
    cs = build_constraints(workspace, [a, c])
    exact = scenario_space(cs, [a, c])
    assert [scenario_key(s, [a, c]) for s in exact.scenarios] == [f"{a}+{c}", c, "none"]
    assert not exact.warnings
    # A cap too small for the linked component falls back to the requested contracts alone.
    fallback = scenario_space(cs, [a, c], cap=4)
    assert len(fallback.scenarios) == 4
    assert any("exceed the enumeration cap" in w for w in fallback.warnings)


def test_exact_roots_of_long_decimals():
    from fractions import Fraction

    from polyberg.research.execution import _rational_power, _root

    big = 123456789012345678901234567
    assert _root(big**2, 2) == big
    assert _root(big**3, 3) == big
    assert _root(big**2 + 1, 2) is None
    assert _rational_power(Fraction(big**2, 10**60), Fraction(1, 2)) == Fraction(big, 10**30)
    assert _rational_power(Fraction(21, 100), Fraction(1, 2)) is None


# --- M03 round 3 review finding, reproduced before the fix --------------------------------


def augmented_chain(w: Workspace, fake: FakePublic) -> list[str]:
    """Eight augmented two-market events whose first markets form a verified chain."""
    ids = [str(960000 + 10 * i) for i in range(8)]
    for market in ids:
        members = [yes_no_market(mid, mid) for mid in [market, str(int(market) + 1)]]
        add_event(w, fake, str(int(market) - 100000), members, augmented=True)
    for left, right in zip(ids, ids[1:], strict=False):
        w.relate(left, right, "implication", "Synthetic implication")
    for rid in {d.relationship_id for m in ids for d in w.relationship_details(m)}:
        w.set_relationship_verified(rid, True)
    return ids


def test_r3_at_most_one_members_nothing_else_uses_are_dropped_exactly(workspace, fake):
    ids = augmented_chain(workspace, fake)
    a, c = ids[0], ids[-1]
    result = dispatch(workspace, Request(operation="scenarios", market_ids=[a, c]))
    assert [row["key"] for row in result["scenarios"]] == [f"{a}+{c}", c, "none"]
    assert not any("enumeration cap" in w for w in result["warnings"])
    book(fake, c, "YES", asks=[(0.2, 60)])
    primary = {"market": a, "side": "YES", "shares": 100, "entry_price": 0.6}
    impossible = {a: 1, c: 0, f"{a}+{c}": 0, "none": 0}
    feasible = {f"{a}+{c}": 0.5, c: 0.3, "none": 0.2}
    rows = {}
    for name, probabilities in (("impossible", impossible), ("feasible", feasible)):
        out = dispatch(workspace, Request(operation="hedge", primary=primary, candidates=[c],
                       sizing={"mode": "shares", "value": 60},
                       scenario_probabilities=probabilities))  # fmt: skip
        rows[name] = next(r for r in out["candidates"] if r["side"] == "YES")
    assert rows["impossible"]["expected_pnl"] is None
    assert rows["feasible"]["expected_pnl"] == pytest.approx(26)
    assert rows["feasible"]["probability_of_loss"] == pytest.approx(0.5)


def test_r3_probabilities_are_never_applied_to_a_fallback_scenario_set(workspace, fake):
    """When feasibility is unresolved (the cap fallback), probability metrics stay off."""
    ids = augmented_chain(workspace, fake)
    a, c = ids[0], ids[-1]
    cs = build_constraints(workspace, [a, c])
    space = scenario_space(cs, [a, c], cap=4)
    assert not space.complete
    assert any("enumeration cap" in w for w in space.warnings)
    book(fake, c, "YES", asks=[(0.2, 60)])
    from polyberg.research import hedging

    real = hedging.scenario_space
    hedging.scenario_space = lambda cs, keep: real(cs, keep, cap=4)
    try:
        analysis = analyze_hedge(
            workspace,
            PrimaryInput(market=a, side="YES", shares=100, entry_price=0.6),
            candidates=[c],
            sizing=SizingInput(mode="shares", value=60),
            scenario_probabilities={a: 0.25, c: 0.25, f"{a}+{c}": 0.25, "none": 0.25},
        )
    finally:
        hedging.scenario_space = real
    yes = candidate(analysis, c)
    assert yes.expected_pnl is None and yes.probability_of_loss is None
    assert "feasible scenarios are unresolved" in yes.probabilities


# --- M03 round 4 review finding, reproduced before the fix --------------------------------


def test_r4_linked_market_limit_leaves_probabilities_unapplied(workspace, fake):
    """An 11-market verified chain requested by its endpoints exceeds MAX_LINKED."""
    ids = [str(961000 + i) for i in range(11)]
    a, c = ids[0], ids[-1]
    for mid in ids:
        add_market(workspace, fake, yes_no_market(mid, mid))
    for x, y in zip(ids, ids[1:], strict=False):
        workspace.relate(x, y, "implication", "Synthetic implication")
    for rid in {d.relationship_id for m in ids for d in workspace.relationship_details(m)}:
        workspace.set_relationship_verified(rid, True)
    book(fake, c, "YES", asks=[(0.2, 60)])
    out = dispatch(workspace, Request(operation="hedge", candidates=[c],
                   primary={"market": a, "side": "YES", "shares": 100, "entry_price": 0.6},
                   sizing={"mode": "shares", "value": 60},
                   scenario_probabilities={a: 1, c: 0, f"{a}+{c}": 0, "none": 0}))  # fmt: skip
    row = next(r for r in out["candidates"] if r["side"] == "YES")
    assert row["expected_pnl"] is None
    assert row["probability_of_loss"] is None and row["expected_shortfall"] is None
    assert "linked-market limit" in row["probabilities"]
    # The same request's scenario space says why.
    space = scenario_space(build_constraints(workspace, [a, c]), [a, c])
    assert not space.complete
    assert any("linked-market limit" in w for w in space.warnings)


def test_r4_markets_away_from_the_cut_stay_complete(workspace, fake):
    """The limit only affects projections whose component reaches the cut."""
    ids = [str(962000 + i) for i in range(11)]
    for mid in ids:
        add_market(workspace, fake, yes_no_market(mid, mid))
    for x, y in zip(ids, ids[1:], strict=False):
        workspace.relate(x, y, "implication", "Synthetic implication")
    for rid in {d.relationship_id for m in ids for d in workspace.relationship_details(m)}:
        workspace.set_relationship_verified(rid, True)
    election(workspace, fake)
    cs = build_constraints(workspace, [ids[0], THIRD, SECOND])
    assert scenario_space(cs, [THIRD, SECOND]).complete
    assert not scenario_space(cs, [ids[0]]).complete


# --- M03 round 5 review finding, reproduced before the fix --------------------------------


def test_r5_an_event_that_recovers_a_skipped_link_leaves_the_space_complete(workspace, fake):
    """The ninth linked market is skipped at first, then added by its neg-risk event."""
    election(workspace, fake)
    a, c = THIRD, SECOND
    ids = [str(i) for i in range(963001, 963010)]
    add_event(workspace, fake, "863000", [yes_no_market(m, m) for m in (ids[0], ids[-1])])
    for mid in ids[1:-1]:
        add_market(workspace, fake, yes_no_market(mid, mid))
    for x, y in [(a, m) for m in ids[:-1]] + [(ids[-1], a)]:
        workspace.relate(x, y, "implication", "Synthetic implication")
    for detail in workspace.relationship_details(a):
        workspace.set_relationship_verified(detail.relationship_id, True)
    space = scenario_space(build_constraints(workspace, [a, c]), [a, c])
    assert space.complete
    assert not any("linked-market limit" in w for w in space.warnings)
    out = dispatch(workspace, Request(operation="hedge", primary=PRIMARY.model_dump(),
                   candidates=[c], sizing={"mode": "shares", "value": 60},
                   scenario_probabilities={a: 0.5, c: 0.3, "none": 0.2}))  # fmt: skip
    row = next(r for r in out["candidates"] if r["side"] == "YES")
    assert [r["combined_lifetime"] for r in row["scenarios"]] == [37, -3, -63]
    assert row["expected_pnl"] == pytest.approx(5)
    assert row["probability_of_loss"] == pytest.approx(0.5)
    assert row["expected_shortfall"] == pytest.approx(27)
