"""Other venues: adapters, matching, links, cached comparisons, storage and isolation."""

from __future__ import annotations

import copy
import json
import random
import sqlite3
from email.message import Message
from urllib.error import HTTPError

import pytest
from pydantic import ValidationError
from test_research import AT, SENTINEL
from test_research_viewer import fakes

from polyberg import registry_suggest
from polyberg.cli import main
from polyberg.http import HttpReadError, HttpStatusError, ReadOnlyHttpClient
from polyberg.research import storage
from polyberg.research import workspace as workspace_module
from polyberg.research.models import VenueCandidate, digest
from polyberg.research.packets import freeze, render
from polyberg.research.public import PublicClient
from polyberg.research.service import Request, dispatch
from polyberg.research.storage import Store
from polyberg.research.venues import VenueSet, links, matching
from polyberg.research.venues.adjacent import DELAY_NOTE, AdjacentKalshiSource
from polyberg.research.venues.base import VenueError
from polyberg.research.venues.kalshi import KalshiVenue
from polyberg.research.venues.manifold import ManifoldVenue
from polyberg.research.workspace import Workspace

T25, T30 = "KXSYNTH-26NOV01-T25", "KXSYNTH-26NOV01-T30"
SEARCH = "/api/v1/public/markets"
FUTURE_MS, PAST_MS = 4102444800000, 1700000000000  # 2100-01-01, 2023-11-14
KALSHI_RULES = "If the synthetic monitor reports more than 25 transit calls, resolves Yes.\n"


def adjacent_row(ticker=T25, **overrides):
    row = {
        "market_id": f"kalshi:{ticker}",
        "ticker": ticker,
        "display_ticker": ticker,
        "platform": "kalshi",
        "question": "Will there be more than 25 synthetic transit calls from Oct 26 to Nov 1?",
        "link": "https://example.invalid/kalshi/kxsynth",
        "probability": 34.0,
        "volume": 5693.92,
        "volume_unit": "contracts",
        "volume_24h": 2161.48,
        "volume_24h_unit": "contracts",
        "open_interest": 3062.26,
        "open_interest_unit": "contracts",
        "status": "active",
        "category": "Politics",
        "end_date": "2026-11-03T14:00:00Z",
        "owner": SENTINEL,
    }
    row.update(overrides)
    return row


def adjacent_detail(ticker=T25, **overrides):
    row = adjacent_row(ticker)
    row.update(
        {
            "event_ticker": "KXSYNTH-26NOV01",
            "market_type": "binary",
            "yes_sub_title": "Above 25",
            "rules_primary": KALSHI_RULES,
            "rules_secondary": "Daily counts are summed over the week.",
            "settlement": {
                "sources": [
                    {"name": "Synthetic Monitor", "url": "https://example.invalid/monitor"},
                    {"name": "Unsafe", "url": "javascript:alert(1)"},
                    "not-an-object",
                ],
                "terms_url": "https://example.invalid/terms.pdf",
                "account": SENTINEL,
            },
            "stats": {"trailing_returns": [{"label": SENTINEL}]},
        }
    )
    row.update(overrides)
    return row


def manifold_binary(mid="SynthBin01", **overrides):
    row = {
        "id": mid,
        "question": "Synthetic traffic returns to normal by December 31? [Polymarket]",
        "url": "https://example.invalid/manifold/synthetic",
        "outcomeType": "BINARY",
        "probability": 0.11,
        "closeTime": FUTURE_MS,
        "isResolved": False,
        "uniqueBettorCount": 40,
        "volume": 10651.2,
        "volume24Hours": 12.5,
        "lastBetTime": 1793305748434,
        "token": "MANA",
        "textDescription": "Resolves YES if the synthetic monitor reports normal traffic.",
        "description": {"type": "doc", "content": [{"text": SENTINEL}]},
        "creatorId": SENTINEL,
    }
    row.update(overrides)
    return row


def manifold_choice(mid="SynthChoice1", **overrides):
    row = manifold_binary(
        mid,
        question="Synthetic traffic returns to normal by ...",
        outcomeType="MULTIPLE_CHOICE",
        shouldAnswersSumToOne=False,
        answers=[
            {"id": "AnswerOct31", "text": "October 31", "probability": 0.02, "userId": SENTINEL},
            {"id": "AnswerNov30", "text": "November 30", "probability": 0.07},
            {"id": "bad id!", "text": "Malformed", "probability": 0.5},
        ],
    )
    del row["probability"]
    row.update(overrides)
    return row


