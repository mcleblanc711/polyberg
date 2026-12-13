"""Rate-meetings board (RATES-01): central-bank decision markets grouped by bank and meeting.

A read-only view over stored data. Nothing here is written, related or constrained.

- **Parsing.** A contract's question must match, as a whole sentence, one of the one-decision
  wordings Polymarket uses for a bank's five-bucket meeting events (below). Anything else is
  left unparsed, never guessed: other sizes, "at least", counts, paths, two banks. Decision specs
  (RATES-00 M10) and event families (M09) replace this parsing later.
- **Meetings.** An event is a meeting when *every stored contract* of it (not only those
  selected) parses as a distinct bucket of one bank. Selected contracts of any other event that
  names a bank, in its title or in a contract question, are listed as other markets of each bank
  named, with raw prices and a warning when the event mixes banks or unread contracts.
- **Prices.** A bucket's price is the Yes price of the latest snapshot by retrieval time: the
  midpoint when one was read in that refresh, else the displayed price. A value the workspace
  only *retained* from an earlier refresh after a failed read is not a current price. The Yes
  outcome is found in each snapshot's own identification; without a "Yes" outcome there is no
  price. The raw sum is shown as is, never rescaled.
  - The expected change is computed on the normalised buckets, with an open-ended 50+ bucket
    valued at ±50 bp. That is an assumption, and it is labelled as one.
  - The cumulative expected change is the sum of the per-meeting expectations. Linearity of
    expectation holds whatever the dependence between meetings, so this needs no independence
    assumption. A joint distribution would need one; this view shows none.
- **Since.** Every price is compared with the latest snapshot retrieved at or before a chosen
  instant, so repricing after an announcement can be read directly.
- **Ended meetings.** A meeting whose contracts have all ended is collapsed into the bank's
  last decision. Its winner is a bucket whose Yes price settled at 0.99 or more. The view
  reads that from prices and does not claim it as the official decision.
- **Time.** Meetings are ordered by the parsed instant of their latest contract end, never by
  the text of the date.
"""

from __future__ import annotations

import json
import re
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime

from polyberg.research.models import Identification, Quote, is_ended
from polyberg.research.refresh import require_current
from polyberg.research.workspace import Workspace

BANKS: dict[str, str] = {
    "boc": "Bank of Canada",
    "fed": "Federal Reserve",
    "ecb": "European Central Bank",
    "boe": "Bank of England",
    "boj": "Bank of Japan",
}
# Names a text can use for a bank. Case-insensitive, except that the Fed is matched only as
# "Fed" or "FED": the lower-case word "fed" is a verb.
_BANK_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("boc", re.compile(r"\bBank of Canada\b|\bBoC\b", re.IGNORECASE)),
    ("boe", re.compile(r"\bBank of England\b|\bBoE\b", re.IGNORECASE)),
    ("boj", re.compile(r"\bBank of Japan\b|\bBoJ\b", re.IGNORECASE)),
    ("ecb", re.compile(r"\bECB\b|\bEuropean Central Bank\b", re.IGNORECASE)),
    ("fed", re.compile(r"\b(?:Fed|FED)\b|\b(?i:Federal Reserve|FOMC)\b")),
]

