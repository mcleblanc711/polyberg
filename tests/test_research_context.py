"""M05: research packet v2 (context), saved hedge studies and affected contracts.

The scene combines the M03 election pair, the M04 weekly specs, correlated shipping routes, a
causal agreement → normalization hypothesis, a catalyst, and central-bank markets that share a
manual observable.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from test_research_hedging import (
    AT,
    SECOND,
    THIRD,
    FakePublic,
    add_market,
    book,
    election,
    yes_no_market,
)
from test_research_specs import weekly_pair

from polyberg.research.models import Source
from polyberg.research.packets import freeze, render
from polyberg.research.public import PublicClient
from polyberg.research.service import Request, dispatch
from polyberg.research.storage import Store
from polyberg.research.workspace import Workspace

GOLDEN = Path(__file__).parent / "fixtures/research_packets/v1_scene.json"
SUEZ, BAB, AGREEMENT = "970001", "970002", "970003"
MARCH, JUNE, BEHAVIOUR = "980001", "980002", "980003"
SOURCE = "https://example.invalid/analysis"


@pytest.fixture
def fake():
    return FakePublic()


CLOCK_MODULES = ("workspace", "storage", "measurement", "derive", "models")


def pin_clock(monkeypatch) -> None:
    """Records carry creation times; a golden needs them fixed."""
    import importlib

    for name in CLOCK_MODULES:
        module = importlib.import_module(f"polyberg.research.{name}")
        monkeypatch.setattr(module, "utcnow", lambda: AT)


@pytest.fixture
def workspace(tmp_path, fake, monkeypatch):
    pin_clock(monkeypatch)
    with Store(tmp_path / "research.sqlite3") as store:
        fake.store = store
        yield Workspace(store, PublicClient(fake, fake, fake))


def op(w: Workspace, **request) -> dict:
    return dispatch(w, Request(**request))


def central_bank_spec(window_end: str) -> dict:
    return {
        "observable_key": "fed:target_range:upper_bound",
        "aggregation": "MIN",
        "window_end": window_end,
        "operator": "<",
        "threshold": 4.5,
        "revision_policy": "final_published",
        "vessel_scope": "not applicable",
        "rule_quote": "Synthetic rules.",
        "note": "manual observable shared by policy-rate markets",
    }


def scene(w: Workspace, fake: FakePublic) -> list[str]:
    """Every M05 fixture in one workspace; returns the market IDs in it."""
    election(w, fake)
    total, peak = weekly_pair(w, fake)
    add_market(w, fake, yes_no_market(SUEZ, "Suez Canal transits normal by March?"))
    add_market(w, fake, yes_no_market(BAB, "Bab el-Mandeb transits normal by March?"))
    add_market(w, fake, yes_no_market(AGREEMENT, "Red Sea diplomatic agreement by February?"))
    w.relate(SUEZ, BAB, "correlated", "Both routes respond to the same security risk", SOURCE)
    w.relate(AGREEMENT, BAB, "causal", "An agreement may restore traffic", SOURCE)
    w.add_entry(
        SUEZ,
        "catalyst",
        "Naval escort review due 2027-01-15",
        [Source(url="https://example.invalid/escort", published_at="2026-12-01T00:00:00Z")],
    )
    add_market(w, fake, yes_no_market(MARCH, "Fed upper bound below 4.5% after March?"))
    add_market(w, fake, yes_no_market(JUNE, "Fed upper bound below 4.5% after June?"))
    add_market(w, fake, yes_no_market(BEHAVIOUR, "Fed signals cuts at December meeting?"))
    op(w, operation="spec_set", market=MARCH, spec=central_bank_spec("2027-03-31"))
    op(w, operation="spec_set", market=JUNE, spec=central_bank_spec("2027-06-30"))
    w.relate(MARCH, JUNE, "implication", "Rates below 4.5% after March stay so by June", SOURCE)
    rid = next(d.relationship_id for d in w.relationship_details(MARCH) if d.to_market == JUNE)
    w.set_relationship_verified(rid, True)
    w.relate(BEHAVIOUR, MARCH, "implication", "Behavioural: signals usually precede cuts")
    for mid in (SUEZ, BAB, MARCH):
        book(fake, mid, "YES", asks=[(0.4, 500)], bids=[(0.38, 500)])
    return [THIRD, SECOND, total, peak, SUEZ, BAB, AGREEMENT, MARCH, JUNE, BEHAVIOUR]


def digests(files: dict[str, str]) -> dict[str, str]:
    return {name: hashlib.sha256(text.encode()).hexdigest() for name, text in sorted(files.items())}


def test_v1_packet_is_byte_identical_to_before_m05(workspace, fake):
    """The golden was written by the code before M05 (feat/m04-measurement-specs, 3b2e92e)."""
    ids = scene(workspace, fake)
    frozen = freeze(workspace, market_ids=ids, generated_at=AT)
    assert frozen.packet.schema_version == "polyberg_research_packet_v1"
    assert {"packet_id": frozen.packet_id, "files": digests(render(frozen))} == json.loads(
        GOLDEN.read_text()
    )
