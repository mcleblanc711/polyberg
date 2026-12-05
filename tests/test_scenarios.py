from __future__ import annotations

import json
import subprocess
import sys
from decimal import Decimal
from enum import Enum

import pytest

from polyberg.hedge import RESIDUAL_KEY, build_hedge_groups
from polyberg.models import MarketRegistry, Portfolio
from polyberg.scenarios import (
    Constraint,
    Leg,
    Scenario,
    ScenarioError,
    classify,
    default_label,
    enumerate_scenarios,
    payoff_matrix,
    project,
    summarize,
)


def _yes_sets(scenarios: list[Scenario]) -> list[set[str]]:
    return [set(s.yes) for s in scenarios]


# --- enumeration --------------------------------------------------------------


def test_no_constraints_is_full_product_yes_first() -> None:
    got = _yes_sets(enumerate_scenarios(["a", "b"]))
    assert got == [{"a", "b"}, {"a"}, {"b"}, set()]


def test_exactly_one() -> None:
    got = enumerate_scenarios(["a", "b", "c"], [Constraint("exactly_one", ("a", "b", "c"))])
    assert _yes_sets(got) == [{"a"}, {"b"}, {"c"}]


def test_at_most_one_adds_none() -> None:
    got = enumerate_scenarios(
        ["a", "b"], [Constraint("at_most_one", ("a", "b"))], labels={"a": "A", "b": "B"}
    )
    assert _yes_sets(got) == [{"a"}, {"b"}, set()]
    assert [s.label for s in got] == ["A", "B", "none of these"]


def test_at_least_one() -> None:
    got = enumerate_scenarios(["a", "b"], [Constraint("at_least_one", ("a", "b"))])
    assert _yes_sets(got) == [{"a", "b"}, {"a"}, {"b"}]


def test_implies_chain_leaves_four_of_eight() -> None:
    got = enumerate_scenarios(
        ["a", "b", "c"],
        [Constraint("implies", ("a", "b")), Constraint("implies", ("b", "c"))],
    )
    assert _yes_sets(got) == [{"a", "b", "c"}, {"b", "c"}, {"c"}, set()]


def test_exclusive_plus_implication() -> None:
    # a and b exclusive; a ⇒ c. Without constraints: 8. With: {a,c}, {b,c}, {b}, {c}, {}.
    got = enumerate_scenarios(
        ["a", "b", "c"],
        [Constraint("at_most_one", ("a", "b")), Constraint("implies", ("a", "c"))],
    )
    assert _yes_sets(got) == [{"a", "c"}, {"b", "c"}, {"b"}, {"c"}, set()]


def test_overlapping_exclusive_groups_are_filtered_correctly() -> None:
    # b sits in two exclusive groups; the second group acts as a filter.
    got = enumerate_scenarios(
        ["a", "b", "c"],
        [Constraint("exactly_one", ("a", "b")), Constraint("exactly_one", ("b", "c"))],
    )
    assert _yes_sets(got) == [{"a", "c"}, {"b"}]
    brute = [
        {x for x, bit in zip("abc", bits, strict=True) if bit}
        for bits in [(i >> 2 & 1, i >> 1 & 1, i & 1) for i in range(8)]
    ]
    expected = [s for s in brute if len(s & {"a", "b"}) == 1 and len(s & {"b", "c"}) == 1]
    assert sorted(map(sorted, _yes_sets(got))) == sorted(map(sorted, expected))


def test_group_does_not_loop_over_power_set() -> None:
    # 40 exclusive members would be 2^40 assignments; grouped it is 41.
    ids = [f"m{i}" for i in range(40)]
    got = enumerate_scenarios(ids, [Constraint("at_most_one", tuple(ids))])
    assert len(got) == 41


def test_cap_raises_and_names_count() -> None:
    with pytest.raises(ScenarioError, match="8 candidate scenarios exceed the cap of 4"):
        enumerate_scenarios(["a", "b", "c"], cap=4)