# The supported one-decision wordings, matched as whole sentences (case-insensitive, spaces
# collapsed). <dir> is increase/decrease (or increases/decreases), <amt> is 25 or 50+.
_MEETING = r"[A-Za-z]+(?: \d{4})?"
_AMOUNT = r"(?P<amount>25|50\+) bps"
_TEMPLATES: list[tuple[str, str]] = [
    ("boc", rf"Will the Bank of Canada (?P<dir>increase|decrease) the target for the overnight "
            rf"rate by {_AMOUNT} at the {_MEETING} interest rate announcement\?"),
    ("boc", rf"Will the Bank of Canada make no change to the target for the overnight rate at "
            rf"the {_MEETING} interest rate announcement\?"),
    ("fed", rf"Will the Fed (?P<dir>increase|decrease) interest rates by {_AMOUNT} after the "
            rf"{_MEETING} meeting\?"),
    ("fed", rf"Will there be no change in Fed interest rates after the {_MEETING} meeting\?"),
    ("ecb", rf"Will the ECB announce an? {_AMOUNT} (?P<dir>increase|decrease) at the "
            rf"{_MEETING} meeting\?"),
    ("ecb", rf"Will the ECB announce no change at the {_MEETING} meeting\?"),
    ("ecb", rf"Will the ECB (?P<dir>increase|decrease) the deposit facility rate by {_AMOUNT} "
            rf"at the {_MEETING} meeting\?"),
    ("ecb", rf"Will the ECB make no change to the deposit facility rate at the {_MEETING} "
            rf"meeting\?"),
    ("boe", rf"Bank of England (?P<dir>increase|decrease)s interest rates by {_AMOUNT} after "
            rf"{_MEETING} meeting\?"),
    ("boe", rf"No change in Bank of England['’]s interest rates after {_MEETING} meeting\?"),
    ("boe", rf"Will the Bank of England (?P<dir>increase|decrease) the Bank Rate by {_AMOUNT} "
            rf"at the {_MEETING} meeting\?"),
    ("boe", rf"Will the Bank of England make no change to the Bank Rate at the {_MEETING} "
            rf"meeting\?"),
]  # fmt: skip
_COMPILED = [(bank, re.compile(pattern, re.IGNORECASE)) for bank, pattern in _TEMPLATES]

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
MAX_SINCE = 40
# The workspace marks a value kept from an earlier refresh after a failed read with this text.
_RETAINED = "Historical {field} retained after failed public read"
# Clock and offset ranges are checked here, not left to datetime: Python reads "24:00" as the
# next midnight and folds an offset of "+05:60" into "+06:00". The desktop refuses both.
_ISO = re.compile(
    r"\d{4}-\d{2}-\d{2}(?:T(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d{1,6})?)?"
    r"(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)?)?"
)


@dataclass(frozen=True)
class RateBucket:
    bank: str
    key: str
    change_low_bps: int | None
    change_high_bps: int | None
    label: str


def banks_named(text: str) -> set[str]:
    return {bank for bank, pattern in _BANK_PATTERNS if pattern.search(text)}


def bank_of(text: str) -> str | None:
    """The one bank a text names, or None when it names none or several."""
    found = banks_named(text)
    return found.pop() if len(found) == 1 else None


def parse_rate_bucket(question: str) -> RateBucket | None:
    """Bank and change bucket of a contract whose whole question is one of the supported
    one-decision wordings; None for anything else."""
    text = " ".join(question.split())
    for bank, pattern in _COMPILED:
        match = pattern.fullmatch(text)
        # The sentence must name its own bank and no other (e.g. "… after the ECB meeting").
        if match is None or banks_named(text) != {bank}:
            continue
        groups = match.groupdict()
        if groups.get("dir") is None:
            key = "hold"
        else:
            up = groups["dir"].lower() == "increase"
            key = ("up" if up else "down") + ("50" if groups["amount"] == "50+" else "25")
        _, low, high, label = next(b for b in BUCKETS if b[0] == key)
        return RateBucket(bank, key, low, high, label)
    return None