class VenueHttp:
    """Routes venue GETs to synthetic payloads; records calls and headers."""

    def __init__(self, routes):
        self.routes, self.calls, self.store = routes, [], None

    def get_json(self, path, params=None, headers=None):
        if self.store:
            assert not self.store.db.in_transaction, "Network called in a transaction"
        self.calls.append((path, dict(params or {}), dict(headers or {})))
        value = self.routes.get(path)
        if callable(value):
            value = value(params or {})
        if value is None:
            raise HttpStatusError(f"HTTP 404 while reading {SENTINEL}", 404)
        if isinstance(value, BaseException):
            raise value
        return copy.deepcopy(value)


def adjacent_routes():
    return {
        SEARCH: {
            "data": [
                adjacent_row(),
                adjacent_row(T30, question="Will there be more than 30 synthetic calls?"),
                {"market_id": "polymarket:0xabc", "platform": "polymarket", "question": "x"},
                "not-a-row",
            ],
            "meta": {"page": 1},
        },
        f"{SEARCH}/kalshi:{T25}": adjacent_detail(),
        f"{SEARCH}/kalshi:{T30}": adjacent_detail(T30, probability=6.0),
    }


def manifold_routes():
    return {
        "/v0/search-markets": [manifold_binary(), manifold_choice(), {"id": "../bad"}],
        "/v0/market/SynthBin01": manifold_binary(),
        "/v0/market/SynthChoice1": manifold_choice(),
    }


def venue_set(adjacent, manifold):
    return VenueSet(
        {"kalshi": KalshiVenue(AdjacentKalshiSource(adjacent)), "manifold": ManifoldVenue(manifold)}
    )


@pytest.fixture
def venued(tmp_path):
    with Store(tmp_path / "venues.sqlite3") as store:
        gamma, clob, data = fakes()
        adjacent, manifold = VenueHttp(adjacent_routes()), VenueHttp(manifold_routes())
        gamma.store = clob.store = data.store = adjacent.store = manifold.store = store
        w = Workspace(store, PublicClient(gamma, clob, data), venue_set(adjacent, manifold))
        w.follow("market:900001")
        yield w, adjacent, manifold


def count(w, table):
    return w.store.one(f"SELECT count(*) AS n FROM {table}")["n"]


# Transport


def _opener(status, retry_after=None):
    def open_(request, timeout):
        headers = Message()
        if retry_after is not None:
            headers["Retry-After"] = retry_after
        raise HTTPError(request.full_url, status, "synthetic", headers, None)

    return open_


@pytest.mark.parametrize(
    "status,retry_after,expected",
    [(429, "12", 12), (429, "99999", None), (503, "Wed, 21 Oct 2026", None), (404, None, None)],
)
def test_http_status_error_keeps_status_and_bounded_retry_after(status, retry_after, expected):
    client = ReadOnlyHttpClient("https://example.invalid", opener=_opener(status, retry_after))
    with pytest.raises(HttpStatusError) as caught:
        client.get_json("/x")
    assert isinstance(caught.value, HttpReadError)
    assert (caught.value.status, caught.value.retry_after) == (status, expected)


# Kalshi via Adjacent


def test_adjacent_search_keeps_only_kalshi_rows_and_maps_status_filter():
    http = VenueHttp(adjacent_routes())
    kalshi = KalshiVenue(AdjacentKalshiSource(http))
    found = kalshi.search("synthetic transit")
    assert [c.external_id for c in found] == [T25, T30]
    first = found[0]
    assert (first.probability, first.price_kind, first.money_kind) == (0.34, "last_trade", "real")
    assert first.status == "open" and first.close_time == "2026-11-03T14:00:00+00:00"
    assert first.open_interest == 3062.26 and first.url == "https://example.invalid/kalshi/kxsynth"
    path, params, _ = http.calls[0]
    assert path == SEARCH and params["venue"] == "kalshi" and params["scope"] == "all"
    assert params["status"] is None and params["per_page"] == 20
    kalshi.search("synthetic", include_closed=True)
    assert http.calls[-1][1]["status"] == "all"
    assert SENTINEL not in json.dumps([c.model_dump() for c in found])


