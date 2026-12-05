"""Where an observed series stands against a verified measurement spec (M06).

Plain arithmetic on stored rows: the aggregate so far over the spec window, days elapsed and
remaining, missing dates, and whether the condition is already settled by the data. Nothing is
projected or forecast. A status of ``open`` means the stored data does not settle it yet.

Vintages: the series is evaluated as it stood after each import (every row up to that import),
so a ``sticky_first_qualifying`` spec can report that an earlier vintage met the condition even
when a later revision dropped below it.
"""

from __future__ import annotations

import math
from datetime import date, timedelta

from polyberg.research import measurement
from polyberg.research.measurement import MEAN_TYPES
from polyberg.research.models import ObservedPoint as SeriesPoint
from polyberg.research.models import ObservedReadout as Readout
from polyberg.research.models import StrictModel
from polyberg.research.observations import store
from polyberg.research.specs.portwatch import UNSTATED_SCOPE
from polyberg.research.workspace import Workspace

RISING = ("SUM", "MAX", "MAX_ROLLING_MEAN", "FIRST_PASSAGE_BY")
FALLING = ("MIN",)
ROUNDED = ("whole_number_half_up", "whole_number_chart")
DISPLAY_LEAD_DAYS = 14
_ALL = {"container", "dry_bulk", "general_cargo", "roro", "tanker"}
_SCOPE_WORDS = {
    "container": "container",
    "dry bulk": "dry_bulk",
    "general cargo": "general_cargo",
    "roll-on/roll-off": "roro",
    "ro-ro": "roro",
    "tanker": "tanker",
    "cargo": "cargo",
}


class ComparedPoint(StrictModel):
    date: str
    value: float


def categories(scope: str) -> list[str] | str:
    """The vessel categories a spec's scope sums, or the reason it cannot be read."""
    if scope == UNSTATED_SCOPE:
        return ["total"]
    words = [w.strip() for w in scope.split(",")]
    unknown = [w for w in words if w not in _SCOPE_WORDS]
    if unknown:
        return f"the vessel scope ({', '.join(unknown)}) has no PortWatch category"
    chosen = {_SCOPE_WORDS[w] for w in words}
    if chosen in (_ALL, {"cargo", "tanker"}):
        return ["total"]
    if "cargo" in chosen and chosen & (_ALL - {"tanker"}):
        return "the vessel scope counts cargo and a cargo type twice"
    return sorted(chosen)


def _days(start: str, end: str) -> list[str]:
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    return [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]


def _shift(day: str, days: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=days)).isoformat()


def _holds(spec, x: float) -> bool:
    if spec.operator == "between":
        return spec.band_low <= x <= spec.band_high
    return {
        ">=": x >= spec.threshold,
        ">": x > spec.threshold,
        "<=": x <= spec.threshold,
        "<": x < spec.threshold,
    }[spec.operator]


def _rounded(spec, x: float | None) -> float | None:
    if x is None or spec.rounding not in ROUNDED:
        return x
    return float(math.floor(x + 0.5))


def _daily(rows: list[dict], cats: list[str]) -> dict[str, int]:
    """date -> the scope's total, for dates where every category has a value."""
    per: dict[str, dict[str, int]] = {}
    for row in rows:  # rows are oldest first, so the last value per key is the latest
        per.setdefault(row["observation_date"], {})[row["vessel_category"]] = row["value"]
    return {d: sum(v[c] for c in cats) for d, v in per.items() if all(c in v for c in cats)}


def _mean(daily: dict[str, int], day: str, k: int) -> float | None:
    values = [daily.get(_shift(day, -i)) for i in range(k)]
    return None if any(v is None for v in values) else sum(values) / k


def _evaluate(spec, daily: dict[str, int], through: str | None) -> dict:
    start, end = spec.window_start, spec.window_end
    lookback = (spec.rolling_days or 1) - 1
    last = min(end, through) if through else None
    span = [] if last is None or last < start else _days(start, last)
    needed = [] if last is None or last < start else _days(_shift(start, -lookback), last)
    missing = [d for d in needed if d not in daily]
    present = [daily[d] for d in span if d in daily]
    agg = spec.aggregation
    value: float | None = None
    compared: list[tuple[str, float]] = []
    if agg == "SUM" and present:
        value = float(sum(present))
        running = 0
        for d in span:
            running += daily.get(d, 0)
            compared.append((d, float(running)))
    elif agg in ("MAX", "FIRST_PASSAGE_BY") and present:
        value = float(max(present))
    elif agg == "MIN" and present:
        value = float(min(present))
    elif agg == "MEAN" and present:
        value = sum(present) / len(present)
    elif agg in ("ROLLING_MEAN_ON", "MAX_ROLLING_MEAN"):
        means = [(d, _mean(daily, d, spec.rolling_days)) for d in span]
        compared = [(d, m) for d, m in means if m is not None]
        if agg == "ROLLING_MEAN_ON":
            value = dict(compared).get(end)
        elif compared:
            value = max(m for _, m in compared)
    if agg not in ("SUM", "ROLLING_MEAN_ON", "MAX_ROLLING_MEAN"):
        compared = [(d, float(daily[d])) for d in span if d in daily]
    complete = last == end and not missing
    x = _rounded(spec, value)
    status = "open"
    if x is not None:
        holds = _holds(spec, x)
        if agg in RISING:
            if spec.operator in (">=", ">") and holds:
                status = "met"
            elif spec.operator in ("<=", "<") and not holds:
                status = "not_met"
            elif spec.operator == "between" and x > spec.band_high:
                status = "not_met"
            elif complete:
                status = "met" if holds else "not_met"
        elif agg in FALLING:
            if spec.operator in ("<=", "<") and holds:
                status = "met"
            elif spec.operator in (">=", ">") and not holds:
                status = "not_met"
            elif spec.operator == "between" and x < spec.band_low:
                status = "not_met"
            elif complete:
                status = "met" if holds else "not_met"
        elif complete:
            status = "met" if holds else "not_met"
    elif complete:
        status = "not_met"
    return {"value": value, "compared_value": x, "status": status, "missing": missing,
            "last": last, "compared": compared}  # fmt: skip