def _instant(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _maybe_instant(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return _instant(value)
    except ValueError:
        return None


def parse_since(value: str | None) -> datetime | None:
    """An ISO 8601 date or date-time (``T`` separator; ``Z`` or ``±HH:MM``, or no zone for
    UTC) of at most 40 characters, with real calendar values; anything else is refused."""
    if value is None:
        return None
    if len(value) > MAX_SINCE or not _ISO.fullmatch(value):
        raise ValueError("since must be an ISO 8601 time")
    try:
        return _instant(value)
    except ValueError as exc:
        raise ValueError("since must be an ISO 8601 time") from exc


def _yes_price(workspace: Workspace, snapshot: dict) -> dict:
    """Yes price in one snapshot, found through that snapshot's own identification."""
    none = {"price": None, "price_source": None}
    ident = Identification.model_validate_json(snapshot["identification"])
    yes = [o for o in ident.outcomes if o.label.strip().lower() == "yes"]
    if len(yes) != 1:
        return none
    row = workspace.store.one(
        "SELECT data FROM outcome_quotes WHERE snapshot_id=? AND outcome_id=?",
        (snapshot["snapshot_id"], yes[0].outcome_id),
    )
    if row is None:
        return none
    quote = Quote.model_validate_json(row["data"])
    for field, source in (("midpoint", "midpoint"), ("displayed_price", "displayed")):
        value = getattr(quote, field)
        if value is not None and _RETAINED.format(field=field) not in quote.warnings:
            return {"price": value, "price_source": source}
    return none


def _prices(workspace: Workspace, market_id: str, since: datetime | None) -> dict:
    rows = workspace.store.all(
        "SELECT snapshot_id, retrieved_at, identification FROM market_snapshots WHERE market_id=?",
        (market_id,),
    )
    # By retrieval time, not insertion order: a slower refresh can commit after a newer one.
    snapshots = sorted(
        ((t, r) for r in rows if (t := _maybe_instant(r["retrieved_at"])) is not None),
        key=lambda pair: (pair[0], pair[1]["snapshot_id"]),
    )
    out: dict = {"price": None, "price_source": None, "retrieved_at": None,
                 "baseline": None, "baseline_retrieved_at": None, "delta": None}  # fmt: skip
    if snapshots:
        latest = snapshots[-1][1]
        out.update(_yes_price(workspace, latest))
        out["retrieved_at"] = latest["retrieved_at"]
    if since is not None:
        before = [r for t, r in snapshots if t <= since]
        if before:
            base = _yes_price(workspace, before[-1])["price"]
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


def _end(markets: list[Identification]) -> tuple[datetime | None, str | None]:
    """The latest contract end, by parsed instant, with its text as stored."""
    ends = [(t, m.trading_end) for m in markets if (t := _maybe_instant(m.trading_end))]
    return max(ends, key=lambda pair: pair[0]) if ends else (None, None)


def _order(end: datetime | None, event_id: str) -> tuple:
    return (end is None, end or datetime.min.replace(tzinfo=UTC), event_id)


def _identity(row) -> Identification:
    ident = Identification.model_validate_json(row["identification"])
    ident.event_id = row["event_id"]
    return ident


def _selected(workspace: Workspace, project: str | None) -> list[Identification]:
    ids = workspace.select(project=project) if project else workspace.select()
    return [_identity(workspace.require(market_id)) for market_id in ids]


def _siblings(workspace: Workspace, event_id: str) -> list[Identification]:
    rows = workspace.store.all(
        "SELECT market_id, event_id, identification FROM markets WHERE event_id=?", (event_id,)
    )
    return [_identity(r) for r in rows]


def rate_board(
    workspace: Workspace,
    project: str | None = None,
    since: str | None = None,
    now: datetime | None = None,
    *,
    refresh_id: int | None = None,
) -> dict:
    # All membership, price and reference reads share the same SQLite snapshot.
    with (
        nullcontext()
        if workspace.db.in_transaction
        else workspace.store.transaction(read_only=True)
    ):
        if refresh_id is not None:
            require_current(workspace.store, refresh_id, workspace.select(project=project))
        return _rate_board(workspace, project, since, now or datetime.now(UTC))


def _rate_board(
    workspace: Workspace, project: str | None, since: str | None, now: datetime
) -> dict:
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
        # One read of the event decides everything below: its shape, end and lifecycle come from
        # every stored contract of it (not only those selected); its cells and listed contracts
        # are the selected ones, taken from that same read.
        siblings = _siblings(workspace, event_id) if markets[0].event_id else []
        stored = list({**{m.market_id: m for m in markets},
                       **{m.market_id: m for m in siblings}}.values())  # fmt: skip
        chosen = {m.market_id for m in markets}
        parsed = [(m, parse_rate_bucket(m.question)) for m in stored]
        shape_banks = {b.bank for _, b in parsed if b}
        keys = [b.key for _, b in parsed if b]
        meeting_shaped = (
            all(b for _, b in parsed) and len(shape_banks) == 1 and len(keys) == len(set(keys))
        )
        end_at, end_text = _end(stored)
        if not meeting_shaped:
            named = set().union(banks_named(title), *(banks_named(m.question) for m in stored))
            if not named:
                continue
            warnings = []
            if len(named) > 1:
                names = ", ".join(BANKS[b] for b in sorted(named, key=list(BANKS).index))
                warnings.append(f"This event names several banks: {names}")
            if any(b for _, b in parsed) and not all(b for _, b in parsed):
                warnings.append("Some contracts in this event could not be read as rate buckets")
            if len(keys) != len(set(keys)):
                warnings.append("Two contracts read as the same bucket")
            listed = [m for m in stored if m.market_id in chosen]
            other = {
                "event_id": event_id, "title": title, "trading_end": end_text, "_end": end_at,
                "ended": all(is_ended(m, now) for m in stored), "warnings": warnings,
                "markets": sorted(({"market_id": m.market_id, "question": m.question,
                                    "ended": is_ended(m, now),
                                    **_prices(workspace, m.market_id, at)}
                                   for m in listed), key=lambda x: x["market_id"]),
            }  # fmt: skip
            for bank in named:
                bank_entry(bank)["other_markets"].append(other)
            continue
        bank = shape_banks.pop()
        buckets = {
            b.key: {"key": b.key, "label": b.label, "market_id": m.market_id,
                    "question": m.question, "ended": is_ended(m, now),
                    **_prices(workspace, m.market_id, at)}
            for m, b in parsed if b and m.market_id in chosen
        }  # fmt: skip
        missing = [label for key, _, _, label in BUCKETS if key not in buckets]
        meeting = {
            "event_id": event_id,
            "title": title,
            "trading_end": end_text,
            "_end": end_at,
            "ended": all(is_ended(m, now) for m in stored),
            "buckets": [buckets.get(key) for key, _, _, _ in BUCKETS],
            "sum": round(sum(b["price"] for b in buckets.values() if b["price"] is not None), 6),
            "expected_change_bps": _expected(buckets, "price"),
            "baseline_expected_change_bps": _expected(buckets, "baseline") if at else None,
            "warnings": [f"Missing buckets: {', '.join(missing)}"] if missing else [],
            # Every stored bucket of the event, for settling it when it is the last decision.
            "_stored": [(m.market_id, b.label) for m, b in parsed],
        }
        bank_entry(bank)["meetings"].append(meeting)

    order = {bank: i for i, bank in enumerate(BANKS)}
    result = []
    for bank in sorted(banks, key=lambda b: (order.get(b, len(order)), b)):
        entry = banks[bank]
        meetings = sorted(entry["meetings"], key=lambda m: _order(m["_end"], m["event_id"]))
        ended = [m for m in meetings if m["ended"]]
        upcoming = [m for m in meetings if not m["ended"]]
        if ended:
            # The latest dated decision; an ended meeting without an end date never displaces it.
            dated = [m for m in ended if m["_end"] is not None]
            last = (dated or ended)[-1]
            # The winner is read from every stored bucket of the meeting, not only those
            # selected: the settled contract may be outside the project. Selected buckets reuse
            # the prices already read; the others are read now, for this one meeting.
            shown = {b["market_id"]: b["price"] for b in last["buckets"] if b}
            winners = []
            for market_id, label in last["_stored"]:
                price = (shown[market_id] if market_id in shown
                         else _prices(workspace, market_id, None)["price"])  # fmt: skip
                if price is not None and price >= SETTLED:
                    winners.append((label, market_id))
            entry["last_decision"] = {
                "event_id": last["event_id"], "title": last["title"],
                "trading_end": last["trading_end"],
                "settled_bucket": winners[0][0] if len(winners) == 1 else None,
                "settled_market_id": winners[0][1] if len(winners) == 1 else None,
                "warnings": list(last["warnings"]),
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
        others = sorted(
            # An ended event is hidden unless it carries a warning (a mixed or duplicate-bucket
            # event): those are never dropped silently, and stay listed marked as ended.
            (o for o in entry["other_markets"] if not o["ended"] or o["warnings"]),
            key=lambda o: _order(o["_end"], o["event_id"]),
        )
        entry["meetings"] = [_public(m) for m in upcoming]
        entry["other_markets"] = [_public(o) for o in others]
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


def _public(row: dict) -> dict:
    return {k: v for k, v in row.items() if not k.startswith("_")}
