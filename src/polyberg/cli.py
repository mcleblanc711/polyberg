"""Account-free entrypoint. Account code and dotenv load only under `legacy`."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import get_args

from pydantic import ValidationError

from polyberg.research.models import Orientation, VenueName, VenueRelation, canonical
from polyberg.research.service import Request, dispatch
from polyberg.research.storage import Store
from polyberg.research.workspace import Workspace


def _db(parser):
    parser.add_argument(
        "--db",
        type=Path,
        default=argparse.SUPPRESS,
        help="Research SQLite path (or POLYBERG_RESEARCH_DB)",
    )


def _selection(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--market")
    group.add_argument("--event")
    group.add_argument("--project")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="polyberg", description="Local public-market research")
    _db(parser)
    root = parser.add_subparsers(dest="command", required=True)
    root.add_parser(
        "legacy", help="Explicit legacy portfolio workspace; append prior CLI arguments"
    )
    research = root.add_parser("research", help="Account-free research workspace")
    _db(research)
    sub = research.add_subparsers(dest="operation", required=True)
    for op in [
        "init",
        "search",
        "inspect",
        "follow",
        "list",
        "show",
        "refresh",
        "refresh-manifest",
        "rewards",
        "unfollow",
        "refollow",
        "status",
        "tags",
        "archive",
        "unarchive",
        "note",
        "verify",
        "rules",
        "annotate",
        "relate",
        "compare",
        "history",
        "price-history",
        "book",
        "entry-study",
        "venue-search",
        "venue-preview",
        "venue-link",
        "venue-unlink",
        "venues",
        "relationship-verify",
        "relationship-unverify",
        "scenarios",
        "hedge",
        "spec-propose",
        "spec-set",
        "spec-verify",
        "spec-reject",
        "specs",
        "observables",
        "hedge-save",
        "hedge-studies",
        "affected",
        "observations-import",
        "observations",
        "rate-board",
        "rpc",
    ]:
        p = sub.add_parser(op)
        _db(p)
        if op in {"search", "inspect", "follow"}:
            p.add_argument("reference")
        if op == "search":
            p.add_argument("--include-closed", action="store_true")
        if op == "follow":
            p.add_argument("--project", default="default")
        if op in {"list", "refresh"}:
            _selection(p)
        if op == "refresh-manifest":
            p.add_argument("refresh_id", nargs="?", type=int)
        if op == "refresh":
            p.add_argument("--manifest", action="store_true", help="Include refresh evidence")
            p.add_argument(
                "--rewards",
                dest="include_rewards",
                action="store_true",
                help="Collect public reward configuration with each snapshot",
            )
        if op == "list":
            p.add_argument("--all", dest="all_markets", action="store_true")
            p.add_argument(
                "--include-closed", action="store_true", help="Also list ended markets"
            )
        if op in {
            "show",
            "rewards",
            "unfollow",
            "refollow",
            "status",
            "tags",
            "archive",
            "unarchive",
            "note",
            "rules",
            "annotate",
            "relate",
            "compare",
            "history",
            "price-history",
            "book",
            "venue-search",
            "venue-link",
            "venue-unlink",
            "venues",
        }:
            p.add_argument("market")
        if op in {"venue-search", "venue-preview", "venue-link"}:
            p.add_argument("--venue", choices=get_args(VenueName), required=True)
        if op == "venue-search":
            p.add_argument("--query", dest="reference", help="Override the generated search terms")
            p.add_argument("--include-closed", action="store_true")
        if op == "venue-preview":
            p.add_argument("external_id")
        if op == "venue-link":
            p.add_argument("--external-id", required=True)
            p.add_argument("--external-outcome", help="Required for multi-outcome venue markets")
            p.add_argument("--outcome", dest="outcome_id", help="Polymarket outcome ID")
            p.add_argument("--relation", choices=get_args(VenueRelation), required=True)
            p.add_argument("--orientation", choices=get_args(Orientation), default="same")
            p.add_argument("--note", dest="text", default="")
        if op == "venue-unlink":
            p.add_argument("link_id", type=int)
        if op == "venues":
            p.add_argument("--refetch", action="store_true")
        if op == "price-history":
            p.add_argument("--span", choices=["1d", "1w", "1m", "max"], default="1w")
            p.add_argument("--refetch", action="store_true")
        if op == "entry-study":
            p.description = "Compare hypothetical entries on a saved book. All prices are dollars."
            p.add_argument("snapshot_id", type=int)
            p.add_argument("outcome_id")
            p.add_argument("--shares", required=True)
            p.add_argument(
                "--bid",
                dest="bids",
                action="append",
                required=True,
                help="Repeat for independent passive alternatives",
            )
            p.add_argument("--fee-rate", required=True, help="Taker rate, e.g. 0.01 for 1%%")
            p.add_argument("--value", required=True, help="Expected payout per share")
            p.add_argument("--if-filled", help="Payout estimate conditional on a passive fill")
        if op == "status":
            p.add_argument("status")
        if op == "tags":
            p.add_argument("tags", nargs="*")
        if op in {"relate", "compare"}:
            p.add_argument("other_market")
        if op == "compare":
            p.add_argument(
                "--context", action="store_true", help="Build packet v2 (relationship context)"
            )
        if op in {"note", "annotate", "relate"}:
            p.add_argument("text")
        if op == "note":
            p.add_argument("--category", default="observation")
            p.add_argument("--source", action="append", default=[])
            p.add_argument("--published-at")
            p.add_argument("--observed-at")
        if op == "verify":
            p.add_argument("entry_id", type=int)
        if op == "annotate":
            p.add_argument("--version-id", type=int, required=True)
            p.add_argument("--kind", required=True)
            p.add_argument("--source-url", required=True)
        if op == "relate":
            p.add_argument("--kind", required=True)
            p.add_argument("--source-url")
        if op in {"relationship-verify", "relationship-unverify"}:
            p.add_argument("relationship_id", type=int)
        if op == "scenarios":
            p.add_argument("market_ids", nargs="+")
            p.add_argument(
                "--leg",
                dest="legs",
                action="append",
                default=[],
                metavar="MARKET:SIDE:SHARES:PRICE",
            )
        if op in {"hedge-studies", "affected"}:
            p.add_argument("market")
        if op == "affected":
            p.add_argument("--depth", type=int, help="1 to 3 hops (default 2)")
        if op == "rate-board":
            p.add_argument("--refresh-id", type=int)
            p.add_argument("--project", help="Project to read (default: followed markets)")
            p.add_argument(
                "--since", help="Compare with the latest snapshot at or before this ISO time"
            )
        if op in {"hedge", "hedge-save"}:
            p.add_argument("market", help="Primary market (hypothetical position)")
            p.add_argument("--side", choices=["YES", "NO"], required=True)
            p.add_argument("--shares", type=float, required=True)
            p.add_argument("--entry-price", type=float, required=True)
            p.add_argument("--candidate", dest="candidates", action="append")
            p.add_argument(
                "--sizing",
                choices=["shares", "budget", "max_loss_in_target", "min_retained_profit"],
                required=True,
            )
            p.add_argument("--size", type=float, required=True, help="The sizing mode's value")
            p.add_argument("--fee-rate", type=float, help="Override the market's taker fee rate")
            p.add_argument("--probability", action="append", default=[], metavar="SCENARIO_KEY=P")
            p.add_argument("--reduce-fraction", type=float, default=0.5)
            if op == "hedge-save":
                p.add_argument("--note", dest="text", help="Why this study was saved")
        if op == "spec-propose":
            target = p.add_mutually_exclusive_group(required=True)
            target.add_argument("--market")
            target.add_argument("--event")
        if op == "spec-set":
            p.add_argument("market")
            for name, kind in _SPEC_FLAGS:
                flag = "--" + name.replace("_", "-")
                required = name in _SPEC_REQUIRED
                p.add_argument(flag, dest=f"spec_{name}", type=kind, required=required)
        if op == "observations-import":
            p.add_argument(
                "files",
                type=Path,
                nargs="+",
                help="PortWatch CSVs: the Daily Chokepoints Data table, or chart downloads named "
                "after their chokepoint (hormuz.csv)",
            )
        if op == "observations":
            target = p.add_mutually_exclusive_group(required=True)
            target.add_argument("--market")
            target.add_argument("--observable", dest="observable_key")
        if op in {"observations-import", "observations"}:
            p.add_argument("--from", dest="date_from", help="YYYY-MM-DD")
            p.add_argument("--to", dest="date_to", help="YYYY-MM-DD")
        if op in {"spec-verify", "spec-reject"}:
            p.add_argument("spec_id", type=int)
        if op == "specs":
            p.add_argument("market_ids", nargs="+")
    projects = sub.add_parser("projects")
    _db(projects)
    project_sub = projects.add_subparsers(dest="project_operation", required=True)
    project_sub.add_parser("list")
    create = project_sub.add_parser("create")
    create.add_argument("project")
    for operation in ("add", "remove"):
        p = project_sub.add_parser(operation)
        p.add_argument("project")
        p.add_argument("market")
    packet = root.add_parser("packet", help="Canonical public research packets")
    _db(packet)
    packet_sub = packet.add_subparsers(dest="packet_operation", required=True)
    for operation in ("build", "render"):
        p = packet_sub.add_parser(operation)
        _db(p)
        if operation == "build":
            p.add_argument("--refresh-id", type=int)
            _selection(p)
            p.add_argument(
                "--depth-shares", metavar="SHARES",
                help="Build v3 with displayed depth at this size (requires --refresh-id)",
            )
            p.add_argument(
                "--context", action="store_true", help="Build packet v2 (relationship context)"
            )
        else:
            p.add_argument("packet_id")
        p.add_argument("--output-dir", type=Path)
    return parser


MAX_FILE_BYTES = 32_000_000
RPC_LIMIT = MAX_FILE_BYTES + 1_000_000

_SPEC_FLAGS = [
    ("observable_key", str),
    ("aggregation", str),
    ("window_start", str),
    ("window_end", str),
    ("rolling_days", int),
    ("operator", str),
    ("threshold", float),
    ("band_low", float),
    ("band_high", float),
    ("rounding", str),
    ("revision_policy", str),
    ("vessel_scope", str),
    ("rule_quote", str),
    ("note", str),
]
_SPEC_REQUIRED = {"observable_key", "aggregation", "window_end", "operator", "revision_policy",
                  "vessel_scope", "rule_quote"}  # fmt: skip


def _leg(spec: str) -> dict:
    parts = spec.split(":")
    if len(parts) != 4:
        raise ValueError(f"Leg {spec!r} must be MARKET:SIDE:SHARES:PRICE")
    market, side, shares, price = parts
    try:
        return {"market": market, "side": side.upper(), "shares": float(shares),
                "price": float(price)}  # fmt: skip
    except ValueError:
        raise ValueError(f"Leg {spec!r} has a non-numeric share count or price") from None


def _probability(spec: str) -> tuple[str, float]:
    key, _, value = spec.partition("=")
    try:
        return key, float(value)
    except ValueError:
        raise ValueError(f"Probability {spec!r} must be SCENARIO_KEY=P") from None


def _observation_file(path: Path) -> dict:
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"The file is larger than {MAX_FILE_BYTES // 1_000_000} MB")
    return {"content": path.read_text(encoding="utf-8-sig"), "file_name": path.name}


def _import_files(paths: list[Path], args: dict, db) -> int:
    """Import several PortWatch files in turn, each in its own transaction (M08).

    One refused file does not stop the others. Prints one entry per file, with its result or
    its refusal, and exits non-zero when any file was refused.
    """
    entries, failed = [], False
    with Store(db) as store:
        workspace = Workspace(store)
        for path in paths:
            try:
                request = Request.model_validate({**args, **_observation_file(path)})
                entries.append({"file_name": path.name, "result": dispatch(workspace, request)})
            except ValidationError:
                failed = True
                entries.append({"file_name": path.name, "error": "Invalid research request"})
            except sqlite3.Error:  # e.g. a lock held by another writer: this file only
                failed = True
                entries.append(
                    {"file_name": path.name, "error": "Research database operation failed"}
                )
            except (ValueError, OSError) as exc:
                failed = True
                error = (
                    str(exc) if isinstance(exc, ValueError) else "Research file operation failed"
                )
                entries.append({"file_name": path.name, "error": error})
    print(canonical({"files": entries}), end="")
    if failed:
        print("One or more files were refused; see their errors", file=sys.stderr)
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] == "desk":
        from polyberg.desk import main as desk_main

        return desk_main(arguments[1:])
    if arguments and arguments[0] == "account":
        from polyberg.account.cli import main as account_main

        return account_main(arguments[1:])
    if arguments and arguments[0] == "legacy":
        from polyberg.legacy_cli import main as legacy_main

        return legacy_main(arguments[1:])
    args = vars(build_parser().parse_args(arguments))
    db = args.pop("db", None)
    command = args.pop("command")
    output = args.pop("output_dir", None)
    rpc = args.get("operation") == "rpc"
    try:
        if rpc:
            # A PortWatch file travels in the request, so the limit covers its size.
            request = Request.model_validate_json(sys.stdin.read(RPC_LIMIT + 1))
        else:
            if command == "packet":
                args["operation"] = (
                    "packet" if args.pop("packet_operation") == "build" else "render"
                )
            if command == "research":
                args["operation"] = args["operation"].replace("-", "_")
            if args.get("operation") == "projects":
                action = args.pop("project_operation")
                args["operation"] = "projects" if action == "list" else f"project_{action}"
            if args.get("operation") == "scenarios":
                args["legs"] = [_leg(spec) for spec in args["legs"]]
            if args.get("operation") == "entry_study":
                operation = args.pop("operation")
                args = {"operation": operation, "entry": args}
            if args.get("operation") in {"hedge", "hedge_save"}:
                args["primary"] = {
                    "market": args.pop("market"),
                    "side": args.pop("side"),
                    "shares": args.pop("shares"),
                    "entry_price": args.pop("entry_price"),
                }
                args["sizing"] = {"mode": args.pop("sizing"), "value": args.pop("size")}
                given = args.pop("probability")
                args["scenario_probabilities"] = dict(_probability(p) for p in given) or None
            if args.get("operation") == "observations_import":
                paths = args.pop("files")
                if len(paths) > 1:
                    return _import_files(paths, args, db)
                args.update(_observation_file(paths[0]))
            if args.get("operation") == "spec_set":
                fields = {name: args.pop(f"spec_{name}") for name, _ in _SPEC_FLAGS}
                args["spec"] = {k: v for k, v in fields.items() if v is not None}
            if args.get("operation") == "note":
                published, observed = args.pop("published_at"), args.pop("observed_at")
                args["sources"] = [
                    {"url": url, "published_at": published, "observed_at": observed}
                    for url in args.pop("source")
                ]
            request = Request.model_validate(args)
        with Store(db) as store:
            result = dispatch(Workspace(store), request, output_dir=output)
        if not rpc and request.operation == "observations_import" and result["chokepoint"] is None:
            # A table import prints as it did before M08; the desktop app (rpc) gets every key.
            result = {k: v for k, v in result.items() if k != "chokepoint"}
        print(canonical(result), end="")
        return 0
    except ValidationError:
        message = "Invalid research request or public data shape"
    except sqlite3.Error:
        message = "Research database operation failed"
    except (ValueError, OSError) as exc:
        message = str(exc) if isinstance(exc, ValueError) else "Research file operation failed"
    if rpc:
        print(json.dumps({"error": message}))
    else:
        print(message, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