def test_cap_error_names_a_count_past_the_int_str_limit() -> None:
    # 2**14300 has 4,305 digits: past the interpreter's default int→str limit, which
    # used to escape as a plain ValueError instead of a ScenarioError.
    with pytest.raises(ScenarioError, match="candidate scenarios exceed") as excinfo:
        enumerate_scenarios([f"m{i}" for i in range(14300)])
    count = str(excinfo.value).split(" ", 1)[0]
    assert len(count) == 4305 and Decimal(count) == Decimal(2**14300)


def test_default_label_accepts_a_one_shot_iterator() -> None:
    assert default_label(iter(["a", "b"]), ["a", "b", "c"], {}) == "a + b"


def test_ordering_is_deterministic_and_follows_contract_order() -> None:
    contracts = ["z", "y", "x"]
    constraints = [Constraint("at_most_one", ("x", "y"))]
    first = enumerate_scenarios(contracts, constraints)
    again = enumerate_scenarios(contracts, constraints)
    assert first == again
    # dimensions: z (free) first, then the {y, x} group in constraint order then none.
    assert _yes_sets(first) == [{"z", "x"}, {"z", "y"}, {"z"}, {"x"}, {"y"}, set()]
    assert first[0].label == "z + x"


@pytest.mark.parametrize(
    "constraint, message",
    [
        (Constraint("exactly_one", ("a",)), "at least two"),
        (Constraint("implies", ("a", "b", "c")), "exactly two"),
        (Constraint("at_most_one", ("a", "nope")), "unknown contract 'nope'"),
        (Constraint("sometimes", ("a", "b")), "unknown constraint kind"),
        (Constraint("at_most_one", ("a", "a")), "repeats"),
    ],
)
def test_invalid_constraints(constraint: Constraint, message: str) -> None:
    with pytest.raises(ScenarioError, match=message):
        enumerate_scenarios(["a", "b", "c"], [constraint])


def test_duplicate_contract_rejected() -> None:
    with pytest.raises(ScenarioError, match="duplicate"):
        enumerate_scenarios(["a", "a"])


# --- projection ---------------------------------------------------------------


def test_project_merges_identical_scenarios() -> None:
    scenarios = enumerate_scenarios(
        ["a", "b", "c"],
        [Constraint("exactly_one", ("a", "b", "c"))],
        labels={"a": "A", "b": "B", "c": "C"},
    )
    projected = project(scenarios, ["a"])
    assert _yes_sets(projected) == [{"a"}, set()]
    assert [s.label for s in projected] == ["A", "B or C"]


def test_project_keeps_each_repeated_label_once_in_first_seen_order() -> None:
    scenarios = [
        Scenario(frozenset({"x"}), "A"),
        Scenario(frozenset({"y"}), "B"),
        Scenario(frozenset({"z"}), "A"),
    ]
    (merged,) = project(scenarios, ["a"])
    assert merged == Scenario(frozenset(), "A or B")


# --- payoffs ------------------------------------------------------------------


def test_yes_and_no_leg_payoffs() -> None:
    scenarios = [Scenario(frozenset({"a"}), "a"), Scenario(frozenset(), "none")]
    matrix = payoff_matrix(
        [Leg("a", "YES", 100, 0.2), Leg("a", "NO", 50, 0.7)], scenarios
    )
    (a_row, none_row) = matrix.rows
    assert a_row.leg_nets == pytest.approx((80.0, -35.0))
    assert none_row.leg_nets == pytest.approx((-20.0, 15.0))
    assert matrix.total_cost == pytest.approx(55.0)


def test_fee_rate_scales_cost() -> None:
    scenarios = [Scenario(frozenset({"a"}), "a")]
    matrix = payoff_matrix([Leg("a", "YES", 100, 0.5)], scenarios, fee_rate=0.02)
    assert matrix.rows[0].net == pytest.approx(100 - 51.0)
    assert matrix.total_cost == pytest.approx(51.0)


@pytest.mark.parametrize(
    "kwargs", [{"side": "MAYBE"}, {"shares": -1}, {"price": 1.2}, {"price": -0.1}]
)
def test_leg_validation(kwargs: dict) -> None:
    base = {"contract_id": "a", "side": "YES", "shares": 1, "price": 0.5}
    with pytest.raises(ScenarioError):
        Leg(**{**base, **kwargs})


