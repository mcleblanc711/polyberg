"""Affected contracts (M05): which stored markets a market reaches through relationships.

A breadth-first search over relationships of every class (except withdrawn derived
implications, which are history), in both directions, and over shared
observables (markets whose current, not rejected, measurement spec reads the same
``observable_key``). Plain Python over SQLite. Each market is reported once, at its shortest
distance, with the first path found in a fixed order, so the result is deterministic and the
search ends on cycles.
"""

from __future__ import annotations

from datetime import UTC, datetime

from polyberg.research.models import RELATIONSHIP_CLASSES, Identification, is_ended
from polyberg.research.workspace import Workspace

DEFAULT_DEPTH = 2
MAX_DEPTH = 3


def _observables(workspace: Workspace) -> dict[str, str]:
    """market_id -> observable_key of its current spec, unless that spec is rejected."""
    rows = workspace.store.all(
        "SELECT s.market_id, s.observable_key, s.status FROM measurement_specs s JOIN "
        "(SELECT market_id, MAX(spec_id) AS spec_id FROM measurement_specs GROUP BY market_id) "
        "latest USING (market_id, spec_id)"
    )
    return {r["market_id"]: r["observable_key"] for r in rows if r["status"] != "rejected"}


def _edges(workspace: Workspace) -> dict[str, list[dict]]:
    """Every market's outgoing steps, sorted so traversal order is fixed."""
    edges: dict[str, list[dict]] = {}
    # A derived implication whose specs stopped holding is kept as history, not as a link.
    for row in workspace.store.all(
        "SELECT relationship_id, from_market, to_market, kind, verified_at FROM relationships "
        "WHERE derivation IS NULL OR verified_at IS NOT NULL ORDER BY relationship_id"
    ):
        step = {
            "kind": row["kind"],
            "relationship_class": RELATIONSHIP_CLASSES[row["kind"]],
            "relationship_id": row["relationship_id"],
            "verified": row["verified_at"] is not None,
            "observable_key": None,
        }
        a, b = row["from_market"], row["to_market"]
        edges.setdefault(a, []).append({**step, "from": a, "to": b, "direction": "forward"})
        edges.setdefault(b, []).append({**step, "from": b, "to": a, "direction": "reverse"})
    by_key: dict[str, list[str]] = {}
    for market_id, key in sorted(_observables(workspace).items()):
        by_key.setdefault(key, []).append(market_id)
    for key, members in by_key.items():
        for a in members:
            for b in members:
                if a != b:
                    edges.setdefault(a, []).append(
                        {"from": a, "to": b, "direction": "shared", "kind": "shared_observable",
                         "relationship_class": "observable", "relationship_id": None,
                         "verified": False, "observable_key": key}
                    )  # fmt: skip
    for steps in edges.values():
        steps.sort(key=lambda s: (s["to"], s["kind"], s["relationship_id"] or 0))
    return edges


def affected(workspace: Workspace, market_id: str, depth: int | None = None) -> dict:
    depth = DEFAULT_DEPTH if depth is None else depth
    if not 1 <= depth <= MAX_DEPTH:
        raise ValueError(f"depth must be between 1 and {MAX_DEPTH}")
    workspace.require(market_id)
    now = datetime.now(UTC)
    edges = _edges(workspace)
    paths: dict[str, list[dict]] = {market_id: []}
    reached: list[str] = []
    frontier = [market_id]
    for _ in range(depth):
        following: list[str] = []
        for current in frontier:
            for step in edges.get(current, []):
                other = step["to"]
                if other in paths:
                    continue
                paths[other] = [*paths[current], step]
                reached.append(other)
                following.append(other)
        frontier = following
    return {
        "market_id": market_id,
        "depth": depth,
        "affected": [
            {
                "market_id": other,
                **_identity(workspace, other, now),
                "distance": len(paths[other]),
                "path": paths[other],
            }
            for other in reached
        ],
    }


def _identity(workspace: Workspace, market_id: str, now: datetime) -> dict:
    """Question and lifecycle of a reached market. An ended market stays in the result, flagged:
    a resolved market is still evidence on a path."""
    row = workspace.store.one("SELECT identification FROM markets WHERE market_id=?", (market_id,))
    if row is None:
        return {"question": "", "lifecycle": "unknown", "ended": False}
    ident = Identification.model_validate_json(row["identification"])
    return {"question": ident.question, "lifecycle": ident.lifecycle, "ended": is_ended(ident, now)}
