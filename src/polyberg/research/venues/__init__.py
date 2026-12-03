"""Other prediction venues as read-only context beside Polymarket (information only)."""

from __future__ import annotations

from polyberg.research.venues.adjacent import AdjacentKalshiSource
from polyberg.research.venues.base import Venue, VenueError
from polyberg.research.venues.kalshi import KalshiVenue
from polyberg.research.venues.manifold import ManifoldVenue


class VenueSet:
    def __init__(self, venues: dict[str, Venue]):
        self.venues = dict(venues)

    def get(self, name: str) -> Venue:
        venue = self.venues.get(name)
        if venue is None:
            raise VenueError("Unknown venue")
        return venue

    def configured(self) -> dict[str, bool]:
        return {name: venue.configured() for name, venue in sorted(self.venues.items())}


def default_venues() -> VenueSet:
    """Construct clients only; no network until a venue operation runs."""
    return VenueSet({"kalshi": KalshiVenue(AdjacentKalshiSource()), "manifold": ManifoldVenue()})


__all__ = ["VenueError", "VenueSet", "default_venues"]
