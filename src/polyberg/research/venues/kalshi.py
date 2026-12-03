"""Kalshi venue. Market data comes from a swappable source (Adjacent's public tier today).

Links store the bare Kalshi ticker, so they survive a change of data source.
"""

from __future__ import annotations

import re
from typing import Protocol

from polyberg.research.models import VenueCandidate
from polyberg.research.venues.base import SEARCH_LIMIT, Fetched, VenueError

TICKER = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,120}$")


class KalshiSource(Protocol):
    data_source: str

    def search(
        self, query: str, *, limit: int = SEARCH_LIMIT, include_closed: bool = False
    ) -> list[VenueCandidate]: ...

    def fetch(self, ticker: str) -> Fetched: ...


class KalshiVenue:
    name = "kalshi"
    money_kind = "real"
    ttl = 15 * 60

    def __init__(self, source: KalshiSource):
        self.source = source
        self.data_source = source.data_source

    def configured(self) -> bool:
        return True

    def validate_id(self, external_id: str) -> str:
        ticker = external_id.strip().upper().removeprefix("KALSHI:")
        if not TICKER.fullmatch(ticker):
            raise VenueError("Invalid venue market identifier")
        return ticker

    def search(
        self, query: str, *, limit: int = SEARCH_LIMIT, include_closed: bool = False
    ) -> list[VenueCandidate]:
        return self.source.search(query, limit=limit, include_closed=include_closed)

    def fetch(self, external_id: str) -> Fetched:
        return self.source.fetch(self.validate_id(external_id))