def test_summarize_locked_profit_and_loss() -> None:
    scenarios = enumerate_scenarios(["a", "b"], [Constraint("exactly_one", ("a", "b"))])
    no_legs = [Leg("a", "NO", 100, 0.4), Leg("b", "NO", 100, 0.4)]
    profit = summarize(payoff_matrix(no_legs, scenarios))
    assert profit.guaranteed_min == pytest.approx(20.0)
    assert profit.locked_profit and not profit.locked_loss
    yes_legs = [Leg("a", "YES", 100, 0.6), Leg("b", "YES", 100, 0.6)]
    loss = summarize(payoff_matrix(yes_legs, scenarios))
    assert loss.locked_loss and loss.best.net == pytest.approx(-20.0)


# --- classification -----------------------------------------------------------


ELECTION = enumerate_scenarios(
    ["third", "second"],
    [Constraint("at_most_one", ("third", "second"), "verified mutually_exclusive")],
    labels={"third": "3rd", "second": "2nd"},
)


def test_election_alternative_outcome_is_partial_hedge() -> None:
    primary = [Leg("third", "YES", 100, 0.60, "primary")]
    hedge = [Leg("second", "YES", 60, 0.05, "candidate")]
    result = classify(primary, hedge, ELECTION)

    assert _yes_sets(ELECTION) == [{"third"}, {"second"}, set()]
    assert [r.net for r in result.primary.rows] == pytest.approx([40.0, -60.0, -60.0])
    assert [r.net for r in result.combined.rows] == pytest.approx([37.0, -3.0, -63.0])
    assert result.kind == "partial_hedge"
    assert result.covered == (ELECTION[1],)
    assert result.uncovered == (ELECTION[2],)
    assert result.worst_case_change == pytest.approx(-3.0)


def test_classify_guaranteed_arbitrage() -> None:
    scenarios = enumerate_scenarios(["a", "b"], [Constraint("exactly_one", ("a", "b"))])
    result = classify([Leg("a", "YES", 100, 0.40)], [Leg("b", "YES", 100, 0.45)], scenarios)
    assert result.kind == "guaranteed_arbitrage"
    assert result.combined_worst == pytest.approx(15.0)


def test_classify_full_downside_hedge() -> None:
    # A hedge that loses in a losing scenario does not cover it.
    result = classify(
        [Leg("third", "YES", 100, 0.60)], [Leg("second", "NO", 100, 0.70)], ELECTION
    )
    assert [r.net for r in result.primary.rows] == pytest.approx([40.0, -60.0, -60.0])
    assert [r.net for r in result.hedge.rows] == pytest.approx([30.0, -70.0, 30.0])
    # {second} is losing and the NO-second hedge loses there too → not covered.
    assert result.kind == "partial_hedge"

    # Combined minimum is negative (no arbitrage) but every losing scenario is covered.
    full = classify(
        [Leg("third", "YES", 100, 0.60)], [Leg("third", "NO", 50, 0.35)], ELECTION
    )
    assert [r.net for r in full.combined.rows] == pytest.approx([22.5, -27.5, -27.5])
    assert full.kind == "full_downside_hedge"
    assert full.uncovered == ()


def test_classify_no_protection() -> None:
    result = classify(
        [Leg("third", "YES", 100, 0.60)], [Leg("third", "YES", 10, 0.60)], ELECTION
    )
    assert result.kind == "no_protection"
    assert len(result.uncovered) == 2
    nothing_loses = classify([Leg("third", "YES", 100, 0.0)], [], ELECTION)
    assert nothing_loses.losing == ()
    assert nothing_loses.kind == "no_protection"


@pytest.mark.parametrize(
    ("primary", "hedge", "kind"),
    [
        # a primary loss of −5e-10 is still a loss, and the hedge covers it
        (Leg("a", "YES", 1e-9, 0.5), Leg("a", "NO", 1, 0.5), "full_downside_hedge"),
        # a hedge gain of 5e-10 still covers
        (Leg("a", "YES", 1, 0.5), Leg("a", "NO", 1e-9, 0.5), "full_downside_hedge"),
        # a combined minimum of +5e-10 is arbitrage
        (Leg("a", "NO", 1, 0.5), Leg("a", "YES", 1, 0.4999999995), "guaranteed_arbitrage"),
    ],
)
def test_classify_compares_strictly_against_zero(primary: Leg, hedge: Leg, kind: str) -> None:
    assert classify([primary], [hedge], enumerate_scenarios(["a"])).kind == kind


