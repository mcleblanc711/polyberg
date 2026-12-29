"""Offline normalized events. No exchange credentials or network access."""

import hashlib
import json
import re
import sqlite3
from collections import defaultdict
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, TypeAdapter, field_validator

Id = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")]
Label = Annotated[str, Field(pattern=r"^[^\x00-\x1f\x7f]{1,240}$")]
Quantity = Annotated[Decimal, Field(gt=0, max_digits=26, decimal_places=14)]
Price = Annotated[Decimal, Field(ge=0, le=1, max_digits=16, decimal_places=14)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    @field_validator("*", check_fields=False)
    @classmethod
    def protect(cls, value):
        if isinstance(value, str) and re.search(
            r"(?i)0x[a-f0-9]{40}(?![a-f0-9])|github_pat_|gh[pousr]_|"
            r"tk_[a-z0-9]{12}|bearer |-----BEGIN",
            value,
        ):
            raise ValueError("sensitive field")
        return value


class Instrument(Strict):
    condition: Id
    asset: Id
    title: Label
    outcome: Label
    slug: Id


class Position(Instrument):
    size: Quantity


class Order(Position):
    order: Id
    side: Literal["BUY", "SELL"]
    price: Price
    matched: Decimal | None = Field(default=None, ge=0)
    status: Literal["LIVE", "CANCELED", "MATCHED"] = "LIVE"


class Event(Strict):
    version: Literal[1]
    at: PositiveInt
    source: Id


class Snapshot(Event):
    kind: Literal["snapshot"]
    complete: bool
    orders: list[Order] | None = None
    positions: list[Position] | None = None
    cash: Decimal | None = Field(default=None, ge=0)
    currency: Id | None = None


class Update(Event):
    kind: Literal["order"]
    value: Order


class Leg(Position):
    side: Literal["BUY", "SELL"]
    price: Price
    maker: Id
    segment: Id = "0"
    owned: bool


class Trade(Event):
    kind: Literal["trade"]
    trade: Id
    taker: Id
    ours: bool
    legs: list[Leg] = Field(min_length=1)
    status: Literal["MATCHED", "MINED", "RETRYING", "CONFIRMED", "FAILED"]
    matched_at: PositiveInt


class Link(Event):
    kind: Literal["disconnect", "recover"]


parse = TypeAdapter(
    Annotated[Snapshot | Update | Trade | Link, Field(discriminator="kind")]
).validate_python


def encode(x):
    return json.dumps(x, sort_keys=True, default=str, allow_nan=False, separators=(",", ":"))


def digest(x):
    return hashlib.sha256(encode(x).encode()).hexdigest()


def db_open(path):
    db = sqlite3.connect(path, timeout=10)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS holdings(id TEXT PRIMARY KEY, body TEXT);
    CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, body TEXT);
    CREATE TABLE IF NOT EXISTS state(k TEXT PRIMARY KEY, v TEXT);
    CREATE TABLE IF NOT EXISTS activity(id TEXT PRIMARY KEY, stamp INTEGER, body TEXT);
    CREATE INDEX IF NOT EXISTS by_time ON activity(stamp);
    CREATE TABLE IF NOT EXISTS outbox(id TEXT PRIMARY KEY, body TEXT, attempts INTEGER DEFAULT 0,
      due INTEGER DEFAULT 0, delivered INTEGER);
    CREATE TABLE IF NOT EXISTS audit(at INTEGER, action TEXT, details TEXT);
    """)
    return db


def get(db, k, default=None):
    row = db.execute("SELECT v FROM state WHERE k=?", (k,)).fetchone()
    return json.loads(row[0]) if row else default


def put(db, k, v):
    db.execute("INSERT OR REPLACE INTO state VALUES(?,?)", (k, encode(v)))


def audit(db, at, action, details):
    db.execute("INSERT INTO audit VALUES(?,?,?)", (at, action, encode(details)))


def enqueue(db, key, item):
    db.execute("INSERT OR IGNORE INTO outbox(id,body) VALUES(?,?)", (key, encode(item)))


def reduce_events(events):
    orders = defaultdict(list)
    trades = defaultdict(list)
    snapshots = {}
    connected = True
    for event in events:
        if isinstance(event, Link):
            connected = event.kind == "recover"
        elif isinstance(event, Trade):
            trades[event.trade].append(event)
        elif isinstance(event, Update):
            orders[event.value.order].append((event.at, event.value))
        else:
            if len({x.order for x in event.orders or []}) != len(event.orders or []):
                raise ValueError("duplicate order")
            if len({x.asset for x in event.positions or []}) != len(event.positions or []):
                raise ValueError("duplicate position")
            if event.cash is not None and not event.currency:
                raise ValueError("currency")
            for key in ("positions", "cash", "orders"):
                if getattr(event, key) is not None and event.at >= snapshots.get(key, {}).get(
                    "at", 0
                ):
                    snapshots[key] = {
                        "at": event.at,
                        "complete": event.complete,
                        "source": event.source,
                        "value": getattr(event, key),
                        "currency": event.currency,
                    }
            for o in event.orders or []:
                orders[o.order].append((event.at, o))
    fills = []
    for trade, updates in trades.items():
        t = max(updates, key=lambda u: u.at)
        terminal = {u.status for u in updates} & {"CONFIRMED", "FAILED"}
        if len(terminal) > 1 or any(
            (u.taker, u.ours, u.matched_at, sorted(map(str, u.legs)))
            != (t.taker, t.ours, t.matched_at, sorted(map(str, t.legs)))
            for u in updates
        ):
            raise ValueError("conflicting evidence")
        status = next(iter(terminal), t.status)
        keys = set()
        for leg in t.legs:
            if (leg.maker, leg.segment) in keys or (t.ours and leg.owned):
                raise ValueError("ambiguous leg")
            keys.add((leg.maker, leg.segment))
            if not (t.ours or leg.owned):
                continue
            oid = t.taker if t.ours else leg.maker
            key = digest([trade, t.taker, leg.maker, leg.segment, oid])
            fills.append(
                dict(
                    leg.model_dump(exclude={"maker", "owned", "segment"}),
                    id=key,
                    order=oid,
                    at=t.matched_at,
                    status=status,
                    role="TAKER" if t.ours else "MAKER",
                    remaining=None,
                    source=t.source,
                )
            )
    fills.sort(key=lambda f: (f["at"], f["id"]))
    current = []
    for oid, history in orders.items():
        history.sort(key=lambda pair: pair[0])
        at, o = history[-1]
        if any(
            (old.size, old.asset, old.condition, old.side) != (o.size, o.asset, o.condition, o.side)
            or (old.matched or 0) > o.size
            for _, old in history
        ):
            raise ValueError("order changed")
        legs = [f for f in fills if f["order"] == oid and f["status"] != "FAILED"]
        if any(
            (f["asset"], f["condition"], f["side"]) != (o.asset, o.condition, o.side) for f in legs
        ):
            raise ValueError("wrong leg")
        # Anchor at an observed cumulative quantity. Never subtract the same fill twice.
        for f in legs:
            anchors = [
                (ts, x.matched) for ts, x in history if ts < f["at"] and x.matched is not None
            ]
            if not anchors or not connected:
                continue
            start, base = anchors[-1]
            window = [leg for leg in legs if start < leg["at"] <= f["at"]]
            if sum(leg["at"] == f["at"] for leg in window) != 1:
                continue
            remaining = o.size - base - sum(leg["size"] for leg in window)
            if any(x["status"] != "CONFIRMED" for x in window):
                continue
            if remaining < 0:
                raise ValueError("overfill")
            f["remaining"] = remaining
        later = [leg for leg in legs if leg["at"] > at]
        left = o.size - o.matched if o.matched is not None else None
        if (not connected and o.status == "LIVE") or any(x["status"] != "CONFIRMED" for x in later):
            left = None
        if left is not None:
            left -= sum(leg["size"] for leg in later)
            if left < 0:
                raise ValueError("overfill")
        snap = snapshots.get("orders")
        if snap and at < snap["at"] and not any(x.order == oid for x in snap["value"]):
            continue
        current.append(
            dict(
                o.model_dump(),
                at=at,
                remaining=left if o.status == "LIVE" else 0,
                canceled=left if o.status == "CANCELED" else None,
            )
        )
    return json.loads(
        encode(
            dict(
                fills=fills,
                orders=current,
                snapshots={
                    k: {
                        **v,
                        "value": [x.model_dump() for x in v["value"]]
                        if k != "cash"
                        else v["value"],
                    }
                    for k, v in snapshots.items()
                },
                connected=connected,
            )
        )
    )


def ingest(db, rows, now, notify=False):
    with db:
        previous = get(db, "import", {})
        known = (
            {f["id"] for f in previous.get("fills", []) if f["status"] == "CONFIRMED"}
            if previous.get("connected")
            else set()
        )
        for row in rows:
            e = parse(row).model_dump(mode="json")
            db.execute("INSERT OR IGNORE INTO events VALUES(?,?)", (digest(e), encode(e)))
        view = reduce_events(
            parse(json.loads(r[0])) for r in db.execute("SELECT body FROM events ORDER BY rowid")
        )
        if notify and view["connected"]:
            for f in view["fills"]:
                if f["status"] == "CONFIRMED" and f["id"] not in known:
                    enqueue(db, f["id"], f)
        put(db, "import", view)
        audit(db, now, "import", [len(rows), digest(rows)])
    return view
