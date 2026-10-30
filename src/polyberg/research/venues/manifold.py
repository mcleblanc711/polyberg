"""Manifold Markets (play money). Public GET endpoints; no key.

Binary markets report one probability; multiple-choice markets report one per answer.
Market descriptions are creator-written criteria (`textDescription`); the rich-text
`description` object is never stored. A "[Polymarket]" title marks a likely mirror market.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from urllib.parse import quote

from polyberg.http import ReadOnlyHttpClient
from polyberg.research.models import ExternalMarket, ExternalOutcome, ExternalQuote, VenueCandidate
from polyberg.research.public import price
from polyberg.research.venues.base import (
    SEARCH_LIMIT,
    Fetched,
    VenueError,
    count,
    epoch_ms,
    guarded,
    http_url,
    number,
    rules,
    text,
)

MANIFOLD = "https://api.manifold.markets"
MARKET_ID = re.compile(r"^[A-Za-z0-9]{1,40}$")


def _status(row: dict) -> str:
    if row.get("isResolved") is True:
        return "resolved"
    close = row.get("closeTime")
    if isinstance(close, (int, float)) and not isinstance(close, bool):
        return "closed" if close <= datetime.now(UTC).timestamp() * 1000 else "open"
    return "unknown"


def _market_type(row: dict) -> str | None:
    kind = row.get("outcomeType")
    if kind == "MULTIPLE_CHOICE":
        independent = row.get("shouldAnswersSumToOne") is False
        return "multiple_choice_independent" if independent else "multiple_choice"
    return kind.lower() if isinstance(kind, str) and kind.isidentifier() else None


def _mirror(title: str) -> bool:
    return "[polymarket]" in title.lower()


class ManifoldVenue:
    name = "manifold"
    money_kind = "play"
    data_source = "manifold"
    ttl = 5 * 60

    def __init__(self, http: ReadOnlyHttpClient | None = None):
        self.http = http or ReadOnlyHttpClient(MANIFOLD, timeout=10)

    def configured(self) -> bool:
        return True

    def validate_id(self, external_id: str) -> str:
        market_id = external_id.strip()
        if not MARKET_ID.fullmatch(market_id):
            raise VenueError("Invalid venue market identifier")
        return market_id

    def search(
        self, query: str, *, limit: int = SEARCH_LIMIT, include_closed: bool = False
    ) -> list[VenueCandidate]:
        params = {"term": query, "filter": "all" if include_closed else "open", "limit": limit}
        with guarded("Venue search failed"):
            rows = self.http.get_json("/v0/search-markets", params=params)
            if not isinstance(rows, list):
                raise VenueError("Malformed venue response")
            candidates = []
            for row in rows:
                market_id = row.get("id") if isinstance(row, dict) else None
                if not isinstance(market_id, str) or not MARKET_ID.fullmatch(market_id):
                    continue
                title = text(row.get("question")) or market_id
                binary = row.get("outcomeType") == "BINARY"
                candidates.append(
                    VenueCandidate(
                        venue="manifold",
                        external_id=market_id,
                        title=title,
                        url=http_url(row.get("url")),
                        status=_status(row),
                        close_time=epoch_ms(row.get("closeTime")),
                        market_type=_market_type(row),
                        money_kind="play",
                        probability=price(row.get("probability")) if binary else None,
                        price_kind="play_money_probability",
                        traders=count(row.get("uniqueBettorCount")),
                        mirror_hint=_mirror(title),
                    )
                )
            return candidates

    def fetch(self, external_id: str) -> Fetched:
        market_id = self.validate_id(external_id)
        with guarded("Venue market unavailable"):
            row = self.http.get_json(f"/v0/market/{quote(market_id, safe='')}")
            if not isinstance(row, dict) or row.get("id") != market_id:
                raise VenueError("Venue market unavailable")
            title = text(row.get("question")) or market_id
            kind = row.get("outcomeType")
            shared = {
                "price_kind": "play_money_probability",
                "volume_unit": "mana",
                "traders": count(row.get("uniqueBettorCount")),
                "upstream_as_of": epoch_ms(row.get("lastBetTime")),
            }
            warnings: list[str] = []
            outcomes: list[ExternalOutcome] = []
            quotes: list[ExternalQuote] = []
            if kind == "BINARY":
                probability = price(row.get("probability"))
                outcomes.append(ExternalOutcome(key="yes", label="Yes"))
                quotes.append(
                    ExternalQuote(
                        outcome_key="yes",
                        probability=probability,
                        volume=number(row.get("volume"), low=0),
                        volume_24h=number(row.get("volume24Hours"), low=0),
                        warnings=[] if probability is not None else ["Venue price unavailable"],
                        **shared,
                    )
                )
            elif kind == "MULTIPLE_CHOICE":
                answers = row.get("answers")
                for answer in answers if isinstance(answers, list) else []:
                    key = answer.get("id") if isinstance(answer, dict) else None
                    if not isinstance(key, str) or not MARKET_ID.fullmatch(key):
                        warnings.append("Malformed answer omitted")
                        continue
                    probability = price(answer.get("probability"))
                    outcomes.append(ExternalOutcome(key=key, label=text(answer.get("text")) or key))
                    quotes.append(
                        ExternalQuote(
                            outcome_key=key,
                            probability=probability,
                            volume=number(answer.get("volume"), low=0),
                            warnings=[] if probability is not None else ["Venue price unavailable"],
                            **shared,
                        )
                    )
                if row.get("shouldAnswersSumToOne") is False:
                    warnings.append("Answers are independent and need not sum to 1")
            else:
                warnings.append("Unsupported Manifold market type; no probability collected")
            if row.get("token") not in (None, "MANA"):
                warnings.append("Not a standard play-money (mana) market")
            market = ExternalMarket(
                venue="manifold",
                external_id=market_id,
                title=title,
                url=http_url(row.get("url")),
                api_url=f"{MANIFOLD}/v0/market/{market_id}",
                status=_status(row),
                close_time=epoch_ms(row.get("closeTime")),
                market_type=_market_type(row),
                money_kind="play",
                data_source=self.data_source,
                mirror_hint=_mirror(title),
                outcomes=outcomes,
                warnings=warnings,
            )
            return market, rules(row.get("textDescription")), quotes
