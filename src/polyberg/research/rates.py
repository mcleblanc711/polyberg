"""Rate-meetings board (RATES-01): central-bank decision markets grouped by bank and meeting.

A read-only view over stored data. Nothing here is written, related or constrained.

- **Parsing.** A contract's question is read by fixed patterns: which bank, which direction,
  how many basis points. It is never read by a model. A question the patterns do not fully
  account for is left unparsed, not guessed. Decision specs (RATES-00 M10) and event families
  (M09) replace this parsing later.
- **Meetings.** A meeting is a stored event whose contracts all parse to one bank, with at most
  one contract per bucket. An event that is rate-related but not shaped like a meeting is
  listed as another market of its bank, with raw prices only. Examples are a path market
  ("hike-pause-cut") or a count of cuts.
- **Prices.** A bucket's price is the Yes midpoint of its latest snapshot, or the displayed
  price when no midpoint was read. The raw sum is shown as is, never rescaled.
  - The expected change is computed on the normalised buckets, with an open-ended 50+ bucket
    valued at ±50 bp. That is an assumption, and it is labelled as one.
  - The cumulative expected change is the sum of the per-meeting expectations. Linearity of
    expectation holds whatever the dependence between meetings, so this needs no independence
    assumption. A joint distribution would need one; this view shows none.
- **Since.** Every price is compared with the latest snapshot taken at or before a chosen
  instant, so repricing after an announcement can be read directly.
- **Ended meetings.** A meeting whose contracts have all ended is collapsed into the bank's
  last decision. Its winner is a bucket whose Yes price settled at 0.99 or more. The view
  reads that from prices and does not claim it as the official decision.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime

from polyberg.research.models import Identification, Quote, is_ended
from polyberg.research.workspace import Workspace

BANKS: dict[str, str] = {
    "boc": "Bank of Canada",
    "fed": "Federal Reserve",
    "ecb": "European Central Bank",
    "boe": "Bank of England",
    "boj": "Bank of Japan",
}
_BANK_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("boc", re.compile(r"\bBank of Canada\b|\bBoC\b")),
    ("boe", re.compile(r"\bBank of England\b|\bBoE\b")),
    ("boj", re.compile(r"\bBank of Japan\b|\bBoJ\b")),
    ("ecb", re.compile(r"\bECB\b|\bEuropean Central Bank\b")),
    ("fed", re.compile(r"\bFed\b|\bFederal Reserve\b|\bFOMC\b")),
]
_UP = re.compile(r"\b(?:increase|increases|raise|raises|hike|hikes)\b", re.IGNORECASE)
_DOWN = re.compile(r"\b(?:decrease|decreases|lower|lowers|cut|cuts)\b", re.IGNORECASE)
_HOLD = re.compile(r"\bno change\b", re.IGNORECASE)
_BPS = re.compile(r"\b(\d{1,3})(\+?)\s*bps?\b", re.IGNORECASE)

# Columns of a meeting row, in order: (key, change_low_bps, change_high_bps, label).
# None is open-ended.
BUCKETS: list[tuple[str, int | None, int | None, str]] = [
    ("down50", None, -50, "−50+"),
    ("down25", -25, -25, "−25"),
    ("hold", 0, 0, "Hold"),
    ("up25", 25, 25, "+25"),
    ("up50", 50, None, "+50+"),
]
# Representative values for the expectation; the open-ended buckets are an assumption.
REPRESENTATIVE_BPS = {"down50": -50, "down25": -25, "hold": 0, "up25": 25, "up50": 50}
ASSUMPTION = (
    "Expected change uses the normalised buckets, with 50+ valued at ±50 bp "
    "(an assumption: a 50+ move can be larger)."
)
CUMULATIVE_NOTE = (
    "Cumulative expected change adds the per-meeting expectations. That holds whatever the "
    "dependence between meetings; it is not a joint distribution."
)
SETTLED = 0.99


@dataclass(frozen=True)
class RateBucket:
    bank: str
    key: str
    change_low_bps: int | None
    change_high_bps: int | None
    label: str


def bank_of(text: str) -> str | None:
    """The one bank a text names, or None when it names none or several."""
    found = {bank for bank, pattern in _BANK_PATTERNS if pattern.search(text)}
    return found.pop() if len(found) == 1 else None


def parse_rate_bucket(question: str) -> RateBucket | None:
    """Bank and change bucket of a rate-decision contract, or None when not exactly one bank,
    one direction (or "no change") and one amount are found."""
    bank = bank_of(question)
    if bank is None:
        return None
    up, down, hold = (
        bool(_UP.search(question)),
        bool(_DOWN.search(question)),
        bool(_HOLD.search(question)),
    )
    amounts = _BPS.findall(question)
    if hold:
        if up or down or amounts:
            return None
        return RateBucket(bank, "hold", 0, 0, "Hold")
    if up == down or len(amounts) != 1:
        return None
    size, open_ended = int(amounts[0][0]), amounts[0][1] == "+"
    if (size, open_ended) == (25, False):
        key = "up25" if up else "down25"
    elif (size, open_ended) == (50, True):
        key = "up50" if up else "down50"
    else:
        return None
    _, low, high, label = next(b for b in BUCKETS if b[0] == key)
    return RateBucket(bank, key, low, high, label)


def _instant(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def parse_since(value: str | None) -> datetime | None:
    if value is None:
        return None
    try:
        return _instant(value)
    except ValueError as exc:
        raise ValueError("since must be an ISO 8601 time") from exc


def _yes_price(workspace: Workspace, ident: Identification, snapshot_id: int) -> dict:
    """Price of the Yes outcome (the first outcome when none is labelled Yes) in one snapshot."""
    if not ident.outcomes:
        return {"price": None, "price_source": None}
    outcome = next((o for o in ident.outcomes if o.label.lower() == "yes"), ident.outcomes[0])
    row = workspace.store.one(
        "SELECT data FROM outcome_quotes WHERE snapshot_id=? AND outcome_id=?",
        (snapshot_id, outcome.outcome_id),
    )
    if row is None:
        return {"price": None, "price_source": None}
    quote = Quote.model_validate_json(row["data"])
    if quote.midpoint is not None:
        return {"price": quote.midpoint, "price_source": "midpoint"}
    if quote.displayed_price is not None:
        return {"price": quote.displayed_price, "price_source": "displayed"}
    return {"price": None, "price_source": None}


def _prices(workspace: Workspace, ident: Identification, since: datetime | None) -> dict:
    snapshots = workspace.store.all(
        "SELECT snapshot_id, retrieved_at FROM market_snapshots WHERE market_id=? "
        "ORDER BY snapshot_id",
        (ident.market_id,),
    )
    out: dict = {"price": None, "price_source": None, "retrieved_at": None,
                 "baseline": None, "baseline_retrieved_at": None, "delta": None}  # fmt: skip
    if snapshots:
        latest = snapshots[-1]
        out.update(_yes_price(workspace, ident, latest["snapshot_id"]))
        out["retrieved_at"] = latest["retrieved_at"]
    if since is not None:
        before = [s for s in snapshots if _instant(s["retrieved_at"]) <= since]
        if before:
            base = _yes_price(workspace, ident, before[-1]["snapshot_id"])["price"]
            out["baseline"], out["baseline_retrieved_at"] = base, before[-1]["retrieved_at"]
            if base is not None and out["price"] is not None:
                out["delta"] = round(out["price"] - base, 6)
    return out


def _expected(buckets: dict[str, dict], field: str) -> float | None:
    prices = {key: buckets[key][field] for key in REPRESENTATIVE_BPS if key in buckets}
    if len(prices) != len(REPRESENTATIVE_BPS) or any(p is None for p in prices.values()):
        return None
    total = sum(prices.values())
    if total <= 0:
        return None
    return round(sum(REPRESENTATIVE_BPS[k] * p for k, p in prices.items()) / total, 2)


def _end(markets: list[Identification]) -> str | None:
    ends = [m.trading_end for m in markets if m.trading_end]
    return max(ends) if ends else None


def _selected(workspace: Workspace, project: str | None) -> list[Identification]:
    ids = workspace.select(project=project) if project else workspace.select()
    out = []
    for market_id in ids:
        row = workspace.require(market_id)
        ident = Identification.model_validate_json(row["identification"])
        ident.event_id = row["event_id"]
        out.append(ident)
    return out


def rate_board(
    workspace: Workspace,
    project: str | None = None,
    since: str | None = None,
    now: datetime | None = None,
) -> dict:
    now = now or datetime.now(UTC)
    at = parse_since(since)
    titles = {e["event_id"]: json.loads(e["data"]).get("title", "")
              for e in workspace.store.all("SELECT event_id, data FROM events")}  # fmt: skip
    by_event: dict[str, list[Identification]] = {}
    for ident in _selected(workspace, project):
        by_event.setdefault(ident.event_id or f"market:{ident.market_id}", []).append(ident)
    banks: dict[str, dict] = {}

    def bank_entry(bank: str) -> dict:
        return banks.setdefault(bank, {"bank": bank, "name": BANKS.get(bank, bank), "meetings": [],
                                       "last_decision": None, "earlier_decisions": 0,
                                       "other_markets": []})  # fmt: skip

    for event_id, markets in by_event.items():
        title = titles.get(event_id, "")
        parsed = [(m, parse_rate_bucket(m.question)) for m in markets]
        parsed_banks = {b.bank for _, b in parsed if b}
        keys = [b.key for _, b in parsed if b]
        meeting_shaped = (
            all(b for _, b in parsed) and len(parsed_banks) == 1 and len(keys) == len(set(keys))
        )
        if not meeting_shaped:
            bank = (parsed_banks.pop() if len(parsed_banks) == 1 else None) or bank_of(title)
            if bank is None:
                continue
            warnings = []
            if any(b for _, b in parsed) and not all(b for _, b in parsed):
                warnings.append("Some contracts in this event could not be read as rate buckets")
            if len(keys) != len(set(keys)):
                warnings.append("Two contracts read as the same bucket")
            bank_entry(bank)["other_markets"].append({
                "event_id": event_id, "title": title, "trading_end": _end(markets),
                "ended": all(is_ended(m, now) for m in markets), "warnings": warnings,
                "markets": sorted(({"market_id": m.market_id, "question": m.question,
                                    "ended": is_ended(m, now), **_prices(workspace, m, at)}
                                   for m in markets), key=lambda x: x["market_id"]),
            })  # fmt: skip
            continue
        bank = parsed_banks.pop()
        buckets = {
            b.key: {"key": b.key, "label": b.label, "market_id": m.market_id,
                    "question": m.question, "ended": is_ended(m, now), **_prices(workspace, m, at)}
            for m, b in parsed if b
        }  # fmt: skip
        missing = [label for key, _, _, label in BUCKETS if key not in buckets]
        meeting = {
            "event_id": event_id,
            "title": title,
            "trading_end": _end(markets),
            "ended": all(is_ended(m, now) for m in markets),
            "buckets": [buckets.get(key) for key, _, _, _ in BUCKETS],
            "sum": round(sum(b["price"] for b in buckets.values() if b["price"] is not None), 6),
            "expected_change_bps": _expected(buckets, "price"),
            "baseline_expected_change_bps": _expected(buckets, "baseline") if at else None,
            "warnings": [f"Missing buckets: {', '.join(missing)}"] if missing else [],
        }
        bank_entry(bank)["meetings"].append(meeting)

    order = {bank: i for i, bank in enumerate(BANKS)}
    result = []
    for bank in sorted(banks, key=lambda b: (order.get(b, len(order)), b)):
        entry = banks[bank]
        meetings = sorted(entry["meetings"], key=lambda m: (m["trading_end"] or "", m["event_id"]))
        ended = [m for m in meetings if m["ended"]]
        upcoming = [m for m in meetings if not m["ended"]]
        if ended:
            last = ended[-1]
            winners = [b for b in last["buckets"] if b and b["price"] is not None
                       and b["price"] >= SETTLED]  # fmt: skip
            entry["last_decision"] = {
                "event_id": last["event_id"], "title": last["title"],
                "trading_end": last["trading_end"],
                "settled_bucket": winners[0]["label"] if len(winners) == 1 else None,
                "settled_market_id": winners[0]["market_id"] if len(winners) == 1 else None,
            }  # fmt: skip
            entry["earlier_decisions"] = len(ended) - 1
        running: float | None = 0.0
        base_running: float | None = 0.0 if at else None
        for meeting in upcoming:
            e, b = meeting["expected_change_bps"], meeting["baseline_expected_change_bps"]
            running = None if running is None or e is None else round(running + e, 2)
            base_running = None if base_running is None or b is None else round(base_running + b, 2)
            meeting["cumulative_expected_bps"] = running
            meeting["baseline_cumulative_expected_bps"] = base_running
        entry["meetings"] = upcoming
        entry["other_markets"] = sorted(
            (o for o in entry["other_markets"] if not o["ended"]),
            key=lambda o: (o["trading_end"] or "", o["event_id"]),
        )
        if entry["meetings"] or entry["last_decision"] or entry["other_markets"]:
            result.append(entry)
    return {
        "project": project,
        "since": since,
        "computed_at": now.isoformat(),
        "assumption": ASSUMPTION,
        "cumulative_note": CUMULATIVE_NOTE,
        "banks": result,
    }