def test_adjacent_fetch_keeps_verbatim_rules_and_drops_unsafe_values():
    http = VenueHttp(adjacent_routes())
    market, rules, quotes = KalshiVenue(AdjacentKalshiSource(http)).fetch(
        "kalshi:kxsynth-26nov01-t25"
    )
    assert http.calls[0][0] == f"{SEARCH}/kalshi:{T25}"
    assert market.external_id == T25 and market.parent_id == "KXSYNTH-26NOV01"
    assert market.outcomes[0].label == "Above 25" and market.delay_note == DELAY_NOTE
    assert market.data_source == "adjacent" and market.api_url.endswith(f"/kalshi:{T25}")
    assert rules.primary == KALSHI_RULES and rules.primary_sha256 == digest(KALSHI_RULES)
    assert rules.secondary == "Daily counts are summed over the week."
    assert [s.url for s in rules.sources] == ["https://example.invalid/monitor"]
    assert rules.terms_url == "https://example.invalid/terms.pdf"
    (quote,) = quotes
    assert quote.probability == 0.34 and quote.volume_unit == "contracts" and not quote.warnings
    dumped = json.dumps([market.model_dump(), rules.model_dump(), quote.model_dump()])
    assert SENTINEL not in dumped and "javascript:" not in dumped


@pytest.mark.parametrize("value", [None, "abc", True, 150, -1, float("nan"), {"p": 1}])
def test_adjacent_invalid_probability_stays_missing(value):
    routes = adjacent_routes()
    routes[f"{SEARCH}/kalshi:{T25}"]["probability"] = value
    _, _, (quote,) = KalshiVenue(AdjacentKalshiSource(VenueHttp(routes))).fetch(T25)
    assert quote.probability is None and quote.warnings == ["Venue price unavailable"]


def test_adjacent_rejects_a_different_market_and_invalid_ids():
    routes = adjacent_routes()
    routes[f"{SEARCH}/kalshi:{T25}"] = adjacent_detail(T30)
    http = VenueHttp(routes)
    kalshi = KalshiVenue(AdjacentKalshiSource(http))
    with pytest.raises(VenueError, match="Venue market unavailable"):
        kalshi.fetch(T25)
    calls = len(http.calls)
    for bad in ["../etc", "KX SYNTH", "", "kalshi:", "A" * 200]:
        with pytest.raises(VenueError, match="Invalid venue market identifier"):
            kalshi.fetch(bad)
    assert len(http.calls) == calls


# Manifold


def test_manifold_binary_mirror_uses_text_description_only():
    market, rules, (quote,) = ManifoldVenue(VenueHttp(manifold_routes())).fetch("SynthBin01")
    assert market.mirror_hint and market.money_kind == "play" and market.status == "open"
    assert market.market_type == "binary" and market.close_time == "2100-01-01T00:00:00+00:00"
    assert rules.primary == "Resolves YES if the synthetic monitor reports normal traffic."
    assert rules.secondary is None and rules.sources == []
    assert (quote.outcome_key, quote.probability, quote.traders) == ("yes", 0.11, 40)
    assert quote.price_kind == "play_money_probability" and quote.volume_unit == "mana"
    assert quote.upstream_as_of.startswith("2026-")
    dumped = json.dumps([market.model_dump(), rules.model_dump(), quote.model_dump()])
    assert SENTINEL not in dumped


def test_manifold_multiple_choice_answers_and_independence_warning():
    market, _, quotes = ManifoldVenue(VenueHttp(manifold_routes())).fetch("SynthChoice1")
    assert [(o.key, o.label) for o in market.outcomes] == [
        ("AnswerOct31", "October 31"),
        ("AnswerNov30", "November 30"),
    ]
    assert [q.probability for q in quotes] == [0.02, 0.07]
    assert market.market_type == "multiple_choice_independent"
    assert "Malformed answer omitted" in market.warnings
    assert "Answers are independent and need not sum to 1" in market.warnings
    assert SENTINEL not in json.dumps([q.model_dump() for q in quotes])


def test_manifold_unsupported_resolved_and_closed_markets():
    routes = manifold_routes()
    routes["/v0/market/SynthBin01"] = manifold_binary(outcomeType="PSEUDO_NUMERIC", token="CASH")
    routes["/v0/market/SynthChoice1"] = manifold_choice(isResolved=True)
    venue = ManifoldVenue(VenueHttp(routes))
    market, _, quotes = venue.fetch("SynthBin01")
    assert market.outcomes == [] and quotes == [] and market.market_type == "pseudo_numeric"
    assert "Unsupported Manifold market type; no probability collected" in market.warnings
    assert "Not a standard play-money (mana) market" in market.warnings
    assert venue.fetch("SynthChoice1")[0].status == "resolved"
    routes["/v0/market/SynthBin01"] = manifold_binary(closeTime=PAST_MS)
    assert venue.fetch("SynthBin01")[0].status == "closed"


