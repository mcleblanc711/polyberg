"""Verified implications derived from pairs of measurement specs (M04).

Two markets that read the same observable series are related by arithmetic, not by opinion: a
weekly total of at least 22 transit calls means some day in that week had at least ⌈22/7⌉ = 4.
This module states each such inference as one named rule over a pair of specs, and ``sync``
keeps the ``relationships`` table in step with them. A derived row is an ``implication`` with
the explanation ``derived:<rule>:<spec_id>,<spec_id>`` and ``verified_at`` set, so M03's
constraint builder applies it like any verified implication.

Only pairs of **verified, non-stale** specs with the same observable, vessel scope, rounding and
known revision policy are considered. A user's own implication for the same pair is never
touched; the derivation is reported as confirming it. Everything is local: no network.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from fractions import Fraction

from polyberg.research.measurement import (
    MEAN_TYPES,
    Spec,
    normal_scope,
    verified_specs,
)
from polyberg.research.models import utcnow
from polyberg.research.workspace import Workspace

# Observables whose daily values are nonnegative whole counts. Sums and peaks of these are
# whole numbers, which the count rules (sum_to_max, max_to_sum) rely on.
COUNT_SUFFIXES = (":transit_calls",)
# Roundings that leave a whole count unchanged. Any other stated rounding (say, to the nearest
# ten) can turn seven days of 4 into a total of 30 and a peak of 0, so the count rules refuse it.
COUNT_PRESERVING = (None, "whole_number_chart", "whole_number_half_up")
PEAKS = ("MAX", "MAX_ROLLING_MEAN", "FIRST_PASSAGE_BY")


@dataclass(frozen=True)
class Bound:
    value: Fraction
    strict: bool


@dataclass(frozen=True)
class Outcome:
    rule: str
    implies: bool
    reason: str  # why it holds, or why it does not


def derivation(rule: str, first: Spec, second: Spec) -> str:
    """The relationships.derivation value: what marks a row as the deriver's."""
    return f"{rule}:{first.spec_id},{second.spec_id}"


def explanation(rule: str, first: Spec, second: Spec) -> str:
    return f"derived:{derivation(rule, first, second)}"


def _counts(spec: Spec) -> bool:
    """The compared value is the whole daily count itself, not a rounded version of it."""
    return spec.observable_key.endswith(COUNT_SUFFIXES) and spec.rounding in COUNT_PRESERVING


def _whole(spec: Spec) -> bool:
    """Whether the compared value is always a whole number."""
    if spec.aggregation in ("SUM", "MAX", "MIN"):
        return _counts(spec)
    return spec.aggregation in MEAN_TYPES and (spec.rounding or "").startswith("whole_number")


def _number(value: float) -> Fraction:
    return Fraction(repr(value))


def _bounds(spec: Spec) -> tuple[Bound | None, Bound | None]:
    """(lower, upper): what a YES resolution guarantees about the compared value."""
    if spec.operator == "between":
        return Bound(_number(spec.band_low), False), Bound(_number(spec.band_high), False)
    value = _number(spec.threshold)
    lower = {">=": Bound(value, False), ">": Bound(value, True)}.get(spec.operator)
    upper = {"<=": Bound(value, False), "<": Bound(value, True)}.get(spec.operator)
    return lower, upper


def _whole_lower(bound: Bound) -> Bound:
    v = bound.value
    return Bound(Fraction(math.floor(v) + 1 if bound.strict else math.ceil(v)), False)


def _whole_upper(bound: Bound) -> Bound:
    v = bound.value
    return Bound(Fraction(math.ceil(v) - 1 if bound.strict else math.floor(v)), False)


def _lower_implies(given: Bound, required: Bound) -> bool:
    """x ≥ (or >) given  ⇒  x ≥ (or >) required."""
    if not required.strict:
        return given.value >= required.value
    return given.value > required.value or (given.strict and given.value >= required.value)


def _upper_implies(given: Bound, required: Bound) -> bool:
    if not required.strict:
        return given.value <= required.value
    return given.value < required.value or (given.strict and given.value <= required.value)


def _normalised(spec: Spec, whole: bool) -> tuple[Bound | None, Bound | None]:
    lower, upper = _bounds(spec)
    if whole:
        lower = lower and _whole_lower(lower)
        upper = upper and _whole_upper(upper)
    return lower, upper


