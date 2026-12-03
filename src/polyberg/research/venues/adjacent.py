"""Kalshi market data through Adjacent's free public API (no key, ~15-minute delay).

Only `/api/v1/public/*` is read. The free tier reports the latest traded price on a 0–100
scale and no bid/ask, so quotes are labelled `last_trade` with a delay note.
"""

from __future__ import annotations

from urllib.parse import quote

from polyberg.http import ReadOnlyHttpClient
from polyberg.research.models import ExternalMarket, ExternalOutcome, ExternalQuote, VenueCandidate
from polyberg.research.venues.base import (
    SEARCH_LIMIT,
    Fetched,
    VenueError,
    guarded,
    http_url,
    iso,
    number,
    probability_percent,
    rules,
    text,
)

ADJACENT = "https://api.adjacent.markets"
DELAY_NOTE = "Adjacent free tier: ~15-minute delayed last trade; no bid/ask"
_STATUS = {
    "active": "open",
    "closed": "closed",
    "expired": "closed",
    "resolved": "resolved",
}


def _ticker(row: dict) -> str | None:
    if row.get("platform") != "kalshi":
        return None
    market_id = text(row.get("market_id")) or ""
    ticker = text(row.get("ticker")) or market_id.removeprefix("kalshi:")
    return ticker if market_id in ("", f"kalshi:{ticker}") else None


def _quote(row: dict) -> ExternalQuote:
    probability = probability_percent(row.get("probability"))
    warnings = [] if probability is not None else ["Venue price unavailable"]
    return ExternalQuote(
        outcome_key="yes",
        probability=probability,
        price_kind="last_trade",
        volume=number(row.get("volume"), low=0),
        volume_unit=text(row.get("volume_unit")),
        volume_24h=number(row.get("volume_24h"), low=0),
        open_interest=number(row.get("open_interest"), low=0),
        open_interest_unit=text(row.get("open_interest_unit")),
        warnings=warnings,
    )


class AdjacentKalshiSource:
    data_source = "adjacent"

    def __init__(self, http: ReadOnlyHttpClient | None = None):
        self.http = http or ReadOnlyHttpClient(ADJACENT, timeout=10)

    def api_url(self, ticker: str) -> str:
        return f"{ADJACENT}/api/v1/public/markets/kalshi:{ticker}"

    def _market(self, row: dict, ticker: str) -> ExternalMarket:
        return ExternalMarket(
            venue="kalshi",
            external_id=ticker,
            parent_id=text(row.get("event_ticker")),
            title=text(row.get("question")) or ticker,
            url=http_url(row.get("link")),
            api_url=self.api_url(ticker),
            status=_STATUS.get(row.get("status"), "unknown"),
            close_time=iso(row.get("end_date")),
            market_type=text(row.get("market_type")),
            money_kind="real",
            data_source=self.data_source,
            delay_note=DELAY_NOTE,
            outcomes=[ExternalOutcome(key="yes", label=text(row.get("yes_sub_title")) or "Yes")],
        )

    def search(
        self, query: str, *, limit: int = SEARCH_LIMIT, include_closed: bool = False
    ) -> list[VenueCandidate]:
        params = {
            "search": query,
            "scope": "all",
            "venue": "kalshi",
            "per_page": limit,
            "status": "all" if include_closed else None,
        }
        with guarded("Venue search failed"):
            payload = self.http.get_json("/api/v1/public/markets", params=params)
            rows = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(rows, list):
                raise VenueError("Malformed venue response")
            candidates = []
            for row in rows:
                ticker = _ticker(row) if isinstance(row, dict) else None
                if ticker is None:
                    continue
                market, quote = self._market(row, ticker), _quote(row)
                candidates.append(
                    VenueCandidate(
                        venue="kalshi",
                        external_id=ticker,
                        parent_id=market.parent_id,
                        title=market.title,
                        url=market.url,
                        status=market.status,
                        close_time=market.close_time,
                        market_type=market.market_type,
                        money_kind="real",
                        probability=quote.probability,
                        price_kind="last_trade",
                        open_interest=quote.open_interest,
                    )
                )
            return candidates

    def fetch(self, ticker: str) -> Fetched:
        with guarded("Venue market unavailable"):
            row = self.http.get_json(f"/api/v1/public/markets/kalshi:{quote(ticker, safe='')}")
            if not isinstance(row, dict) or _ticker(row) != ticker:
                raise VenueError("Venue market unavailable")
            settlement = row.get("settlement") if isinstance(row.get("settlement"), dict) else {}
            listed = settlement.get("sources")
            sources = [
                (s.get("name"), s.get("url"))
                for s in (listed if isinstance(listed, list) else [])
                if isinstance(s, dict)
            ]
            return (
                self._market(row, ticker),
                rules(
                    row.get("rules_primary"),
                    row.get("rules_secondary"),
                    sources,
                    settlement.get("terms_url"),
                ),
                [_quote(row)],
            )
