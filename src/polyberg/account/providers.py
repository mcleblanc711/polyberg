"""Separate public GET and optional notification transports."""

import json
import re
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

from polyberg.http import DEFAULT_USER_AGENT

from .core import Leg, Position, audit, digest, encode, enqueue, get, put


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(url, token=None, data=None, headers=None):
    if urlsplit(url).scheme != "https" or urlsplit(url).username is not None:
        raise ValueError("HTTPS required")
    req = Request(url, data=data, headers=headers or {})
    if token:
        req.add_unredirected_header("Authorization", "Bearer " + token)
    with build_opener(NoRedirect()).open(req, timeout=15) as response:
        body = response.read(8_000_001)
        if len(body) > 8_000_000:
            raise ValueError("oversize")
        return json.loads(body, parse_float=Decimal)


def fetch(route, params):
    url = "https://data-api.polymarket.com/v2/" + route
    if params:
        url += "?" + urlencode(params)
    return request(url, headers={"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/json"})


def pages(read, route, wallet, until=0):
    params = {"user": wallet, "limit": 100}
    if route == "positions":
        params["status"] = "OPEN"
    seen = set()
    for _ in range(1000):
        page = read(route, params.copy())
        p = page["pagination"]
        data = page["data"]
        if not isinstance(data, list):
            raise ValueError("data")
        for row in data:
            if row["proxy_wallet"].lower() != wallet:
                raise ValueError("account")
            yield row
        cursor = p["next_cursor"]
        if p["has_more"] is False and cursor is None:
            return
        if p["has_more"] is not True or not cursor or cursor in seen or not data:
            raise ValueError("cursor")
        if until and all(row["timestamp"] < until for row in data):
            return
        params["cursor"] = cursor
        seen.add(cursor)
    raise ValueError("page limit")


def instrument(row):
    return dict(
        condition=row["condition_id"],
        asset=row.get("token_id") or row.get("position_id"),
        title=row["title"],
        slug=row["event_slug"],
        outcome=row["outcome"],
        size=row.get("current_size", row.get("size")),
    )