def _conditions_imply(
    given: tuple[Bound | None, Bound | None], required: tuple[Bound | None, Bound | None]
) -> bool:
    """Every bound ``required`` asks for is guaranteed by ``given``."""
    for side, implies in ((0, _lower_implies), (1, _upper_implies)):
        need = required[side]
        if need is not None and (given[side] is None or not implies(given[side], need)):
            return False
    return True


def _condition(spec: Spec) -> str:
    if spec.operator == "between":
        return f"between {spec.band_low:g} and {spec.band_high:g}"
    return f"{spec.operator} {spec.threshold:g}"


def _window(spec: Spec) -> str:
    return f"{spec.window_start or 'unknown start'}..{spec.window_end}"


def _days(spec: Spec) -> int:
    return (date.fromisoformat(spec.window_end) - date.fromisoformat(spec.window_start)).days + 1


def _inside(inner: Spec, outer: Spec) -> bool:
    return outer.window_start <= inner.window_start and inner.window_end <= outer.window_end


# ---- rules: each takes (a, b) and says whether a YES on a forces a YES on b ------------------


def same_measure_threshold(a: Spec, b: Spec) -> Outcome | None:
    """Same aggregation over the same window: a's condition lies inside b's.

    Covers ``>=`` a higher threshold ⇒ a lower one (and the mirror for ``<``), a band ⇒ a
    threshold its edge clears (``band_bound``), and a band ⇒ a wider band (``band_within``).
    """
    if a.aggregation != b.aggregation or a.rolling_days != b.rolling_days:
        return None
    if (a.window_start, a.window_end) != (b.window_start, b.window_end):
        return None
    rule = (
        "band_within" if b.operator == "between"
        else "band_bound" if a.operator == "between"
        else "higher_threshold"
    )  # fmt: skip
    if a.window_start is None:
        return Outcome(rule, False, "the window start is unknown, so the windows may differ")
    whole = _whole(a) and _whole(b)
    holds = _conditions_imply(_normalised(a, whole), _normalised(b, whole))
    return Outcome(
        rule,
        holds,
        f"{a.aggregation} over {_window(a)} {_condition(a)} "
        + ("always satisfies" if holds else "does not force")
        + f" {_condition(b)}",
    )


def window_containment(a: Spec, b: Spec) -> Outcome | None:
    """A peak (or first passage) reached inside a window was reached inside any wider one."""
    if a.aggregation != b.aggregation or a.aggregation not in PEAKS:
        return None
    if a.rolling_days != b.rolling_days or (a.window_start, a.window_end) == (
        b.window_start,
        b.window_end,
    ):
        return None
    rule = "window_containment"
    if a.window_start is None or b.window_start is None:
        return Outcome(rule, False, "a window start (market creation) is unknown")
    if not _inside(a, b):
        return Outcome(
            rule, False, f"window {_window(a)} is not inside {_window(b)}, so neither implies "
            "the other"
        )  # fmt: skip
    lower, upper = _bounds(b)
    if lower is None or upper is not None:
        return Outcome(rule, False, "only an at-least condition carries to a wider window")
    whole = _whole(a) and _whole(b)
    holds = _conditions_imply(_normalised(a, whole), (_normalised(b, whole)[0], None))
    return Outcome(
        rule, holds, f"window {_window(a)} lies inside {_window(b)} and {_condition(a)} "
        + ("clears" if holds else "does not clear") + f" {_condition(b)}"
    )  # fmt: skip


def sum_to_max(a: Spec, b: Spec) -> Outcome | None:
    """A total of at least s over n days means some day had at least ⌈s/n⌉."""
    if (a.aggregation, b.aggregation) != ("SUM", "MAX"):
        return None
    rule = "sum_to_max"
    if not (_counts(a) and _counts(b)):
        return Outcome(rule, False, "the observable is not known to be a whole daily count "
                                    "compared without rounding")  # fmt: skip
    if a.window_start is None or b.window_start is None:
        return Outcome(rule, False, "a window start is unknown")
    if not _inside(a, b):
        return Outcome(rule, False, f"the total's window {_window(a)} is not inside the peak's "
                                    f"window {_window(b)}")  # fmt: skip
    lower = _normalised(a, True)[0]
    need = _normalised(b, True)
    if lower is None or need[1] is not None or need[0] is None:
        return Outcome(rule, False, "only an at-least total implies an at-least daily peak")
    n = _days(a)
    peak = Bound(Fraction(math.ceil(lower.value / n)), False)
    holds = _lower_implies(peak, need[0])
    return Outcome(
        rule, holds, f"a total of at least {lower.value} over {n} days means a day of at least "
        f"{peak.value}, which " + ("meets" if holds else "does not meet") + f" {_condition(b)}"
    )  # fmt: skip


