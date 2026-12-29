"""Read existing evidence without opening a migrating research workspace."""

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import tempfile
from pathlib import Path

from polyberg.research.models import canonical
from polyberg.research.models import digest as research_hash

from .core import digest, encode, get
from .providers import message, request, when


def evidence(path, trades):
    with_read = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        db = with_read
        db.execute("BEGIN")
        wanted = {(t["condition"], t["asset"]) for t in trades}
        refs = {}
        for pid, sha, raw, at in db.execute("SELECT * FROM packet_snapshots ORDER BY generated_at"):
            packet = json.loads(raw)
            if research_hash(canonical(packet)) != sha or pid != sha:
                raise ValueError("hash")
            for event in packet["events"]:
                for market in event["contracts"]:
                    for o in market["outcomes"]:
                        key = (market["condition_id"], o["asset_id"])
                        if key in wanted:
                            refs.setdefault(key, []).append(
                                dict(
                                    packet=pid,
                                    version=packet["schema_version"],
                                    at=at,
                                    outcome=o["outcome_id"],
                                )
                            )
        from datetime import datetime

        for t in trades:
            matches = refs.get((t["condition"], t["asset"]), [])
            prior = [r for r in matches if datetime.fromisoformat(r["at"]).timestamp() <= t["at"]]
            t["packet"] = prior[-1] if prior else None
            t["later_packet"] = matches[len(prior)] if len(matches) > len(prior) else None
            t["prices"] = {}
            for at, url, points, warnings in db.execute(
                """SELECT retrieved_at,source_url,points,warnings
              FROM price_history_fetches JOIN outcomes USING(outcome_id)
              WHERE asset_id=? ORDER BY fetch_id""",
                (t["asset"],),
            ):
                if not url.startswith(
                    ("https://data-api.polymarket.com/", "https://clob.polymarket.com/")
                ):
                    continue
                retrieved = datetime.fromisoformat(at).timestamp()
                for p in json.loads(points):
                    before = p["t"] <= t["at"]
                    label = (
                        "captured"
                        if retrieved <= t["at"] and before
                        else "reconstructed"
                        if before
                        else "subsequent"
                    )
                    old = t["prices"].get(label)
                    if old and abs(old["t"] - t["at"]) < abs(p["t"] - t["at"]):
                        continue
                    t["prices"][label] = dict(
                        t=p["t"],
                        p=p["p"],
                        r=p["r"],
                        retrieved=at,
                        url=url.split("?")[0],
                        warning=bool(json.loads(warnings)),
                    )
    finally:
        with_read.close()


def health(db, now):
    last = get(db, "success")
    monitor = get(db, "monitor")
    status = get(db, "status", {})
    return dict(
        last_success=last,
        errors=get(db, "errors", []),
        monitor=monitor,
        disconnected=not monitor or now - monitor > 120 or bool(get(db, "errors")),
        stale=not last or now - last > 120 or status.get("age", 0) + status.get("lag", 0) > 120,
        status=status,
        activity=get(db, "activity"),
        observed_delay_seconds=db.execute(
            "SELECT max(json_extract(body,'$.observed')-stamp) FROM activity WHERE stamp>=?",
            (max(now - 86400, get(db, "baseline", now) + 1),),
        ).fetchone()[0],
        delivery=get(db, "delivery"),
        failure=get(db, "failure"),
        pending=db.execute("SELECT count(*) FROM outbox WHERE delivered IS NULL").fetchone()[0],
        confirmed_live=False,
        public_notices=get(db, "enabled", False),
    )


def report(db, cfg, now, since):
    v = get(db, "import", {})
    snap = v.get("snapshots", {})
    positions = max(
        filter(None, [get(db, "positions"), snap.get("positions")]),
        key=lambda p: p["at"],
        default=None,
    )
    trades = [
        json.loads(r[0]) for r in db.execute("SELECT body FROM activity WHERE stamp>=?", (since,))
    ]
    trades.extend(dict(f, order=digest(f["order"])) for f in v.get("fills", []) if f["at"] >= since)
    trades.sort(key=lambda f: f["at"], reverse=True)
    evidence_state = "unconfigured"
    if cfg.get("research_db"):
        try:
            evidence(cfg["research_db"], trades)
            evidence_state = "checked"
        except (sqlite3.Error, ValueError, KeyError, TypeError, OSError):
            evidence_state = "unavailable or invalid"
            for t in trades:
                for field in ("packet", "later_packet", "prices"):
                    t.pop(field, None)
    orders = [dict(o, order=digest(o["order"])) for o in v.get("orders", [])]
    return dict(
        version="private_v1",
        research=evidence_state,
        at=now,
        since=since,
        health=health(db, now),
        zone=cfg.get("timezone", "UTC"),
        positions=positions,
        cash=snap.get("cash"),
        orders=orders,
        import_connected=v.get("connected"),
        order_snapshot={k: v for k, v in snap.get("orders", {}).items() if k != "value"},
        trades=trades,
    )