def test_classify_ignores_float_dust() -> None:
    scenarios = enumerate_scenarios(["a"])
    # 3 − 0.3·3 − 0.7·3 is +4.4e-16 in floats and exactly 0 in decimals: not arbitrage.
    legs = [Leg("a", "YES", 3, 0.3), Leg("a", "NO", 3, 0.7)]
    assert all(row.net > 0 for row in payoff_matrix(legs, scenarios).rows)  # the float dust
    flat = classify(legs[:1], legs[1:], scenarios)
    assert flat.kind != "guaranteed_arbitrage"
    assert [row.net for row in flat.combined.rows] == [0.0, 0.0]
    assert flat.combined_worst == 0.0
    # 3 − 0.2·3 − 0.8·3 is −4.4e-16 in floats: a break-even primary, not a losing one.
    even_legs = [Leg("a", "YES", 3, 0.2), Leg("a", "NO", 3, 0.8)]
    assert all(row.net < 0 for row in payoff_matrix(even_legs, scenarios).rows)
    even = classify(even_legs, [], scenarios)
    assert even.losing == ()
    assert even.kind == "no_protection"
    assert even.primary_worst == 0.0


def test_classify_figures_never_contradict_its_class() -> None:
    # The float sum of these legs is −1.9e-9 (a "locked loss" past the 1e-9 epsilon);
    # the exact net is +1e-10. The class and every returned figure must agree.
    result = classify(
        [Leg("a", "YES", 10_000_000.01, 0.06999999999999999)],
        [Leg("a", "NO", 10_000_000.01, 0.93)],
        enumerate_scenarios(["a"]),
    )
    assert result.kind == "guaranteed_arbitrage"
    assert result.combined_worst is not None and result.combined_worst > 0
    assert all(row.net > 0 for row in result.combined.rows)
    assert not summarize(result.combined).locked_loss
    assert result.worst_case_change == pytest.approx(
        result.combined_worst - result.primary_worst, abs=1e-6
    )


@pytest.mark.parametrize("fee", [Decimal("NaN"), Decimal("sNaN"), Decimal("-0.01")])
def test_a_bad_decimal_fee_raises_scenario_error(fee: Decimal) -> None:
    states = enumerate_scenarios(["a"])
    with pytest.raises(ScenarioError, match="fee_rate"):
        payoff_matrix([Leg("a", "YES", 1, 0.5)], states, fee_rate=fee)
    with pytest.raises(ScenarioError, match="fee_rate"):
        classify([Leg("a", "YES", 1, 0.5)], [], states, fee_rate=fee)


def test_classify_accepts_float_int_and_decimal_subclasses() -> None:
    class Fee(float, Enum):
        STANDARD = 0.02

    class Shares(int):
        pass

    states = enumerate_scenarios(["a"])
    plain = classify([Leg("a", "YES", 100, 0.5)], [], states, fee_rate=0.02)
    for fee in (Fee.STANDARD, Decimal("0.02")):
        same = classify([Leg("a", "YES", Shares(100), 0.5)], [], states, fee_rate=fee)
        assert (same.kind, same.primary_worst) == (plain.kind, plain.primary_worst)
        assert same.primary.fee_rate == 0.02


def test_classify_rejects_non_finite_inputs() -> None:
    scenarios = enumerate_scenarios(["a"])
    with pytest.raises(ScenarioError, match="shares must be finite"):
        classify([Leg("a", "YES", float("inf"), 0.5)], [], scenarios)
    with pytest.raises(ScenarioError, match="fee_rate must be finite"):
        classify([Leg("a", "YES", 1, 0.5)], [], scenarios, fee_rate=float("inf"))


# --- legacy calculator: duplicate-winner fix -----------------------------------


