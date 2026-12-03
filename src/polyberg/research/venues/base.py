"""Shared venue contract, fixed diagnostics and defensive parsing helpers.

Adapters read public market data with the GET-only transport. Every failure becomes a
`VenueError` with a fixed message: upstream bodies, URLs and transport text never reach the
user, the database or an export.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Protocol

from pydantic import ValidationError

from polyberg.http import HttpReadError, HttpStatusError
from polyberg.research.models import (
    ExternalMarket,
    ExternalQuote,
    ExternalRules,
    ExternalSource,
    MoneyKind,
    VenueCandidate,
    VenueName,
    digest,
)
from polyberg.research.public import PublicDataError, number, string

SEARCH_LIMIT = 20

Fetched = tuple[ExternalMarket, ExternalRules | None, list[ExternalQuote]]


class VenueError(PublicDataError):
    """Fixed venue diagnostics; never carries upstream content."""


class Venue(Protocol):
    name: VenueName
    money_kind: MoneyKind
    data_source: str
    ttl: int

    def configured(self) -> bool: ...

    def validate_id(self, external_id: str) -> str: ...

    def search(
        self, query: str, *, limit: int = SEARCH_LIMIT, include_closed: bool = False
    ) -> list[VenueCandidate]: ...

    def fetch(self, external_id: str) -> Fetched: ...


def classify(exc: BaseException, default: str) -> VenueError:
    """Map transport failures to fixed messages. Only the status and Retry-After survive."""
    if isinstance(exc, VenueError):
        return exc
    if isinstance(exc, HttpStatusError):
        if exc.status in (401, 403):
            return VenueError("Venue rejected the request (credentials or visibility)")
        if exc.status == 404:
            return VenueError("Venue market unavailable")
        if exc.status == 429:
            wait = f" after {exc.retry_after} seconds" if exc.retry_after is not None else " later"
            return VenueError(f"Venue rate limit reached; retry{wait}")
        if exc.status >= 500:
            return VenueError("Venue temporarily unavailable")
    return VenueError(default)


@contextmanager
def guarded(default: str) -> Iterator[None]:
    """Any transport or shape failure inside becomes a fixed-message VenueError."""
    try:
        yield
    except VenueError:
        raise
    except (HttpReadError, OSError, TimeoutError) as exc:
        raise classify(exc, default) from None
    except (ValidationError, ValueError, TypeError, KeyError, AttributeError, IndexError):
        raise VenueError("Malformed venue response") from None


def text(value: object) -> str | None:
    result = string(value)
    return result if result and result.strip() else None


def probability_percent(value: object) -> float | None:
    """0–100 percentage (as some venues report) to a probability; invalid stays missing."""
    result = number(value, 0, 100)
    return None if result is None else round(result / 100, 10)


def count(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value >= 0 else None


def iso(value: object) -> str | None:
    """Timezone-qualified ISO timestamp, normalized to UTC; anything else stays missing."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(UTC).isoformat() if parsed.tzinfo else None


def epoch_ms(value: object) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or not 0 <= value < 32503680000000:  # before year 3000
        return None
    return datetime.fromtimestamp(value / 1000, UTC).isoformat()


def http_url(value: object) -> str | None:
    from urllib.parse import urlsplit

    if not isinstance(value, str):
        return None
    parsed = urlsplit(value)
    return value if parsed.scheme in {"http", "https"} and parsed.hostname else None


def rules(
    primary: object,
    secondary: object = None,
    sources: list[tuple[object, object]] | None = None,
    terms_url: object = None,
) -> ExternalRules | None:
    body = text(primary)
    if body is None:
        return None
    extra = text(secondary)
    kept = []
    for name, url in sources or []:
        if (link := http_url(url)) is not None:
            kept.append(ExternalSource(name=text(name) or link, url=link))
    return ExternalRules(
        primary=body,
        primary_sha256=digest(body),
        secondary=extra,
        secondary_sha256=digest(extra) if extra is not None else None,
        sources=kept,
        terms_url=http_url(terms_url),
    )
