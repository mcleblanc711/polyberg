"""Append-only desk events and matched-quantity evaluation."""

from collections import defaultdict, deque
from decimal import Decimal
from typing import Literal

from pydantic import Field

from .account.core import Id, Price, Strict


class Card(Strict):
    market: Id
    snapshot: Id
    topic: Id
    horizon: Id
    action: Literal["buy", "sell", "hold", "reduce", "avoid", "monitor"]
    outcome: Literal["Yes", "No"]
    thesis: str = Field(min_length=1)
    astra: str = ""
    model: str = ""
    evidence: str = ""
    counterarguments: str = ""
    invalidation: str = ""
    execution: str = ""
    forecasts: dict[Literal["user", "astra", "team"], Price]
    revises: Id | None = None


class Resolution(Strict):
    market: Id
    result: Literal["Yes", "No", "void", "disputed"]
    source: str = Field(min_length=1)
    resolved_at: str
    lessons: str = ""
    settled: bool = False


def fifo(rows, settlement=None):
    lots = deque()
    realized = Decimal(0)
    matched = Decimal(0)
    for row in rows:
        qty, price, fee = (Decimal(str(row[k])) for k in ("shares", "price", "fees"))
        side = (row["side"] or row["action"] or "").upper()
        if qty <= 0 or not 0 <= price <= 1 or fee < 0 or side not in ("BUY", "SELL"):
            raise ValueError("invalid fill")
        if side == "BUY":
            lots.append([qty, price + fee / qty])
            continue
        while qty > 0:
            if not lots:
                return {"coverage": "missing basis", "realized": None}
            n = min(qty, lots[0][0])
            realized += n * (price - lots[0][1])
            matched += n
            qty -= n
            lots[0][0] -= n
            if not lots[0][0]:
                lots.popleft()
        realized -= fee
    remaining = sum((q for q, _ in lots), Decimal(0))
    if settlement is not None:
        realized += sum(q * (settlement - cost) for q, cost in lots)
        matched += remaining
        remaining = Decimal(0)
    return dict(
        coverage="linked fills only",
        matched=str(matched),
        open=str(remaining),
        realized=str(realized) if matched else None,
    )


def evaluate(events):
    resolutions = {e["market"]: e for e in events if "result" in e}
    groups = defaultdict(list)
    seen = set()
    results = {}
    for e in events:
        if "forecasts" not in e:
            continue
        mid = e["market"]
        r = resolutions.get(mid)
        if not r or r["result"] not in ("Yes", "No") or e["at"] >= r["resolved_at"]:
            continue
        y = int(r["result"] == "Yes")
        for actor, p in e["forecasts"].items():
            p = float(p)
            b = e["baseline"]
            row = dict(
                score=(p - y) ** 2, market_score=(b - y) ** 2 if b is not None else None, p=p, y=y
            )
            results.setdefault(e["id"], {})[actor] = row
            if (mid, actor) in seen:
                continue
            seen.add((mid, actor))
            for name in (
                "all",
                "topic/" + e["topic"],
                "horizon/" + e["horizon"],
                "probability/" + str(min(9, int(p * 10))),
            ):
                groups[actor + "/" + name].append(row)
    summary = {}
    for key, rows in groups.items():
        paired = [r["market_score"] - r["score"] for r in rows if r["market_score"] is not None]
        summary[key] = dict(
            n=len(rows),
            paired=len(paired),
            improvement=sum(paired) / len(paired) if paired else None,
            **{k: sum(r[k] for r in rows) / len(rows) for k in ("score", "p", "y")},
        )
    return dict(first_forecasts=summary, all_forecasts=results)
