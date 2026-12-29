"""Explicit opt-in account commands. Never load repository configuration."""

import argparse
import json
import os
import re
import signal
import sys
import time
import tomllib
from datetime import UTC, datetime
from pathlib import Path

from .core import audit, db_open, digest, encode, get, ingest, put
from .packet import destination, files, health, publish, render, report, verify
from .providers import drain, ntfy, sync


def guard(path):
    if path.resolve() != path or any(
        (p / ".git").exists() or (p / ".git").is_symlink() for p in (path, *path.parents)
    ):
        raise ValueError("unsafe path")
    if (
        path.exists()
        and os.name == "posix"
        and (path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077)
    ):
        raise ValueError("permissions")


def rows(path):
    raw = path.read_text(encoding="utf8")
    if path.suffix == ".jsonl":
        return [json.loads(line) for line in raw.splitlines() if line.strip()]
    value = json.loads(raw)
    return value if isinstance(value, list) else [value]


def replay(path):
    db = db_open(":memory:")
    alerts = []
    for e in rows(path):
        view = ingest(db, [e], e["at"], True)
        drain(db, lambda k, m: alerts.append(m), e["at"])
    print(encode(dict(alerts=alerts, orders=view["orders"])))
    return 0


def monitor(db, cfg, secret, root):
    import fcntl

    def stop(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    failures = 0

    with (root / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            while True:
                now = int(time.time())
                with db:
                    put(db, "monitor", now)
                failures = 0 if sync(db, cfg, now) else failures + 1
                if "access_restricted" in get(db, "errors", []):
                    print("Public feed access restricted. Monitor stopped.", file=sys.stderr)
                    return
                if cfg.get("policy") == "public_observed":
                    drain(
                        db,
                        lambda key, msg: ntfy(cfg, secret("ntfy"), key, msg),
                        now,
                        cfg.get("timezone", "UTC"),
                    )
                time.sleep(min(300, 30 * 2 ** min(4, failures)))
        finally:
            with db:
                put(db, "monitor", None)


def run(args):
    op = args.op
    if op == "replay":
        return replay(args.file)
    home = Path.home().resolve()
    conf = home / ".config/polyberg-account"
    root = home / ".local/share/polyberg-account"
    config = conf / "config.toml"
    packets = root / "packets"
    for path in (conf, root, conf / "secrets", root / "imports", packets):
        guard(path)
        if op == "init":
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
    guard(config)
    if op == "init":
        if not config.exists():
            with config.open("x") as f:
                f.write('policy = "confirmed_only"\ntimezone = "America/Edmonton"\n# wallet = ""\n')
        print(config)
        print(
            "Before sync, uncomment wallet and enter your public Polymarket account address.",
            file=sys.stderr,
        )
        return 0
    cfg = tomllib.loads(config.read_text())
    if op in ("sync", "monitor"):
        wallet = cfg.get("wallet")
        if not isinstance(wallet, str) or not re.fullmatch("0[xX][0-9a-fA-F]{40}", wallet):
            print(
                f"Edit {config} and set wallet to your public Polymarket account address "
                "(0x followed by 40 hexadecimal characters). Remove the leading #.",
                file=sys.stderr,
            )
            return 1

    def secret(name):
        path = conf / "secrets" / name
        guard(path)
        return path.read_text().strip()

    for p in root.iterdir():
        guard(p)
    db = db_open(root / "account.sqlite3")
    if cfg.get("wallet") and get(db, "wallet") not in (None, digest(cfg["wallet"].lower())):
        raise ValueError("workspace bound to different wallet")
    now = int(time.time())
    if op == "import":
        guard(args.file.absolute())
        ingest(db, rows(args.file), now)
    elif op == "monitor":
        monitor(db, cfg, secret, root)
    elif op == "health":
        h = health(db, now)
        print(encode(h))
        return int(h["stale"] or h["disconnected"] or h["pending"] > 0)
    elif op == "sync":
        if not sync(db, cfg, now):
            print(
                "Sync incomplete. Check these sources with polyberg account health:",
                ", ".join(get(db, "errors")),
                file=sys.stderr,
            )
            return 1
        print("Sync complete. Status, positions and activity refreshed.")
    elif op == "packet" and args.action != "build":
        if args.action != "check":
            data = verify(packets, args.id)
        if args.action in ("export", "check"):
            checkout = destination(cfg, secret("github"))
            if args.action == "export":
                publish(checkout, args.id, data)
        with db:
            audit(db, now, args.action, [args.id, cfg.get("repository_id")])
        print("Verified", args.id or "destination")
    else:
        if op == "morning" and cfg.get("wallet") and not args.offline:
            sync(db, cfg, now)
        since = now - 86400
        if args.since:
            start = datetime.fromisoformat(args.since)
            since = int((start if start.tzinfo else start.replace(tzinfo=UTC)).timestamp())
        db.execute("BEGIN")
        doc = report(db, cfg, now, since)
        db.commit()
        if op == "packet":
            key, data = files(doc)
            if (packets / key).exists():
                verify(packets, key)
            else:
                publish(packets, key, data)
            with db:
                audit(db, now, "packet", key)
            print(key)
        else:
            print(render(doc))
    return 0


def main(argv):
    parser = argparse.ArgumentParser(prog="polyberg account")
    sub = parser.add_subparsers(dest="op", required=True)
    for name in (
        "init",
        "sync",
        "health",
        "monitor",
        "import",
        "replay",
        "morning",
        "history",
        "packet",
    ):
        p = sub.add_parser(name)
        if name in ("import", "replay"):
            p.add_argument("--file", type=Path, required=True)
        if name == "morning":
            p.add_argument("--offline", action="store_true")
        if name in ("morning", "history", "packet"):
            p.add_argument("--since")
        if name == "packet":
            p.add_argument("action", choices=["build", "verify", "check", "export"])
            p.add_argument("id", nargs="?")
    args = parser.parse_args(argv)
    mask = os.umask(0o077)
    try:
        return run(args)
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        print(
            f"Account {args.op} failed ({type(exc).__name__}). Check paths and input.",
            file=sys.stderr,
        )
        return 1
    finally:
        os.umask(mask)