def max_to_sum(a: Spec, b: Spec) -> Outcome | None:
    """A day of at least m inside a window means that window's total is at least m."""
    if (a.aggregation, b.aggregation) != ("MAX", "SUM"):
        return None
    rule = "max_to_sum"
    if not (_counts(a) and _counts(b)):
        return Outcome(rule, False, "the observable is not known to be a nonnegative count "
                                    "compared without rounding")  # fmt: skip
    if a.window_start is None or b.window_start is None:
        return Outcome(rule, False, "a window start is unknown")
    if not _inside(a, b):
        return Outcome(rule, False, f"the peak's window {_window(a)} is not inside the total's "
                                    f"window {_window(b)}")  # fmt: skip
    lower = _normalised(a, True)[0]
    need = _normalised(b, True)
    if lower is None or need[1] is not None or need[0] is None:
        return Outcome(rule, False, "only an at-least peak implies an at-least total")
    holds = _lower_implies(lower, need[0])
    return Outcome(
        rule, holds, f"a day of at least {lower.value} makes the total at least {lower.value}, "
        "which " + ("meets" if holds else "does not meet") + f" {_condition(b)}"
    )  # fmt: skip


def rolling_on_to_max(a: Spec, b: Spec) -> Outcome | None:
    """A moving average on date d is one of the averages a window containing d ranges over."""
    if (a.aggregation, b.aggregation) != ("ROLLING_MEAN_ON", "MAX_ROLLING_MEAN"):
        return None
    rule = "rolling_on_to_max"
    if a.rolling_days != b.rolling_days:
        return Outcome(rule, False, f"{a.rolling_days}-day and {b.rolling_days}-day averages "
                                    "differ")  # fmt: skip
    if b.window_start is None:
        return Outcome(rule, False, "the peak's window start (market creation) is unknown")
    if not (b.window_start <= a.window_end <= b.window_end):
        return Outcome(rule, False, f"{a.window_end} is outside {_window(b)}")
    need = _normalised(b, _whole(b))
    if need[1] is not None or need[0] is None:
        return Outcome(rule, False, "only an at-least condition carries to a peak")
    whole = _whole(a) and _whole(b)
    holds = _conditions_imply(_normalised(a, whole), (_normalised(b, whole)[0], None))
    return Outcome(
        rule, holds, f"the average for {a.window_end} {_condition(a)} "
        + ("clears" if holds else "does not clear") + f" {_condition(b)} within {_window(b)}"
    )  # fmt: skip


RULES = (same_measure_threshold, window_containment, sum_to_max, max_to_sum, rolling_on_to_max)


def _incompatible(a: Spec, b: Spec) -> str | None:
    if normal_scope(a.vessel_scope) != normal_scope(b.vessel_scope):
        return f"different vessel scopes ({a.vessel_scope!r} vs {b.vessel_scope!r})"
    if a.revision_policy == "unknown" or b.revision_policy == "unknown":
        return "a revision policy is unknown"
    if a.revision_policy != b.revision_policy:
        return f"different revision policies ({a.revision_policy} vs {b.revision_policy})"
    if a.rounding != b.rounding:
        return f"different rounding ({a.rounding or 'unknown'} vs {b.rounding or 'unknown'})"
    if (a.aggregation in MEAN_TYPES or b.aggregation in MEAN_TYPES) and a.rounding is None:
        return "the moving average's rounding is unknown"
    return None


def infer(a: Spec, b: Spec) -> Outcome | str:
    """Whether a YES on ``a`` forces a YES on ``b``: the outcome, or why no rule applies."""
    outcomes = [o for rule in RULES for o in [rule(a, b)] if o is not None]
    if not outcomes:
        return f"no derivation rule relates {a.aggregation} to {b.aggregation}"
    reason = _incompatible(a, b)
    if reason:
        return reason
    held = [o for o in outcomes if o.implies]
    return held[0] if held else outcomes[0]


@dataclass(frozen=True)
class PairResult:
    first: Spec
    second: Spec
    rule: str | None  # set when first ⇒ second was derived
    reason: str

    def dump(self) -> dict:
        return {
            "from_market": self.first.market_id,
            "to_market": self.second.market_id,
            "from_spec": self.first.spec_id,
            "to_spec": self.second.spec_id,
            "observable_key": self.first.observable_key,
            "rule": self.rule,
            "reason": self.reason,
        }