def spec_range(spec) -> tuple[str, str]:
    """The dates a spec reads: its window, plus a rolling mean's lookback."""
    lookback = (spec.rolling_days or 1) - 1
    return _shift(spec.window_start, -lookback), spec.window_end


def readout(workspace: Workspace, spec) -> tuple[Readout | None, list[ComparedPoint], str | None]:
    """A verified, non-stale spec's read-out, its compared series, or the reason there is none."""
    cats = categories(spec.vessel_scope)
    if isinstance(cats, str):
        return None, [], cats
    if spec.window_start is None:
        return None, [], "the spec's window start is unknown"
    # A mean can fall between whole numbers, so how it is rounded decides the verdict. Only the
    # roundings the read-out applies are read; any other declines rather than being ignored.
    # Counts, totals, maxima and minima are whole numbers, which every rounding leaves alone.
    if spec.aggregation in MEAN_TYPES and spec.rounding not in (None, *ROUNDED):
        return None, [], f"the read-out does not apply the spec's rounding ({spec.rounding})"
    key = spec.observable_key
    first, last = spec_range(spec)
    rows = store.vintages(workspace, key, first, last)
    through = store.data_through(workspace, key)
    if through is None:
        return None, [], "no observations are stored for this observable"
    latest = _evaluate(spec, _daily(rows, cats), through)

    met_any = first_met = None
    if spec.revision_policy == "sticky_first_qualifying":
        met_any = False
        imports = {i["import_id"]: i for i in store.imports(workspace)}
        for import_id in sorted(imports):
            state = [r for r in rows if r["import_id"] <= import_id]
            state_through = max((r["observation_date"] for r in state), default=None)
            if _evaluate(spec, _daily(state, cats), state_through)["status"] == "met":
                met_any, first_met = True, imports[import_id]["imported_at"]
                break
    revised = sorted({r["observation_date"] for r in rows
                      if r["vintages"] > 1 and r["vessel_category"] in cats})  # fmt: skip
    total = len(_days(spec.window_start, spec.window_end))
    elapsed = (
        0
        if latest["last"] is None or latest["last"] < spec.window_start
        else len(_days(spec.window_start, latest["last"]))
    )
    status = "met" if met_any else latest["status"]
    result = Readout(
        spec_id=spec.spec_id, market_id=spec.market_id, observable_key=key,
        aggregation=spec.aggregation, operator=spec.operator, threshold=spec.threshold,
        band_low=spec.band_low, band_high=spec.band_high, rolling_days=spec.rolling_days,
        rounding=spec.rounding, revision_policy=spec.revision_policy, categories=cats,
        window_start=spec.window_start, window_end=spec.window_end, data_through=through,
        days_total=total, days_elapsed=elapsed, days_remaining=total - elapsed,
        missing_dates=latest["missing"], value=latest["value"],
        compared_value=latest["compared_value"], latest_status=latest["status"],
        met_in_any_vintage=met_any, first_met_at=first_met, status=status,
        revised_dates=revised,
    )  # fmt: skip
    compared = [ComparedPoint(date=d, value=v) for d, v in latest["compared"]]
    return result, compared, None


def series(
    workspace: Workspace, key: str, cats: list[str], start: str, end: str
) -> list[SeriesPoint]:
    rows = store.vintages(workspace, key, start, end)
    by_date: dict[str, dict[str, dict]] = {}
    for row in rows:
        if row["vessel_category"] in cats:
            by_date.setdefault(row["observation_date"], {})[row["vessel_category"]] = row
    points = []
    for day in sorted(by_date):
        latest = by_date[day]
        complete = all(c in latest for c in cats)
        points.append(
            SeriesPoint(
                date=day,
                value=sum(latest[c]["value"] for c in cats) if complete else None,
                first_seen_at=max(latest[c]["first_seen_at"] for c in latest),
                vintages=max(latest[c]["vintages"] for c in latest),
            )
        )
    return points


def for_market(workspace: Workspace, market_id: str) -> dict:
    """The Observed data card: the spec, its read-out (or why none), and the series."""
    workspace.require(market_id)
    spec = measurement.current(workspace, market_id)
    if spec is None:
        return {"market_id": market_id, "spec": None, "readout": None, "compared": [],
                "series": [], "reason": "the market has no measurement spec"}  # fmt: skip
    view = measurement.view(workspace, spec)
    base = {"market_id": market_id, "spec": view.model_dump(), "readout": None, "compared": [],
            "series": [], "reason": None}  # fmt: skip
    if view.effective != "verified":
        base["reason"] = f"the spec is {view.effective}, not verified"
        return base
    result, compared, reason = readout(workspace, view)
    if reason is not None:
        base["reason"] = reason
        return base
    first, last = spec_range(view)
    base["readout"] = result.model_dump()
    base["compared"] = [c.model_dump() for c in compared]
    base["series"] = [
        p.model_dump()
        for p in series(workspace, view.observable_key, result.categories,
                        _shift(first, -DISPLAY_LEAD_DAYS), last)
    ]  # fmt: skip
    return base
