"""Search other venues, confirm links, and compare cached venue data with Polymarket.

Network reads finish before any transaction. Venue observations are append-only and shared by
every link to the same external market; a cache hit writes nothing.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import get_args

from pydantic import TypeAdapter

from polyberg.research.models import (
    Event,
    ExternalMarket,
    ExternalQuote,
    ExternalRules,
    Identification,
    Orientation,
    PolymarketPriceKind,
    Quote,
    VenueComparison,
    VenueLink,
    VenueObservation,
    VenueRelation,
    VenueSummary,
    canonical,
    digest,
    utcnow,
)
from polyberg.research.venues.base import Fetched, VenueError
from polyberg.research.venues.matching import build_query, fallback_query, rank

FETCH_LIMIT = 25  # Venue fetches per request; the rest are served from cache.
NOTE_LIMIT = 4000
_QUOTES = TypeAdapter(list[ExternalQuote])
_LINK_COLUMNS = (
    "link_id,market_id,outcome_id,venue,external_id,external_outcome,relation,orientation,"
    "note,linked_rules_version_id,created_at"
)


def _identity(ws, market_id: str) -> Identification:
    return Identification.model_validate_json(ws.require(market_id)["identification"])


def _venue(ws, name: str):
    venue = ws.venues.get(name)
    if not venue.configured():
        raise VenueError(f"{name.capitalize()} is not configured")
    return venue


def search(
    ws, market_id: str, venue_name: str, query: str | None = None, include_closed: bool = False
) -> dict:
    """Ranked candidates for the user to review. Writes nothing."""
    identity = _identity(ws, market_id)
    venue = ws.venues.get(venue_name)
    event = (
        ws.store.one("SELECT data FROM events WHERE event_id=?", (identity.event_id,))
        if identity.event_id
        else None
    )
    title = Event.model_validate_json(event["data"]).title if event else None
    terms = (query or "").strip() or build_query(identity.question, title)
    result = {"venue": venue_name, "query": terms, "configured": venue.configured()}
    if not result["configured"]:
        return {**result, "candidates": []}
    if not terms:
        raise VenueError("Venue search requires a query")
    candidates = venue.search(terms, include_closed=include_closed)
    if not candidates and not (query or "").strip() and (retry := fallback_query(terms)):
        candidates, result["query"] = venue.search(retry, include_closed=include_closed), retry
    reference = " ".join(filter(None, [identity.question, title]))
    ranked = rank(reference, identity.trading_end, candidates)
    return {**result, "candidates": [c.model_dump() for c in ranked]}


def preview(ws, venue_name: str, external_id: str) -> dict:
    """Read one venue market (rules, outcomes, quotes) before linking. Writes nothing."""
    market, rules, quotes = _venue(ws, venue_name).fetch(external_id)
    return VenueObservation(
        market=market, rules=rules, quotes=quotes, retrieved_at=utcnow()
    ).model_dump()


def _save(ws, venue: str, external_id: str, data_source: str, fetched: Fetched, at: str):
    market, rules, quotes = fetched
    version_id = None
    if rules is not None:
        data = canonical(rules)
        ws.db.execute(
            "INSERT OR IGNORE INTO venue_rules_versions"
            "(venue,external_id,content_hash,data,first_retrieved_at) VALUES (?,?,?,?,?)",
            (venue, external_id, digest(data), data, at),
        )
        version_id = ws.store.one(
            "SELECT venue_rules_version_id FROM venue_rules_versions "
            "WHERE venue=? AND external_id=? AND content_hash=?",
            (venue, external_id, digest(data)),
        )["venue_rules_version_id"]
    ws.db.execute(
        "INSERT INTO venue_observations"
        "(venue,external_id,data_source,venue_rules_version_id,retrieved_at,market,quotes) "
        "VALUES (?,?,?,?,?,?,?)",
        (
            venue,
            external_id,
            data_source,
            version_id,
            at,
            canonical(market),
            canonical([q.model_dump() for q in quotes]),
        ),
    )
    return version_id


def _active(ws, market_id, outcome_id, venue, external_id, external_outcome) -> bool:
    return bool(
        ws.store.one(
            "SELECT 1 FROM venue_links WHERE market_id=? AND outcome_id=? AND venue=? "
            "AND external_id=? AND external_outcome=? AND removed_at IS NULL",
            (market_id, outcome_id, venue, external_id, external_outcome),
        )
    )


def link(
    ws,
    market_id: str,
    venue_name: str,
    external_id: str,
    *,
    relation: str,
    orientation: str,
    outcome_id: str | None = None,
    external_outcome: str | None = None,
    note: str = "",
) -> int:
    """Record a user-confirmed link after reading the venue market once."""
    outcomes = [o.outcome_id for o in _identity(ws, market_id).outcomes]
    outcome_id = outcome_id or (outcomes[0] if outcomes else None)
    if outcome_id not in outcomes:
        raise VenueError("Outcome does not belong to this market")
    if relation not in get_args(VenueRelation) or orientation not in get_args(Orientation):
        raise VenueError("Invalid venue relation or orientation")
    note = note.strip()
    if len(note) > NOTE_LIMIT:
        raise VenueError("Venue link note is too long")
    venue = _venue(ws, venue_name)
    eid = venue.validate_id(external_id)
    duplicate = VenueError("Venue market already linked to this outcome")
    if external_outcome is not None and _active(
        ws, market_id, outcome_id, venue_name, eid, external_outcome
    ):
        raise duplicate
    fetched = venue.fetch(eid)
    keys = [o.key for o in fetched[0].outcomes]
    if external_outcome is None:
        if len(keys) != 1:
            raise VenueError("Choose the venue outcome to link")
        external_outcome = keys[0]
    elif external_outcome not in keys:
        raise VenueError("External outcome not found in venue market")
    at = utcnow()
    with ws.store.transaction():
        if _active(ws, market_id, outcome_id, venue_name, eid, external_outcome):
            raise duplicate
        version_id = _save(ws, venue_name, eid, venue.data_source, fetched, at)
        link_id = ws.db.execute(
            "INSERT INTO venue_links(market_id,outcome_id,venue,external_id,external_outcome,"
            "relation,orientation,note,linked_rules_version_id,created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                market_id,
                outcome_id,
                venue_name,
                eid,
                external_outcome,
                relation,
                orientation,
                note,
                version_id,
                at,
            ),
        ).lastrowid
        ws.store.history(
            market_id,
            "venue_link",
            f"{venue_name}:{eid}:{external_outcome} ({relation}, {orientation})",
        )
    return link_id


def unlink(ws, market_id: str, link_id: int) -> None:
    ws.require(market_id)
    row = ws.store.one(
        "SELECT venue,external_id FROM venue_links WHERE link_id=? AND market_id=? "
        "AND removed_at IS NULL",
        (link_id, market_id),
    )
    if row is None:
        raise VenueError("Unknown or removed venue link")
    with ws.store.transaction():
        ws.db.execute("UPDATE venue_links SET removed_at=? WHERE link_id=?", (utcnow(), link_id))
        ws.store.history(market_id, "venue_unlink", f"{row['venue']}:{row['external_id']}")


def links(ws, market_id: str) -> list[VenueLink]:
    return [
        VenueLink.model_validate(row)
        for row in ws.store.all(
            f"SELECT {_LINK_COLUMNS} FROM venue_links WHERE market_id=? AND removed_at IS NULL "
            "ORDER BY link_id",
            (market_id,),
        )
    ]


def _latest(ws, venue: str, external_id: str) -> dict | None:
    return ws.store.one(
        "SELECT * FROM venue_observations WHERE venue=? AND external_id=? "
        "ORDER BY observation_id DESC LIMIT 1",
        (venue, external_id),
    )


def polymarket_price(
    ws, market_id: str, outcome_id: str
) -> tuple[float | None, PolymarketPriceKind | None, str | None]:
    """Latest collected Polymarket number for one outcome: midpoint, displayed, last trade."""
    snapshot = ws.store.one(
        "SELECT snapshot_id,retrieved_at FROM market_snapshots WHERE market_id=? "
        "ORDER BY snapshot_id DESC LIMIT 1",
        (market_id,),
    )
    row = snapshot and ws.store.one(
        "SELECT data FROM outcome_quotes WHERE snapshot_id=? AND outcome_id=?",
        (snapshot["snapshot_id"], outcome_id),
    )
    if not row:
        return None, None, None
    q = Quote.model_validate_json(row["data"])
    for kind, value, at in (
        ("midpoint", q.midpoint, q.midpoint_retrieved_at),
        ("displayed_price", q.displayed_price, q.displayed_at),
        ("last_trade", q.last_trade, q.last_trade_retrieved_at),
    ):
        if value is not None:
            return value, kind, at or snapshot["retrieved_at"]
    return None, None, None


def _comparison(ws, link: VenueLink, row: dict | None, notes: list[str]) -> VenueComparison:
    warnings = list(notes)
    market = quote = rules = version_id = None
    if row is None:
        warnings.append("No venue data retrieved yet")
    else:
        market = ExternalMarket.model_validate_json(row["market"])
        quotes = _QUOTES.validate_json(row["quotes"])
        quote = next((q for q in quotes if q.outcome_key == link.external_outcome), None)
        version_id = row["venue_rules_version_id"]
        if version_id is not None:
            data = ws.store.one(
                "SELECT data FROM venue_rules_versions WHERE venue_rules_version_id=?",
                (version_id,),
            )["data"]
            rules = ExternalRules.model_validate_json(data)
        elif link.linked_rules_version_id is not None:
            warnings.append("Venue rules unavailable in the latest retrieval")
        if quote is None:
            warnings.append("Linked venue outcome not present in the latest retrieval")
        if market.status in ("closed", "resolved"):
            warnings.append(f"Venue market is {market.status}")
    p = quote.probability if quote else None
    effective = None if p is None else p if link.orientation == "same" else round(1 - p, 10)
    pm, pm_kind, pm_at = polymarket_price(ws, link.market_id, link.outcome_id)
    if pm is None:
        warnings.append("Polymarket price unavailable; refresh public data")
    gap = (
        round((effective - pm) * 100, 2)
        if link.relation == "same" and effective is not None and pm is not None
        else None
    )
    return VenueComparison(
        link=link,
        market=market,
        rules=rules,
        rules_version_id=version_id,
        rules_changed_since_link=(
            version_id is not None
            and link.linked_rules_version_id is not None
            and version_id != link.linked_rules_version_id
        ),
        quote=quote,
        effective_probability=effective,
        derivation="direct" if link.orientation == "same" else "inverted",
        polymarket_probability=pm,
        polymarket_price_kind=pm_kind,
        polymarket_as_of=pm_at,
        gap_pp=gap,
        retrieved_at=row["retrieved_at"] if row else None,
        warnings=warnings,
    )


def compare(ws, market_id: str, refetch: bool = False) -> dict:
    """Linked venues beside Polymarket; fetch only missing, expired or refetched markets."""
    ws.require(market_id)
    active = links(ws, market_id)
    configured = ws.venues.configured()
    now, budget = datetime.now(UTC), FETCH_LIMIT
    fetched: dict[tuple[str, str], tuple[Fetched, str, str]] = {}
    notes: dict[tuple[str, str], list[str]] = {}
    for pair in sorted({(lk.venue, lk.external_id) for lk in active}):
        name, eid = pair
        if not configured.get(name):
            notes[pair] = [f"{name.capitalize()} is not configured; showing cached data"]
            continue
        venue, row = ws.venues.get(name), _latest(ws, *pair)
        if row and not refetch:
            age = (now - datetime.fromisoformat(row["retrieved_at"])).total_seconds()
            if 0 <= age < venue.ttl:
                continue
        if budget == 0:
            notes[pair] = ["Venue refresh deferred (per-request limit); showing cached data"]
            continue
        budget -= 1
        try:
            fetched[pair] = (venue.fetch(eid), venue.data_source, utcnow())
        except VenueError as exc:
            notes[pair] = [
                f"Venue refresh failed ({exc}); showing data retrieved at {row['retrieved_at']}"
                if row
                else f"Venue data unavailable ({exc})"
            ]
    if fetched:
        with ws.store.transaction():
            for (name, eid), (data, source, at) in fetched.items():
                _save(ws, name, eid, source, data, at)
    comparisons = [
        _comparison(
            ws,
            lk,
            _latest(ws, lk.venue, lk.external_id),
            notes.get((lk.venue, lk.external_id), []),
        )
        for lk in active
    ]
    return {
        "market_id": market_id,
        "configured": configured,
        "comparisons": [c.model_dump() for c in comparisons],
    }


def cached(ws, market_id: str) -> list[VenueComparison]:
    """Each confirmed link with its latest cached comparison: no network, no writes."""
    return [
        _comparison(ws, lk, _latest(ws, lk.venue, lk.external_id), [])
        for lk in links(ws, market_id)
    ]


def summary(ws, market_id: str) -> list[VenueSummary]:
    """Cached comparisons only: no network, no writes (safe inside the `list` read)."""
    result = []
    for c in cached(ws, market_id):
        lk = c.link
        result.append(
            VenueSummary(
                link_id=lk.link_id,
                venue=lk.venue,
                relation=lk.relation,
                title=c.market.title if c.market else None,
                money_kind=c.market.money_kind if c.market else None,
                price_kind=c.quote.price_kind if c.quote else None,
                effective_probability=c.effective_probability,
                gap_pp=c.gap_pp,
                retrieved_at=c.retrieved_at,
            )
        )
    return result