def test_manifold_search_skips_malformed_rows_and_flags_mirrors():
    http = VenueHttp(manifold_routes())
    found = ManifoldVenue(http).search("synthetic traffic", include_closed=True)
    assert [c.external_id for c in found] == ["SynthBin01", "SynthChoice1"]
    assert found[0].mirror_hint and found[0].probability == 0.11
    assert found[1].probability is None and found[1].market_type == "multiple_choice_independent"
    assert http.calls[0][1] == {"term": "synthetic traffic", "filter": "all", "limit": 20}


# Fixed diagnostics


@pytest.mark.parametrize(
    "error,message",
    [
        (HttpStatusError(SENTINEL, 403), "Venue rejected the request (credentials or visibility)"),
        (HttpStatusError(SENTINEL, 404), "Venue market unavailable"),
        (HttpStatusError(SENTINEL, 429, 12), "Venue rate limit reached; retry after 12 seconds"),
        (HttpStatusError(SENTINEL, 429), "Venue rate limit reached; retry later"),
        (HttpStatusError(SENTINEL, 503), "Venue temporarily unavailable"),
        (HttpReadError(SENTINEL), "Venue market unavailable"),
        (TimeoutError(SENTINEL), "Venue market unavailable"),
        ([{"id": SENTINEL}], "Venue market unavailable"),
        ("not json object", "Venue market unavailable"),
    ],
)
def test_venue_errors_are_fixed_and_never_echo_upstream_content(error, message):
    routes = manifold_routes()
    routes["/v0/market/SynthBin01"] = error
    with pytest.raises(VenueError) as caught:
        ManifoldVenue(VenueHttp(routes)).fetch("SynthBin01")
    assert str(caught.value) == message and SENTINEL not in str(caught.value)
    assert caught.value.__cause__ is None


def test_malformed_search_payloads_raise_fixed_messages():
    for venue, path in [
        (lambda h: ManifoldVenue(h), "/v0/search-markets"),
        (lambda h: KalshiVenue(AdjacentKalshiSource(h)), SEARCH),
    ]:
        with pytest.raises(VenueError, match="^Malformed venue response$"):
            venue(VenueHttp({path: {"data": SENTINEL}})).search("x")


# Matching


@pytest.mark.parametrize(
    "text",
    [
        "Will 40 or more ships transit the Strait of Hormuz week of October 26?",
        "US x Iran ceasefire continues through November 30, 2026?",
        "how-many-ships-transit-bab-el-mandeb-strait",
    ],
)
def test_copied_tokenizer_matches_registry_suggest(text):
    assert matching._tokens(text) == registry_suggest._tokens(text)


def test_build_query_prefers_proper_nouns_and_drops_noise():
    question = "Will 40 or more ships transit the Strait of Hormuz between October 26-November 1?"
    assert matching.build_query(question) == "strait hormuz transit"
    assert matching.build_query("US x Iran ceasefire continues through November 30?") == (
        "iran ceasefire continues"
    )
    assert matching.build_query("Will it?", "Synthetic Event title") == "synthetic event title"
    assert matching.build_query("Will 40 be more than 2026?") == ""
    assert matching.fallback_query("strait hormuz transit") == "strait"
    assert matching.fallback_query("strait") is None


def test_rank_uses_words_and_numbers_and_is_stable_under_shuffle():
    def candidate(eid, title, close=None):
        return VenueCandidate(
            venue="kalshi",
            external_id=eid,
            title=title,
            status="open",
            close_time=close,
            money_kind="real",
            price_kind="last_trade",
        )

    candidates = [
        candidate("MAX-OCT26", "Will October 26 be the day with the most transit calls?"),
        candidate("W-T40", "Will there be more than 40 transit calls through Hormuz?"),
        candidate("W-T25", "Will there be more than 25 transit calls through Hormuz?"),
        candidate("B", "Unrelated synthetic market", "2026-11-02T00:00:00+00:00"),
        candidate("A", "Unrelated synthetic market", "2026-11-09T00:00:00+00:00"),
    ]
    reference = "Will 40 or more ships transit the Strait of Hormuz week of October 26?"
    expected = [c.external_id for c in matching.rank(reference, "2026-11-01T00:00:00Z", candidates)]
    assert expected[0] == "W-T40" and expected[-2:] == ["B", "A"]
    for seed in range(5):
        shuffled = candidates[:]
        random.Random(seed).shuffle(shuffled)
        ranked = matching.rank(reference, "2026-11-01T00:00:00Z", shuffled)
        assert [c.external_id for c in ranked] == expected
        assert all(0 <= c.score <= 1 for c in ranked)


