"""Saved hedge studies (M05): a hedge request re-run and stored exactly as computed.

A study is append-only. Its inputs are the hedge explorer's hypothetical legs under their neutral
names (``primary``, ``candidates``, ``sizing``); nothing here is an account position.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from polyberg.research.hedging import PrimaryInput, SizingInput, analyze_hedge
from polyberg.research.models import StudyCandidate, StudySummary, canonical, digest, utcnow
from polyberg.research.workspace import Workspace

MAX_NOTE = 2000


def save(
    workspace: Workspace,
    primary: PrimaryInput,
    *,
    candidates: Sequence[str] | None,
    sizing: SizingInput,
    fee_rate: float | None,
    scenario_probabilities: dict[str, float] | None,
    reduce_fraction: float,
    note: str | None = None,
) -> dict:
    """Run ``hedge`` now (it reads public books) and store the request with its result."""
    if note is not None and len(note) > MAX_NOTE:
        raise ValueError(f"A study note is at most {MAX_NOTE} characters")
    analysis = analyze_hedge(
        workspace,
        primary,
        candidates=candidates,
        sizing=sizing,
        fee_rate=fee_rate,
        scenario_probabilities=scenario_probabilities,
        reduce_fraction=reduce_fraction,
    )
    # Store only what the analysis used. A probability key that names none of its scenarios
    # (a typo, or an account-shaped name) is refused before anything is written.
    known = {row.key for c in analysis.candidates for row in c.scenarios}
    known |= {key for b in analysis.baselines for key in b.pnl_by_scenario}
    unknown = sorted(set(scenario_probabilities or {}) - known)
    if unknown:
        raise ValueError(
            "Scenario probability keys name no scenario of this analysis: "
            + ", ".join(unknown)
            + "; nothing was saved"
        )
    inputs = canonical(
        {
            "primary": primary.model_dump(),
            "candidates": None if candidates is None else list(candidates),
            "sizing": sizing.model_dump(),
            "fee_rate": fee_rate,
            "scenario_probabilities": scenario_probabilities,
            "reduce_fraction": reduce_fraction,
        }
    )
    result = canonical(analysis)
    computed_at = utcnow()
    with workspace.store.transaction():
        cursor = workspace.db.execute(
            "INSERT INTO hedge_studies(market_id,inputs,result,result_sha256,computed_at,note) "
            "VALUES (?,?,?,?,?,?)",
            (primary.market, inputs, result, digest(result), computed_at, note),
        )
        study_id = cursor.lastrowid
        workspace.store.history(primary.market, "hedge_study_saved", f"study {study_id}")
    return {"study_id": study_id, "result_sha256": digest(result), "result": analysis.model_dump()}


def _label(candidate: dict, key: str) -> str:
    return next((s["label"] for s in candidate["scenarios"] if s["key"] == key), key)


def uncovered_text(candidate: StudyCandidate) -> str:
    """Uncovered losing scenarios, each as "label [key]", or "none"."""
    pairs = zip(candidate.uncovered_labels, candidate.uncovered, strict=True)
    return "; ".join(f"{label} [{key}]" for label, key in pairs) or "none"


def _checked(row: dict) -> dict:
    if digest(row["result"]) != row["result_sha256"]:
        raise ValueError(f"Hedge study {row['study_id']} does not match its hash")
    return row


def _summary(row: dict) -> StudySummary:
    _checked(row)
    inputs = json.loads(row["inputs"])
    result = json.loads(row["result"])
    return StudySummary(
        study_id=row["study_id"],
        market_id=row["market_id"],
        computed_at=row["computed_at"],
        note=row["note"],
        result_sha256=row["result_sha256"],
        primary_side=inputs["primary"]["side"],
        primary_shares=float(inputs["primary"]["shares"]),
        primary_entry_price=float(inputs["primary"]["entry_price"]),
        sizing_mode=inputs["sizing"]["mode"],
        sizing_value=float(inputs["sizing"]["value"]),
        candidates=[
            StudyCandidate(
                market=c["market"],
                side=c["side"],
                kind=c["kind"],
                min_pnl=float(c["min_pnl"]),
                max_pnl=float(c["max_pnl"]),
                uncovered=list(c["uncovered"]),
                uncovered_labels=[_label(c, key) for key in c["uncovered"]],
            )
            for c in result["candidates"]
        ],
    )


def summaries(workspace: Workspace, market_ids: Sequence[str]) -> list[StudySummary]:
    """Saved studies whose primary market is one of ``market_ids``, oldest first."""
    ids = list(dict.fromkeys(market_ids))
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    rows = workspace.store.all(
        f"SELECT * FROM hedge_studies WHERE market_id IN ({marks}) ORDER BY study_id", tuple(ids)
    )
    return [_summary(row) for row in rows]


def studies(workspace: Workspace, market_id: str) -> list[dict]:
    """A market's saved studies with their full stored inputs and results."""
    workspace.require(market_id)
    out = []
    for row in workspace.store.all(
        "SELECT * FROM hedge_studies WHERE market_id=? ORDER BY study_id", (market_id,)
    ):
        _checked(row)
        out.append(
            {
                "summary": _summary(row).model_dump(),
                "inputs": json.loads(row["inputs"]),
                "result": json.loads(row["result"]),
            }
        )
    return out
