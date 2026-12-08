"""Structural checks on the committed BoC evidence capture (data/evidence/rates/2026-12-08).

The folder holds real data on purpose (see its README). These tests keep it internally
consistent: hashes match, every forecast row cites its source, rates are whole basis points,
probabilities are probabilities, and no wallet address slipped in.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "data/evidence/rates/2026-12-08"

COLUMNS = [
    "source_key",
    "source_kind",
    "doc_title",
    "url",
    "published_at",
    "published_precision",
    "captured_at",
    "content_sha256",
    "capture_mode",
    "target_kind",
    "target",
    "quantity",
    "value_bps",
    "statistic",
    "probability",
    "bucket_low_bps",
    "bucket_high_bps",
    "n_respondents",
    "quote",
    "note",
]


def _rows(name: str) -> list[dict[str, str]]:
    with (ROOT / name).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_sha256sums_cover_every_file() -> None:
    listed = {}
    for line in (ROOT / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        listed[name] = digest
    on_disk = {
        p.relative_to(ROOT).as_posix()
        for p in ROOT.rglob("*")
        if p.is_file() and p.name != "SHA256SUMS"
    }
    assert set(listed) == on_disk
    for name, digest in listed.items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest, name


def test_forecast_rows_cite_their_source() -> None:
    with (ROOT / "forecast_vintages.csv").open(encoding="utf-8", newline="") as f:
        assert next(csv.reader(f)) == COLUMNS
    rows = _rows("forecast_vintages.csv")
    assert len(rows) == 30
    for row in rows:
        mode = row["capture_mode"]
        assert mode in {"live", "secondary", "missing"}
        if mode == "missing":
            assert not row["value_bps"] and not row["probability"], row["source_key"]
            assert row["note"], "a missing row keeps its reason"
            continue
        assert row["url"].startswith("https://"), row["source_key"]
        shape = {"day": r"\d{4}-\d{2}-\d{2}", "minute": r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}"}
        published = shape[row["published_precision"]]
        assert re.fullmatch(published, row["published_at"]), row["source_key"]
        assert re.fullmatch(r"[0-9a-f]{64}", row["content_sha256"]), row["source_key"]
        assert row["quote"].strip(), row["source_key"]
        assert row["quantity"] in {"level_bps", "change_bps"}
        assert row["target_kind"] in {"meeting", "quarter_end", "year_end", "cycle_peak"}
        if row["value_bps"]:
            assert int(row["value_bps"]) % 25 == 0, "rates are whole 25 bp steps"
        if row["probability"]:
            assert 0.0 <= float(row["probability"]) <= 1.0
        else:
            assert row["value_bps"], "every number row has a value or a probability"


def test_survey_tables_are_well_formed() -> None:
    path = _rows("mps_2026q3_table_2_1.csv")
    for row in path:
        assert float(row["p25_pct"]) <= float(row["median_pct"]) <= float(row["p75_pct"])
        assert int(row["n"]) > 0
    deviation = _rows("mps_2026q3_table_2_2.csv")
    for column in [c for c in deviation[0] if c != "difference_from_forecast"]:
        total = sum(float(r[column]) for r in deviation)
        assert total == pytest.approx(100.0, abs=0.5), column


def test_official_rate_changes_are_quarter_points() -> None:
    data = json.loads((ROOT / "valet_B114039.json").read_text(encoding="utf-8"))
    values = [float(o["B114039"]["v"]) for o in data["observations"]]
    assert values and all(round(v * 4) == v * 4 for v in values)
    assert data["observations"][-1]["d"] == "2026-10-29"


def test_polymarket_prices_are_probabilities() -> None:
    for name, fields in [
        (
            "polymarket_quotes.csv",
            ["displayed_price", "best_bid", "best_ask", "midpoint", "last_trade"],
        ),
        ("polymarket_price_history.csv", ["price"]),
    ]:
        rows = _rows(name)
        assert rows, name
        for row in rows:
            for field in fields:
                if row[field]:
                    assert 0.0 <= float(row[field]) <= 1.0, (name, field)


def test_no_wallet_addresses() -> None:
    # Condition ids are 0x + 64 hex; a 40-hex 0x value would be a wallet address.
    wallet = re.compile(r"0x[0-9a-fA-F]{40}(?![0-9a-fA-F])")
    for p in ROOT.rglob("*"):
        if p.is_file():
            assert not wallet.search(p.read_text(encoding="utf-8")), p.name