# Search, preview and links


def test_venue_search_ranks_generated_query_and_writes_nothing(venued):
    w, adjacent, _ = venued
    before = w.db.total_changes
    result = dispatch(w, Request(operation="venue_search", market="900001", venue="kalshi"))
    assert w.db.total_changes == before
    # Question plus the stored event title ("Synthetic weekly distribution").
    generated = "synthetic distribution question"
    assert result["configured"] and result["query"] == generated
    assert {c["external_id"] for c in result["candidates"]} == {T25, T30}
    assert adjacent.calls[-1][1]["search"] == generated
    override = dispatch(
        w,
        Request(operation="venue_search", market="900001", venue="kalshi", reference=" calls "),
    )
    assert override["query"] == "calls" and adjacent.calls[-1][1]["search"] == "calls"


def test_venue_search_retries_one_term_when_generated_query_finds_nothing(venued):
    w, adjacent, _ = venued
    adjacent.routes[SEARCH] = lambda p: (
        {"data": [adjacent_row()]} if p["search"] == "synthetic" else {"data": []}
    )
    result = links.search(w, "900001", "kalshi")
    assert result["query"] == "synthetic" and len(result["candidates"]) == 1
    searched = [c[1]["search"] for c in adjacent.calls]
    assert searched == ["synthetic distribution question", "synthetic"]
    adjacent.calls.clear()
    assert links.search(w, "900001", "kalshi", "explicit terms")["candidates"] == []
    assert len(adjacent.calls) == 1


def test_venue_preview_reads_without_writing(venued):
    w, _, _ = venued
    before = w.db.total_changes
    result = dispatch(w, Request(operation="venue_preview", venue="kalshi", external_id=T25))
    assert w.db.total_changes == before
    assert result["market"]["external_id"] == T25 and result["rules"]["primary"] == KALSHI_RULES
    assert SENTINEL not in json.dumps(result)


def test_link_records_rules_observation_link_and_history(venued):
    w, _, _ = venued
    result = dispatch(
        w,
        Request(
            operation="venue_link",
            market="900001",
            venue="kalshi",
            external_id=T25,
            relation="same",
            orientation="same",
            text="  Same monitor, same week.  ",
        ),
    )
    assert result == {"link_id": 1}
    (link,) = links.links(w, "900001")
    assert (link.outcome_id, link.external_outcome, link.note) == (
        "900001:0",
        "yes",
        "Same monitor, same week.",
    )
    assert link.linked_rules_version_id == 1
    assert count(w, "venue_rules_versions") == 1 and count(w, "venue_observations") == 1
    history = w.store.all("SELECT action,detail FROM workspace_history WHERE action='venue_link'")
    assert history == [{"action": "venue_link", "detail": f"kalshi:{T25}:yes (same, same)"}]
    assert SENTINEL not in w.store.path.read_bytes().decode("utf-8", errors="replace")


def test_link_rejections_write_nothing(venued):
    w, adjacent, manifold = venued
    links.link(w, "900001", "kalshi", T25, relation="same", orientation="same")
    before, calls = w.db.total_changes, len(adjacent.calls)
    with pytest.raises(VenueError, match="already linked"):
        links.link(w, "900001", "kalshi", T25, relation="near", orientation="same")
    with pytest.raises(VenueError, match="already linked"):
        links.link(
            w, "900001", "kalshi", T25, relation="near", orientation="same", external_outcome="yes"
        )
    assert w.db.total_changes == before
    calls = len(adjacent.calls)
    cases = [
        (dict(venue_name="kalshi", external_id=T25, outcome_id="900002:0"), "does not belong"),
        (dict(venue_name="kalshi", external_id="bad id"), "Invalid venue market identifier"),
        (dict(venue_name="metaculus", external_id="1"), "Unknown venue"),
        (dict(venue_name="kalshi", external_id=T30, note="x" * 4001), "too long"),
    ]
    for kwargs, message in cases:
        with pytest.raises(VenueError, match=message):
            links.link(w, "900001", relation="same", orientation="same", **kwargs)
    with pytest.raises(VenueError, match="Invalid venue relation"):
        links.link(w, "900001", "kalshi", T30, relation="equal", orientation="same")
    assert w.db.total_changes == before and len(adjacent.calls) == calls
    adjacent.routes[f"{SEARCH}/kalshi:{T30}"] = HttpStatusError(SENTINEL, 503)
    with pytest.raises(VenueError, match="Venue temporarily unavailable"):
        links.link(w, "900001", "kalshi", T30, relation="near", orientation="same")
    with pytest.raises(VenueError, match="Choose the venue outcome"):
        links.link(w, "900001", "manifold", "SynthChoice1", relation="related", orientation="same")
    with pytest.raises(VenueError, match="External outcome not found"):
        links.link(
            w,
            "900001",
            "manifold",
            "SynthChoice1",
            relation="related",
            orientation="same",
            external_outcome="AnswerDec31",
        )
    assert w.db.total_changes == before


