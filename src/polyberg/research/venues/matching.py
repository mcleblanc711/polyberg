"""Deterministic candidate search terms and ranking. No model calls; the user confirms links.

The tokenizer is copied from `polyberg.registry_suggest` (kept equal by a test) because
research must not import legacy modules.
"""

from __future__ import annotations

import math
import re
from datetime import datetime

from polyberg.research.models import VenueCandidate

_STOPWORDS = frozenset(
    {
        "the", "a", "an", "of", "by", "on", "in", "to", "is", "are", "will",
        "and", "or", "for", "be", "with", "at", "this", "that", "any", "how",
        "many", "does", "do", "us", "x", "vs", "via", "end", "week", "day",
    }
)  # fmt: skip
_MONTHS = frozenset(
    "january february march april may june july august september october "
    "november december".split()
)  # fmt: skip
# Venue names, connectors and month abbreviations carry no matching signal across venues.
_NOISE = frozenset(
    {
        "polymarket", "kalshi", "manifold", "metaculus", "predictit",
        "between", "through", "from", "until", "after", "before", "than", "more", "fewer",
        "less", "least", "most", "there", "their", "what", "which", "when", "where", "who",
        "have", "has", "been", "into", "over", "under", "per", "its", "it", "as", "if", "not",
        "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
    }
)  # fmt: skip
QUERY_TOKENS = 3


def _tokens(text: str) -> set[str]:
    """Lower-case word/keyword set, dropping stopwords, numbers, and months."""
    words = re.split(r"[^a-z0-9]+", (text or "").lower())
    out: set[str] = set()
    for w in words:
        if not w or w in _STOPWORDS or w in _MONTHS or w.isdigit():
            continue
        out.add(w)
    return out


def tokens(text: str) -> set[str]:
    return _tokens(text) - _NOISE


def _numbers(text: str) -> set[str]:
    """Thresholds and dates ("40 or more", "Oct 26") distinguish otherwise similar markets."""
    return {n.lstrip("0") or "0" for n in re.findall(r"\d+", text or "")}


def jaccard(left: set[str], right: set[str]) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def _ordered_terms(text: str) -> list[tuple[str, bool]]:
    """(token, capitalized) in first-seen order. Question words are already stopwords, so a
    capitalized word — even the first — is treated as a proper noun ("Strait of Hormuz")."""
    seen: dict[str, bool] = {}
    for word in re.findall(r"[A-Za-z0-9]+", text or ""):
        token = word.lower()
        if token not in tokens(token):
            continue
        seen[token] = seen.get(token, False) or word[0].isupper()
    return list(seen.items())


def build_query(question: str, event_title: str | None = None) -> str:
    """Up to three distinctive terms: proper nouns first, then the longest remaining words."""
    terms = _ordered_terms(question)
    known = {t for t, _ in terms}
    terms += [(t, p) for t, p in _ordered_terms(event_title or "") if t not in known]
    proper = [t for t, p in terms if p]
    rest = sorted((t for t, p in terms if not p), key=lambda t: (-len(t), t))
    return " ".join((proper + rest)[:QUERY_TOKENS])


def fallback_query(query: str) -> str | None:
    """The single most distinctive term, for a retry when a multi-term search finds nothing."""
    first = query.split()[:1]
    return first[0] if first and len(query.split()) > 1 else None


def _distance(close_time: str | None, target: str | None) -> float:
    if not close_time or not target:
        return math.inf
    try:
        a = datetime.fromisoformat(close_time.replace("Z", "+00:00"))
        b = datetime.fromisoformat(target.replace("Z", "+00:00"))
        return abs((a - b).total_seconds())
    except (ValueError, TypeError):
        return math.inf


def rank(
    reference: str, close_time: str | None, candidates: list[VenueCandidate]
) -> list[VenueCandidate]:
    """Overlap of words and numbers first, then closeness of close dates, then identifier."""
    wanted = tokens(reference) | _numbers(reference)
    scored = [
        c.model_copy(
            update={"score": round(jaccard(wanted, tokens(c.title) | _numbers(c.title)), 4)}
        )
        for c in candidates
    ]
    return sorted(
        scored, key=lambda c: (-c.score, _distance(c.close_time, close_time), c.external_id)
    )
