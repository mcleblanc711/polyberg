"""Offline checks for committed BoC research. Synthetic cases never supply real evidence."""

from __future__ import annotations

import csv
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

import pytest

from polyberg.research.models import FrozenPacket, Quote, ResearchPacket, parse_packet
from polyberg.research.packets import render, verify_export

ROOT = Path(__file__).resolve().parents[1] / "data/evidence/rates/2026-12-08"

CASE = ROOT.parent / "2026-12-18"
requires_archive = pytest.mark.skipif(not ROOT.exists(), reason="Optional local archived evidence")
CUTOFF = datetime.fromisoformat("2026-12-18T04:38:14.087503+00:00")
CPI = datetime.fromisoformat("2026-12-14T13:30:00Z")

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


@pytest.mark.parametrize("root", [ROOT, CASE])
@requires_archive
def test_sha256sums_cover_every_file(root) -> None:
    listed = {}
    for line in (root / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        listed[name] = digest
    on_disk = {
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file() and p.name != "SHA256SUMS"
    }
    assert set(listed) == on_disk
    for name, digest in listed.items():
        assert hashlib.sha256((root / name).read_bytes()).hexdigest() == digest, name


@requires_archive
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


@requires_archive
def test_survey_tables_are_well_formed() -> None:
    path = _rows("mps_2026q3_table_2_1.csv")
    for row in path:
        assert float(row["p25_pct"]) <= float(row["median_pct"]) <= float(row["p75_pct"])
        assert int(row["n"]) > 0
    deviation = _rows("mps_2026q3_table_2_2.csv")
    for column in [c for c in deviation[0] if c != "difference_from_forecast"]:
        total = sum(float(r[column]) for r in deviation)
        assert total == pytest.approx(100.0, abs=0.5), column


@requires_archive
def test_official_rate_changes_are_quarter_points() -> None:
    data = json.loads((ROOT / "valet_B114039.json").read_text(encoding="utf-8"))
    values = [float(o["B114039"]["v"]) for o in data["observations"]]
    assert values and all(round(v * 4) == v * 4 for v in values)
    assert data["observations"][-1]["d"] == "2026-10-29"


@requires_archive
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


@pytest.mark.parametrize("root", [ROOT, CASE])
@requires_archive
def test_no_wallet_addresses(root) -> None:
    # Condition ids are 0x + 64 hex; a 40-hex 0x value would be a wallet address.
    wallet = re.compile(r"0x[0-9a-fA-F]{40}(?![0-9a-fA-F])")
    for p in root.rglob("*"):
        if p.is_file():
            assert not wallet.search(p.read_text(encoding="utf-8")), p.name


@pytest.mark.parametrize("root", [ROOT, CASE])
@requires_archive
def test_archived_packet_reproduces_export(root, tmp_path):
    # Only canonical.json and the original manifest are committed. Never regenerate
    # the expected hashes, or use the local research database to fill in a file.
    archive = root / "packet"
    raw = (archive / "canonical.json").read_bytes()
    manifest = (archive / "manifest.json").read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if root == CASE:
        assert sha in (root / "README.md").read_text(encoding="utf-8")
    frozen = FrozenPacket(packet_id=sha, snapshot_sha256=sha, packet=parse_packet(raw))
    for name, content in render(frozen).items():
        (tmp_path / name).write_bytes(content.encode("utf-8"))
    assert (tmp_path / "canonical.json").read_bytes() == raw
    (tmp_path / "manifest.json").write_bytes(manifest)
    assert verify_export(tmp_path)["packet_id"] == sha


@pytest.fixture
def case():
    return ResearchPacket.model_validate_json((CASE / "packet/canonical.json").read_bytes())


def _check_cutoff(packet: ResearchPacket) -> None:
    # This publication has a fixed knowledge boundary. Future trading_end values
    # and scheduled dates in catalyst text are not acquisition timestamps.
    assert datetime.fromisoformat(packet.generated_at) == CUTOFF

    def check(value):
        if isinstance(value, list):
            for item in value:
                check(item)
        elif isinstance(value, dict):
            for key, item in value.items():
                if key.endswith("_at") and item is not None:
                    assert datetime.fromisoformat(item) <= CUTOFF, key
                elif key == "observations":  # RulesVersion observation instants
                    for instant in item:
                        assert datetime.fromisoformat(instant) <= CUTOFF, key
                else:
                    check(item)

    check(packet.model_dump())


@requires_archive
def test_case_sources_and_meeting_scope(case):
    _check_cutoff(case)
    brief = (CASE / "README.md").read_text(encoding="utf-8")
    log = (CASE / "RETRIEVAL.txt").read_text(encoding="utf-8")
    assert f"{CUTOFF:%Y-%m-%d %H:%M:%S.%f} UTC" in brief
    assert case.generated_at in log
    for link in re.findall(r"\]\(([^)]+)\)", brief):
        if not link.startswith("https://"):
            assert (CASE / link).is_file(), link
    entries = [e for m in case.markets for e in m.entries]
    facts = [e for e in entries if e.category == "observation"]
    assert len(facts) == 2
    assert facts[0].sources[0].published_at is None  # Dec 9 statement is day precision
    assert datetime.fromisoformat(facts[1].sources[0].published_at) == CPI
    for entry in entries:
        if entry.category in {"observation", "catalyst"}:
            assert entry.sources
        for source in entry.sources:
            assert source.url in brief
            assert f"{source.url}\nobserved_at={source.observed_at}\n" in log
            assert datetime.fromisoformat(source.observed_at) <= datetime.fromisoformat(
                entry.created_at
            )
    scheduled = [e for e in entries if e.category == "catalyst"]
    assert len(scheduled) == 6
    for entry in scheduled:
        assert all(s.published_at is None for s in entry.sources)
        assert entry.text[:16] + " |" in brief
    for when, period, scope in [
        ("01-18 13:30", "December 2026", "January and March"),
        ("02-16 13:30", "January 2027", "March only"),
        ("03-15 12:30", "February 2027", "Neither"),
    ]:
        assert f"2027-{when} | {period} CPI | Scheduled only | {scope}" in brief


@pytest.mark.parametrize(
    "field", ["observed_at", "published_at", "created_at", "book_retrieved_at"]
)
@requires_archive
def test_synthetic_future_evidence_is_rejected(case, field):
    # Mutate a parsed copy, bypassing the byte checks so this tests the cutoff itself.
    market = case.markets[0]
    entry = market.entries[1]  # actual November CPI, already published
    target = {"created_at": entry, "book_retrieved_at": market.snapshot.quotes[0]}
    setattr(target.get(field, entry.sources[0]), field, "2026-12-18T04:38:14.087504Z")
    with pytest.raises(AssertionError, match=field):
        _check_cutoff(case)


def _book_change(before: Quote | None, after: Quote | None, book_url: str):
    """December CPI, one Yes token at a time. None means reaction unmeasured."""
    if before is None or after is None or before.outcome_id != after.outcome_id:
        return None
    for quote in (before, after):
        if book_url not in quote.source_urls or not quote.book_retrieved_at:
            return None
        if quote.best_bid is None or quote.best_ask is None:
            return None
    start = datetime.fromisoformat(before.book_retrieved_at)
    end = datetime.fromisoformat(after.book_retrieved_at)
    if not start < CPI < end <= CUTOFF:
        return None
    return (after.best_bid - before.best_bid) * 100, (after.best_ask - before.best_ask) * 100


@requires_archive
def test_case_contracts_and_unmeasured_reaction(case):
    brief = (CASE / "README.md").read_text(encoding="utf-8")
    events = {e.event_id: e for e in case.events}
    assert set(events) == {"1280517", "1280528"}
    assert [m.identification.market_id for m in case.markets] == ["6404208", "6404259", "6404260"]
    for market, label in zip(
        case.markets, ["January hold", "March hold", "March +25"], strict=True
    ):
        ident, snap, rules = market.identification, market.snapshot, market.rules
        assert not market.relationships
        assert snap.rules_version_id == rules.rules_version_id
        assert rules.text_sha256 in brief and rules.observations
        event = events[ident.event_id]
        assert f"[{label}]({event.page_url}/{ident.slug})" in brief
        yes = next(o for o in ident.outcomes if o.label == "Yes")
        assert yes.token_id and yes.token_id in brief
        url = f"https://clob.polymarket.com/book?token_id={yes.token_id}"
        books = [q for q in snap.quotes if q.outcome_id == yes.outcome_id]
        before = [q for q in books if datetime.fromisoformat(q.book_retrieved_at) < CPI]
        after = [q for q in books if datetime.fromisoformat(q.book_retrieved_at) > CPI]
        assert len(before) == 1 and not after
        quote = before[0]
        assert _book_change(quote, next(iter(after), None), url) is None
        assert url in quote.source_urls
        at = datetime.fromisoformat(quote.book_retrieved_at)
        assert at < CPI and (CUTOFF - at).total_seconds() > case.max_age_hours * 3600
        end = datetime.fromisoformat(ident.trading_end)
        bid, ask = quote.best_bid * 100, quote.best_ask * 100
        assert (
            f"| `{yes.outcome_id}` | {rules.rules_version_id} | {end:%Y-%m-%d %H:%M} | "
            f"{at:%H:%M:%S.%f} | {bid:g} | {ask:g} |"
        ) in brief
        assert f"| {label} | {bid:g} / {ask:g} (prior day) | | reaction unmeasured |" in brief


def test_synthetic_cpi_pair_requires_both_books_for_the_same_outcome():
    url = "https://clob.polymarket.com/book?token_id=synthetic"
    pre = Quote(
        outcome_id="synthetic:0",
        book_retrieved_at="2026-12-14T13:29:59Z",
        best_bid=0.4,
        best_ask=0.45,
        source_urls=[url],
    )
    post = pre.model_copy(
        update={
            "book_retrieved_at": "2026-12-14T08:30:01-05:00",
            "best_bid": 0.42,
            "best_ask": 0.46,
        }
    )
    assert _book_change(pre, post, url) == pytest.approx((2, 1))
    assert _book_change(pre, None, url) is None
    assert _book_change(None, post, url) is None
    assert _book_change(post, pre, url) is None
    for change in [
        {"best_bid": None, "last_trade": 0.42},
        {"best_ask": None, "midpoint": 0.46},
        {"book_retrieved_at": None},
        {"book_retrieved_at": CPI.isoformat()},
        {"book_retrieved_at": "2027-01-18T13:31:00Z"},
        {"outcome_id": "synthetic:1"},
        {"source_urls": [url + "-other"]},
    ]:
        assert _book_change(pre, post.model_copy(update=change), url) is None