def test_unlink_relink_and_storage_triggers(venued):
    w, _, _ = venued
    first = links.link(w, "900001", "kalshi", T25, relation="near", orientation="same")
    links.unlink(w, "900001", first)
    assert links.links(w, "900001") == []
    with pytest.raises(VenueError, match="Unknown or removed venue link"):
        links.unlink(w, "900001", first)
    second = links.link(w, "900001", "kalshi", T25, relation="same", orientation="same")
    assert second == first + 1
    actions = [r["action"] for r in w.store.all("SELECT action FROM workspace_history")]
    assert actions[-3:] == ["venue_link", "venue_unlink", "venue_link"]
    for sql in [
        "DELETE FROM venue_links",
        "UPDATE venue_links SET relation='same' WHERE link_id=1",
        f"UPDATE venue_links SET removed_at='{AT}' WHERE link_id=1",
        "UPDATE venue_links SET note='edited' WHERE link_id=2",
        "UPDATE venue_links SET removed_at=NULL WHERE link_id=1",
        "UPDATE venue_observations SET retrieved_at=retrieved_at",
        "DELETE FROM venue_observations",
        "UPDATE venue_rules_versions SET data=data",
    ]:
        with pytest.raises(sqlite3.IntegrityError):
            w.db.execute(sql)


def test_multiple_choice_link_requires_and_keeps_the_answer(venued):
    w, _, _ = venued
    links.link(
        w,
        "900001",
        "manifold",
        "SynthChoice1",
        relation="related",
        orientation="same",
        external_outcome="AnswerNov30",
    )
    (comparison,) = links.compare(w, "900001")["comparisons"]
    assert comparison["quote"]["outcome_key"] == "AnswerNov30"
    assert comparison["effective_probability"] == 0.07
    assert comparison["market"]["money_kind"] == "play"


# Cached comparisons


def test_compare_serves_cache_within_ttl_without_network_or_writes(venued):
    w, adjacent, _ = venued
    links.link(w, "900001", "kalshi", T25, relation="same", orientation="same")
    before, calls = w.db.total_changes, len(adjacent.calls)
    result = dispatch(w, Request(operation="venues", market="900001"))
    assert w.db.total_changes == before and len(adjacent.calls) == calls
    (c,) = result["comparisons"]
    assert result["configured"] == {"kalshi": True, "manifold": True}
    assert (c["effective_probability"], c["polymarket_probability"]) == (0.34, 0.3)
    assert c["polymarket_price_kind"] == "midpoint" and c["gap_pp"] == 4.0
    assert c["derivation"] == "direct" and c["warnings"] == []
    assert c["rules"]["primary"] == KALSHI_RULES and not c["rules_changed_since_link"]


def test_compare_refetches_expired_refetched_and_future_dated_observations(venued):
    w, adjacent, _ = venued
    links.link(w, "900001", "kalshi", T25, relation="same", orientation="same")
    links.link(
        w, "900001", "kalshi", T25, relation="same", orientation="inverted", outcome_id="900001:1"
    )
    calls = len(adjacent.calls)
    links.compare(w, "900001", refetch=True)
    assert len(adjacent.calls) == calls + 1  # Two links, one shared external market.
    assert count(w, "venue_observations") == 3
    w.venues.get("kalshi").ttl = 0
    links.compare(w, "900001")
    assert len(adjacent.calls) == calls + 2
    w.venues.get("kalshi").ttl = 900
    w.db.execute(
        "INSERT INTO venue_observations(venue,external_id,data_source,venue_rules_version_id,"
        "retrieved_at,market,quotes) SELECT venue,external_id,data_source,venue_rules_version_id,"
        "'2999-01-01T00:00:00+00:00',market,quotes FROM venue_observations "
        "ORDER BY observation_id DESC LIMIT 1"
    )
    links.compare(w, "900001")
    assert len(adjacent.calls) == calls + 3  # A future timestamp counts as expired.