def analyse(specs: list[Spec]) -> list[PairResult]:
    """Every derivation among ``specs``, plus one not-derived reason per unrelated pair."""
    results = []
    for i, a in enumerate(specs):
        for b in specs[i + 1 :]:
            if a.observable_key != b.observable_key:
                continue
            found = []
            reasons = []
            for x, y in ((a, b), (b, a)):
                outcome = infer(x, y)
                if isinstance(outcome, Outcome) and outcome.implies:
                    found.append(PairResult(x, y, outcome.rule, outcome.reason))
                else:
                    reasons.append(outcome if isinstance(outcome, str) else outcome.reason)
            if found:
                results.extend(found)
            else:
                reason = reasons[0] if reasons[0] == reasons[1] else "; ".join(dict.fromkeys(
                    reasons))  # fmt: skip
                results.append(PairResult(a, b, None, reason))
    return results


def sync(workspace: Workspace) -> dict:
    """Bring derived implications in line with the verified, non-stale specs, in one transaction."""
    with workspace.store.transaction():
        return apply(workspace)


def apply(workspace: Workspace) -> dict:
    """``sync`` without its own transaction: callers that change specs or rules call this inside
    the transaction that makes the change, so both commit together or neither does.

    Writes new derived rows verified; re-points rows whose specs were re-verified; unverifies
    (with history) rows whose specs are no longer verified or current. A row the deriver does
    not own (``derivation`` NULL) is the user's: it is reported as confirmed and never changed.
    """
    assert workspace.db.in_transaction, "derive.apply must run inside a transaction"
    results = analyse(verified_specs(workspace))
    wanted = {(r.first.market_id, r.second.market_id): r for r in results if r.rule}
    report: dict[str, list] = {"derived": [], "confirming": [], "removed": [], "not_derived": []}
    report["not_derived"] = [r.dump() for r in results if r.rule is None]
    now = utcnow()
    existing = {
        (row["from_market"], row["to_market"]): row
        for row in workspace.store.all(
            "SELECT relationship_id,from_market,to_market,explanation,verified_at,derivation "
            "FROM relationships WHERE kind='implication'"
        )
    }
    for pair, row in existing.items():
        if row["derivation"] is None or pair in wanted or row["verified_at"] is None:
            continue
        workspace.db.execute(
            "UPDATE relationships SET verified_at=NULL WHERE relationship_id=?",
            (row["relationship_id"],),
        )
        _history(workspace, row, "derived_relationship_removed",
                 "its specs are no longer both verified and current")  # fmt: skip
        report["removed"].append(
            {"relationship_id": row["relationship_id"], "from_market": pair[0],
             "to_market": pair[1], "explanation": row["explanation"]}
        )  # fmt: skip
    for pair, result in wanted.items():
        text = explanation(result.rule, result.first, result.second)
        owned = derivation(result.rule, result.first, result.second)
        row = existing.get(pair)
        entry = result.dump()
        if row is not None and row["derivation"] is None:
            entry["relationship_id"] = row["relationship_id"]
            report["confirming"].append(entry)
            continue
        if row is None:
            rid = workspace.db.execute(
                "INSERT INTO relationships(from_market,to_market,kind,explanation,source_url,"
                "created_at,verified_at,derivation) VALUES (?,?,'implication',?,NULL,?,?,?)",
                (pair[0], pair[1], text, now, now, owned),
            ).lastrowid
            _history(workspace, {"relationship_id": rid, "from_market": pair[0],
                                 "to_market": pair[1], "explanation": text},
                     "derived_relationship_added", result.reason)  # fmt: skip
        else:
            rid = row["relationship_id"]
            if row["derivation"] != owned or row["verified_at"] is None:
                workspace.db.execute(
                    "UPDATE relationships SET explanation=?,verified_at=?,derivation=? "
                    "WHERE relationship_id=?",
                    (text, now, owned, rid),
                )
                _history(workspace, {**row, "explanation": text},
                         "derived_relationship_added", result.reason)  # fmt: skip
        entry["relationship_id"] = rid
        report["derived"].append(entry)
    return report


def _history(workspace: Workspace, row, action: str, why: str) -> None:
    detail = (
        f"{row['relationship_id']} implication {row['from_market']} {row['to_market']} "
        f"{row['explanation']}: {why}"
    )
    for market_id in (row["from_market"], row["to_market"]):
        workspace.store.history(market_id, action, detail)


def for_market(report: dict, market_id: str) -> dict:
    """The parts of a sync report that involve one market."""
    return {
        key: [e for e in entries if market_id in (e.get("from_market"), e.get("to_market"))]
        for key, entries in report.items()
    }