def sync(db, cfg, now, read=fetch):
    wallet = cfg["wallet"].lower()
    if not re.fullmatch("0x[a-f0-9]{40}", wallet) or get(db, "wallet", digest(wallet)) != digest(
        wallet
    ):
        raise ValueError("wallet")
    errors = []
    with db:
        db.execute("BEGIN IMMEDIATE")
        if get(db, "wallet", digest(wallet)) != digest(wallet):
            raise ValueError("wallet")
        put(db, "wallet", digest(wallet))
        for route in ("status", "positions", "activity"):
            try:
                if route == "status":
                    d = read(route, {})["data"]
                    put(
                        db,
                        "status",
                        dict(
                            at=now, age=int(d["age_seconds"]), lag=int(d["serving"]["lag_seconds"])
                        ),
                    )
                elif route == "positions":
                    values = [
                        Position(**instrument(r)).model_dump(mode="json")
                        for r in pages(read, route, wallet)
                    ]
                    if len({x["asset"] for x in values}) != len(values):
                        raise ValueError("duplicates")
                    db.execute(
                        "INSERT OR IGNORE INTO holdings VALUES(?,?)",
                        (digest(values), encode(values)),
                    )
                    put(
                        db,
                        "positions",
                        dict(at=now, value=values, source="v2/positions", complete=True),
                    )
                else:
                    last = get(db, "activity", {})
                    cutoff = (
                        max(0, last.get("at", 0) - 3600) if now - last.get("full", 0) < 86400 else 0
                    )
                    counts = Counter()
                    items = {}
                    newest = 0
                    for r in pages(read, route, wallet, cutoff):
                        if r["type"] != "TRADE":
                            continue
                        stamp = r["timestamp"]
                        if type(stamp) is not int or not 0 < stamp <= now + 300:
                            raise ValueError("timestamp")
                        newest = max(stamp, newest)
                        leg = Leg(
                            **instrument(r),
                            side=r["side"],
                            price=r["price"],
                            maker="unknown",
                            owned=True,
                        )
                        trade = dict(
                            leg.model_dump(mode="json", exclude={"maker", "owned", "segment"}),
                            status="UNVERIFIED",
                            remaining=None,
                            at=stamp,
                            source="v2/activity",
                        )
                        if not r["transaction_hash"]:
                            raise ValueError("hash")
                        key = digest(
                            [
                                r["transaction_hash"],
                                stamp,
                                leg.asset,
                                leg.side,
                                leg.size.normalize(),
                                leg.price.normalize(),
                            ]
                        )
                        counts[key] += 1
                        items[key] = trade
                    baseline = get(db, "baseline", now)
                    enabled = cfg.get("policy") == "public_observed" and get(db, "enabled", False)
                    for key, f in items.items():
                        for i in range(counts[key]):
                            uid = digest([key, i])
                            f.update(
                                observations=counts[key],
                                id=uid,
                                ambiguous=counts[key] > 1,
                                observed=now,
                            )
                            added = db.execute(
                                "INSERT OR IGNORE INTO activity VALUES(?,?,?)",
                                (uid, f["at"], encode(f)),
                            ).rowcount
                            if added and enabled and f["at"] > baseline and not i:
                                enqueue(db, uid, f)
                    put(db, "baseline", baseline)
                    put(db, "enabled", cfg.get("policy") == "public_observed")
                    put(
                        db,
                        "activity",
                        dict(
                            at=now,
                            full=last["full"] if cutoff else now,
                            newest=newest,
                            rows=sum(counts.values()),
                            checksum=digest(sorted(counts.items())),
                        ),
                    )
            except HTTPError as exc:
                errors.append(f"{route} HTTP {exc.code}")
                if exc.code in (401, 403, 451):
                    errors.append("access_restricted")
                    break
                if exc.code == 429:
                    break
            except (
                HTTPException,
                OSError,
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
                ArithmeticError,
            ):
                errors.append(route)
        put(db, "errors", errors)
        if not errors:
            put(db, "success", now)
        audit(
            db,
            now,
            "sync",
            dict(
                errors=errors,
                activity=get(db, "activity"),
                positions=digest((get(db, "positions") or {}).get("value")),
            ),
        )
    return not errors


def when(t, zone="UTC"):
    return datetime.fromtimestamp(t, UTC).astimezone(ZoneInfo(zone)).isoformat()


def message(f, zone):
    prefix = (
        "Confirmed fill"
        if f["status"] == "CONFIRMED"
        else "Unverified public trade (may be delayed)"
    )
    return (
        f"{prefix} · {f['side']} · {f['title']} / {f['outcome']}\n"
        f"{f['size']} shares @ {f['price']} · {when(f['at'], zone)} · remaining "
        f"{f['remaining'] if f['remaining'] is not None else 'unknown'}\n"
        + (f"{f['observations']} indistinguishable observations\n" if f.get("ambiguous") else "")
        + f"https://polymarket.com/event/{f['slug']}"
    )


def ntfy(cfg, token, key, body):
    url = cfg["ntfy"]
    if not re.fullmatch(r"https://[\w.-]+(:[0-9]+)?/[\w-]+", url) or not token:
        raise ValueError("notification configuration")
    if not request(url, token, body.encode(), {"X-Sequence-ID": key[:32]}).get("id"):
        raise ValueError("delivery")


def drain(db, send, now, zone="UTC"):
    for key, raw, n in db.execute(
        "SELECT id,body,attempts FROM outbox WHERE delivered IS NULL AND due<=? ORDER BY rowid",
        (now,),
    ).fetchall():
        try:
            send(key, message(json.loads(raw), zone))
        except Exception:
            with db:
                db.execute(
                    "UPDATE outbox SET attempts=attempts+1,due=? WHERE id=?",
                    (now + min(3600, 30 * 2 ** min(n, 7)), key),
                )
                put(db, "failure", now)
        else:
            with db:
                db.execute("UPDATE outbox SET delivered=? WHERE id=?", (now, key))
                put(db, "delivery", now)