def test_failed_refresh_serves_cache_with_fixed_warning_and_no_writes(venued):
    w, adjacent, _ = venued
    links.link(w, "900001", "kalshi", T25, relation="same", orientation="same")
    retrieved = w.store.one("SELECT retrieved_at FROM venue_observations")["retrieved_at"]
    adjacent.routes[f"{SEARCH}/kalshi:{T25}"] = HttpReadError(SENTINEL)
    before = w.db.total_changes
    (c,) = links.compare(w, "900001", refetch=True)["comparisons"]
    assert w.db.total_changes == before
    assert c["effective_probability"] == 0.34
    assert c["warnings"] == [
        f"Venue refresh failed (Venue market unavailable); showing data retrieved at {retrieved}"
    ]
    assert SENTINEL not in json.dumps(c)


def test_rules_change_creates_version_and_flags_link(venued):
    w, adjacent, _ = venued
    links.link(w, "900001", "kalshi", T25, relation="same", orientation="same")
    adjacent.routes[f"{SEARCH}/kalshi:{T25}"]["rules_primary"] = KALSHI_RULES + "Revised.\n"
    (c,) = links.compare(w, "900001", refetch=True)["comparisons"]
    assert c["rules_changed_since_link"] and c["rules_version_id"] == 2
    assert c["rules"]["primary"].endswith("Revised.\n")
    links.compare(w, "900001", refetch=True)
    assert count(w, "venue_rules_versions") == 2  # Identical rules deduplicate.


def test_gap_only_for_same_relation_and_inverted_wording(venued):
    w, _, _ = venued
    links.link(w, "900001", "kalshi", T25, relation="same", orientation="inverted")
    links.link(w, "900001", "kalshi", T30, relation="near", orientation="same")
    links.link(w, "900001", "manifold", "SynthBin01", relation="mirror", orientation="same")
    inverted, near, mirror = links.compare(w, "900001")["comparisons"]
    assert inverted["effective_probability"] == 0.66 and inverted["derivation"] == "inverted"
    assert inverted["gap_pp"] == 36.0
    assert near["effective_probability"] == 0.06 and near["gap_pp"] is None
    assert mirror["gap_pp"] is None and mirror["quote"]["price_kind"] == "play_money_probability"


def test_missing_polymarket_price_gives_no_gap(tmp_path):
    with Store(tmp_path / "noprice.sqlite3") as store:
        gamma, clob, data = fakes()
        clob.fail.update({"/book", "/midpoint", "/last-trade-price"})
        venues = venue_set(VenueHttp(adjacent_routes()), VenueHttp(manifold_routes()))
        w = Workspace(store, PublicClient(gamma, clob, data), venues)
        w.follow("event:synthetic-week")
        links.link(
            w, "900003", "kalshi", T25, relation="same", orientation="same", outcome_id="900003:1"
        )
        (c,) = links.compare(w, "900003")["comparisons"]
        assert c["polymarket_probability"] is None and c["gap_pp"] is None
        assert "Polymarket price unavailable; refresh public data" in c["warnings"]
        links.link(w, "900001", "kalshi", T25, relation="same", orientation="same")
        (fallback,) = links.compare(w, "900001")["comparisons"]
        assert fallback["polymarket_price_kind"] == "displayed_price"
        assert fallback["polymarket_probability"] == 0.3


def test_unconfigured_venue_serves_cache_and_reports_status(venued):
    w, _, _ = venued
    links.link(w, "900001", "kalshi", T25, relation="same", orientation="same")
    w.venues.get("kalshi").configured = lambda: False
    result = links.compare(w, "900001", refetch=True)
    assert result["configured"]["kalshi"] is False
    assert result["comparisons"][0]["warnings"] == ["Kalshi is not configured; showing cached data"]
    assert links.search(w, "900001", "kalshi")["candidates"] == []
    with pytest.raises(VenueError, match="Kalshi is not configured"):
        links.link(w, "900001", "kalshi", T30, relation="near", orientation="same")