def health_lines(h, z):
    def stamp(key):
        return when(h[key], z) if h[key] else "never"

    return [
        f"Last successful sync {stamp('last_success')} · "
        + ("stale" if h["stale"] else "fresh")
        + (" · monitor disconnected or stopped" if h["disconnected"] else " · monitor active"),
        "Unavailable sources · " + (", ".join(h["errors"]) or "none reported"),
        ("Public notices enabled" if h["public_notices"] else "Confirmed only")
        + f" · pending {h['pending']} · last delivery {stamp('delivery')}"
        + f" · last failure {stamp('failure')}",
    ]


def render(doc):
    z = doc["zone"]
    out = [
        "# Private account review · " + when(doc["at"], z),
        "Confirmed live monitoring unavailable. Public trades may be delayed. Sources can overlap.",
        "Compare decisions with captured evidence only. Flag gaps and separate later observations.",
        "## Health",
        "Research evidence · " + doc["research"],
        *health_lines(doc["health"], z),
    ]
    for name in ("cash", "positions"):
        x = doc[name]
        out.append("## " + name.title())
        if not x:
            out.append("Unknown")
            continue
        out.append(f"{x['source']} · {when(x['at'], z)} · complete={x['complete']}")
        if name == "cash":
            out.append(f"{x['value']} {x['currency']}")
        for p in x["value"] if name == "positions" else []:
            out.append(f"- {p['title']} / {p['outcome']} · {p['size']} shares")
    out.append("## Imported orders · current state unverified")
    snapshot = doc["order_snapshot"]
    if snapshot:
        out.append(
            f"{snapshot['source']} · {when(snapshot['at'], z)} · complete={snapshot['complete']}"
        )
    else:
        out.append("Coverage unknown")
    for o in doc["orders"]:
        out.append(
            f"- {o['status']} {o['side']} {o['title']} / {o['outcome']} @ {o['price']} "
            f"· remaining {o['remaining'] if o['remaining'] is not None else 'unknown'} "
            f"· observed {when(o['at'], z)}"
        )
    if doc["import_connected"] is False:
        out.append("Imported history has an unresolved disconnect.")
    out.append("## Trades since " + when(doc["since"], z))
    if not doc["trades"]:
        out.append("No recorded trades in this window. Coverage may be incomplete.")
    for f in doc["trades"]:
        out.append(message(f, z) if f["status"] in ("UNVERIFIED", "CONFIRMED") else encode(f))
        out.append(
            "Prior packet "
            + (f.get("packet") or {}).get("packet", "unknown")
            + (" · price history unknown" if not f.get("prices") else "")
        )
        for label, point in f.get("prices", {}).items():
            out.append(
                f"- {label.title()} · {point['p']} at {when(point['t'], z)} "
                f"· {point['r']}s buckets · retrieved {point['retrieved']}"
            )
    return "\n\n".join(out) + "\n"


def files(doc):
    data = {"account.json": canonical(doc).encode(), "morning.md": render(doc).encode()}
    manifest = dict(
        version=1, at=doc["at"], files={n: hashlib.sha256(b).hexdigest() for n, b in data.items()}
    )
    data["manifest.json"] = canonical(manifest).encode()
    return digest(manifest), data


def publish(root, key, data):
    target = root / key
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp) / "packet"
        stage.mkdir(mode=0o700)
        for name, b in data.items():
            (stage / name).write_bytes(b)
        if target.exists() or target.is_symlink():
            raise ValueError("exists")
        stage.rename(target)


def verify(root, key):
    if not re.fullmatch("[a-f0-9]{64}", key):
        raise ValueError("id")
    path = root / key
    if path.is_symlink() or any(x.is_symlink() for x in path.iterdir()):
        raise ValueError("link")
    expected, data = files(json.loads((path / "account.json").read_bytes()))
    if (
        key != expected
        or set(p.name for p in path.iterdir()) != set(data)
        or any((path / n).read_bytes() != b for n, b in data.items())
    ):
        raise ValueError("checksum")
    return data


def destination(cfg, token, read=request):
    path = Path(cfg["checkout"])
    repo = cfg["repository"]
    if (
        any((parent / ".git").exists() for parent in path.parents)
        or path in Path(__file__).resolve().parents
        or not token
        or path.resolve() != path
        or not (path / ".git").is_dir()
        or (path / ".git").is_symlink()
        or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo)
    ):
        raise ValueError("checkout")

    def git(*args):
        return subprocess.check_output(
            ["git", "-C", str(path), *args],
            stderr=subprocess.DEVNULL,
            text=True,
            env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        ).strip()

    if git("remote") != "origin" or Path(git("rev-parse", "--show-toplevel")) != path:
        raise ValueError("remote")
    for flags in ([], ["--push"]):
        url = git("remote", "get-url", "--all", *flags, "origin").removesuffix(".git")
        if url not in ("https://github.com/" + repo, "git@github.com:" + repo):
            raise ValueError("url")
    info = read("https://api.github.com/repos/" + repo, token)
    if (
        info["id"] != cfg["repository_id"]
        or info["full_name"] != repo
        or info["private"] is not True
        or info["visibility"] != "private"
    ):
        raise ValueError("visibility")
    return path