def test_held_and_whatif_with_different_labels_give_one_winner_row() -> None:
    base = {
        "polymarket_url": "https://example.invalid",
        "category": "c",
        "rule_key": "k",
        "oracle_type": "UMA",
        "preferred_side": "NO",
        "resolution_date": "2026-12-31",
        "notes": "",
        "event_slug": "ships",
        "neg_risk": True,
    }
    registry = MarketRegistry.model_validate(
        {
            "markets": [
                {**base, "market_id": "lt25", "name": "Ships — <25"},
                {**base, "market_id": "ge25", "name": "Ships — 25+"},
            ]
        }
    )
    portfolio = Portfolio.model_validate(
        {
            "as_of": "2026-12-01T12:00:00+00:00",
            "portfolio_value": 1000.0,
            "cash_available": 100.0,
            "positions": [
                {
                    "market_id": "lt25",
                    "market_name": "x",
                    "side": "NO",
                    "avg_price": 0.4,
                    "mark_price": 0.4,
                    "shares": 100.0,
                    "current_value": 40.0,
                    "pnl": 0.0,
                    "thesis_bucket": "",
                    # held label differs from the registry's "<25"
                    "band_label": "Under 25",
                }
            ],
        }
    )
    (group,) = build_hedge_groups(registry, portfolio, what_if_specs=["lt25:YES:0.6:10"])
    winner_keys = [s.key for s in group.scenarios]
    # Before M02 the (market_id, label) set produced two "lt25" winner rows.
    assert winner_keys == ["lt25", RESIDUAL_KEY]
    lt25 = next(s for s in group.scenarios if s.key == "lt25")
    assert lt25.label == "Under 25"  # first label seen (the held leg)


def _two_market_registry(labels: dict[str, str]) -> MarketRegistry:
    base = {
        "polymarket_url": "https://example.invalid",
        "category": "c",
        "rule_key": "k",
        "oracle_type": "UMA",
        "preferred_side": "NO",
        "resolution_date": "2026-12-31",
        "notes": "",
        "event_slug": "cpi",
        "neg_risk": True,
    }
    return MarketRegistry.model_validate(
        {
            "markets": [
                {**base, "market_id": mid, "name": f"CPI — {label}", "band_label": label}
                for mid, label in labels.items()
            ]
        }
    )


def test_distinct_markets_with_one_label_keep_the_legacy_winner_order() -> None:
    # Legacy order is a set of (id, label) pairs, built in leg order and sorted by
    # label alone; equal labels keep the set's iteration order. Rebuild it the same way.
    registry = _two_market_registry({"cpi_top": "Same", "cpi_lo": "Same"})
    specs = ["cpi_lo:YES:0.40:10", "cpi_top:YES:0.40:10"]
    (group,) = build_hedge_groups(registry, None, from_holdings=False, what_if_specs=specs)
    legacy = sorted({("cpi_lo", "Same"), ("cpi_top", "Same")}, key=lambda t: t[1])
    assert [s.key for s in group.scenarios] == [*(mid for mid, _ in legacy), RESIDUAL_KEY]


def test_a_legacy_group_past_the_engine_default_cap_still_computes() -> None:
    from polyberg.hedge import HedgeLeg, compute_group

    group = compute_group(
        "custom",
        "Custom group",
        [HedgeLeg("market_0", "Band 0", "YES", 0.5, 10.0, "held")],
        winners=[(f"market_{i}", f"Band {i}") for i in range(4096)],
        residual_feasible=True,
        exclusivity_verified=False,
    )
    assert len(group.scenarios) == 4097
    assert group.scenarios[-1].feasible
    assert group.guaranteed_min == -5.0


# --- import hygiene -----------------------------------------------------------


def test_scenarios_imports_no_polyberg_module_in_fresh_interpreter() -> None:
    code = (
        "import json, sys\n"
        "import polyberg.scenarios\n"
        "print(json.dumps(sorted(m for m in sys.modules if m.startswith('polyberg'))))\n"
    )
    out = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True
    ).stdout
    assert json.loads(out) == ["polyberg", "polyberg.scenarios"]