def test_list_includes_cached_summaries_without_network(venued):
    w, adjacent, _ = venued
    links.link(w, "900001", "kalshi", T25, relation="same", orientation="same")
    calls, before = len(adjacent.calls), w.db.total_changes
    # The synthetic markets ended in November 2026; ask for ended markets too.
    result = dispatch(w, Request(operation="list", include_closed=True))
    assert len(adjacent.calls) == calls and w.db.total_changes == before
    (summary,) = result["venues"]["900001"]
    assert summary["venue"] == "kalshi" and summary["gap_pp"] == 4.0
    assert summary["money_kind"] == "real" and summary["price_kind"] == "last_trade"


def test_venue_links_never_change_the_v1_packet(venued):
    w, _, _ = venued
    before = freeze(w, market="900001", generated_at=AT)
    links.link(w, "900001", "kalshi", T25, relation="same", orientation="same")
    after = freeze(w, market="900001", generated_at=AT)
    assert after.packet_id == before.packet_id
    assert all("KXSYNTH" not in text for text in render(after).values())


# Request boundary, CLI and storage


@pytest.mark.parametrize(
    "payload",
    [
        {"operation": "venue_search", "market": "900001", "venue": "metaculus"},
        {"operation": "venue_search", "market": "900001", "venue": "polymarket"},
        {"operation": "venue_link", "market": "900001", "relation": "equal"},
        {"operation": "venue_link", "market": "900001", "orientation": "upside_down"},
        {"operation": "venue_unlink", "market": "900001", "link_id": 0},
        {"operation": "venue_preview", "venue": "kalshi", "external_id": "../etc/passwd"},
        {"operation": "venue_preview", "venue": "kalshi", "external_id": "A" * 201},
        {"operation": "venues", "market": "900001", "token": SENTINEL},
    ],
)
def test_request_rejects_unsupported_venue_fields(payload):
    with pytest.raises(ValidationError):
        Request.model_validate(payload)


def test_cli_venue_commands(venued, monkeypatch, capsys):
    w, adjacent, manifold = venued
    monkeypatch.setenv("POLYBERG_RESEARCH_DB", str(w.store.path))
    monkeypatch.setattr(workspace_module, "PublicClient", lambda: PublicClient(*fakes()))
    monkeypatch.setattr(workspace_module, "default_venues", lambda: venue_set(adjacent, manifold))

    def run(*args):
        assert main(["research", *args]) == 0
        return json.loads(capsys.readouterr().out)

    assert run("venue-search", "900001", "--venue", "manifold", "--query", "traffic")["query"] == (
        "traffic"
    )
    assert run("venue-preview", "--venue", "kalshi", T25)["market"]["external_id"] == T25
    link_args = ["venue-link", "900001", "--venue", "kalshi", "--external-id", T25]
    assert run(*link_args, "--relation", "same", "--note", "CLI link") == {"link_id": 1}
    assert run("venues", "900001")["comparisons"][0]["link"]["note"] == "CLI link"
    assert run("venue-unlink", "900001", "1") == {"ok": True}
    assert run("venues", "900001", "--refetch")["comparisons"] == []
    adjacent.routes[f"{SEARCH}/kalshi:{T30}"] = HttpReadError(SENTINEL)
    assert main(["research", *link_args[:-1], T30, "--relation", "near"]) == 1
    err = capsys.readouterr().err
    assert "Venue market unavailable" in err and SENTINEL not in err


def test_version_two_database_upgrades_to_three_and_reopens_without_writes(tmp_path, monkeypatch):
    path = tmp_path / "v2.sqlite3"
    with monkeypatch.context() as patch:
        patch.setattr(storage, "MIGRATIONS", storage.MIGRATIONS[:2])
        Store(path).close()
    with Store(path) as store:
        assert store.db.execute("PRAGMA user_version").fetchone()[0] == storage.MIGRATIONS[-1][0]
        names = {r["name"] for r in store.all("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"venue_links", "venue_observations", "venue_rules_versions"} <= names
    before = path.stat().st_mtime_ns
    with Store(path):
        assert path.stat().st_mtime_ns == before


def test_failed_third_migration_rolls_back_to_version_two(tmp_path, monkeypatch):
    path = tmp_path / "broken3.sqlite3"
    first = storage.MIGRATIONS[:2]
    with monkeypatch.context() as patch:
        patch.setattr(storage, "MIGRATIONS", first)
        Store(path).close()
    monkeypatch.setattr(
        storage, "MIGRATIONS", [*first, (3, "CREATE TABLE probe(id INTEGER); BROKEN;")]
    )
    with pytest.raises(sqlite3.OperationalError):
        Store(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
        assert conn.execute("SELECT name FROM sqlite_master WHERE name='probe'").fetchone() is None
