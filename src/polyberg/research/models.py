"""Allowlisted research contract. Unknown fields fail at every object boundary."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, localcontext
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_serializer,
    model_validator,
)

Status = Literal["discovered", "screening", "researching", "monitoring", "rejected", "archived"]
Category = Literal[
    "observation",
    "evidence_summary",
    "question",
    "catalyst",
    "hypothesis",
    "scenario",
    "contradiction",
    "model_interpretation",
]
RelationKind = Literal[
    "related",
    "same_topic",
    "correlated",
    "mutually_exclusive",
    "exhaustive",
    "complementary",
    "overlapping",
    "alternative_deadline",
    "same_measurement",
    "implication",
    "causal",
    "prerequisite",
]
SYMMETRIC = {
    "related",
    "same_topic",
    "correlated",
    "mutually_exclusive",
    "exhaustive",
    "complementary",
    "overlapping",
    "alternative_deadline",
    "same_measurement",
}
# Each relationship kind has a fixed class (docs/RESEARCH_ARCHITECTURE.md). Only a verified
# deterministic relationship between Yes/No markets becomes a scenario constraint.
RelationshipClass = Literal["deterministic", "probabilistic", "hypothesis", "context"]
RELATIONSHIP_CLASSES: dict[str, RelationshipClass] = {
    "mutually_exclusive": "deterministic",
    "exhaustive": "deterministic",
    "implication": "deterministic",
    "correlated": "probabilistic",
    "same_measurement": "probabilistic",
    "overlapping": "probabilistic",
    "complementary": "probabilistic",
    "causal": "hypothesis",
    "prerequisite": "hypothesis",
    "related": "context",
    "same_topic": "context",
    "alternative_deadline": "context",
}
AnnotationKind = Literal[
    "conditions",
    "oracle",
    "resolution_source",
    "fallback",
    "ambiguity",
    "dispute",
    "measurement_period",
    "resolution_deadline",
]


def utcnow() -> str:
    return datetime.now(UTC).isoformat()


def canonical(value: BaseModel | dict | list) -> str:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Outcome(StrictModel):
    outcome_id: str
    index: int
    label: str
    token_id: str | None = None
    position_id: str | None = None
    asset_id: str | None = None


class Identification(StrictModel):
    market_id: str
    event_id: str | None = None
    slug: str | None = None
    question: str
    condition_id: str | None = None
    question_id: str | None = None
    protocol: str | None = None
    lifecycle: Literal["active", "closed", "archived", "inactive", "unknown"] = "unknown"
    trading_start: str | None = None
    trading_end: str | None = None
    page_url: str | None = None
    api_url: str
    outcomes: list[Outcome] = Field(default_factory=list)


ENDED_LIFECYCLES = frozenset({"closed", "archived", "inactive"})
# Gamma end dates are often placeholders: the BoC December 2026 market ends at 00:00 UTC on
# the day of a 14:45 UTC announcement. A stored "active" market counts as ended by date only
# once its end is this far past, so a market is never hidden on announcement day.
ENDED_GRACE = timedelta(hours=36)


def _instant(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def is_ended(identification: Identification, now: datetime) -> bool:
    """Whether a market is no longer open: closed, archived or inactive on Polymarket, or
    stored as ``active`` although its trading end passed more than ``ENDED_GRACE`` ago (a row
    not refreshed since it closed). The date rule never applies to an ``unknown`` lifecycle,
    and a missing or unreadable end date never ends a market."""
    if identification.lifecycle in ENDED_LIFECYCLES:
        return True
    if identification.lifecycle != "active":
        return False
    end = _instant(identification.trading_end)
    # Subtract from now rather than add to the end: a far-future end would overflow datetime.
    return end is not None and now - end > ENDED_GRACE


class Event(StrictModel):
    event_id: str
    slug: str | None = None
    title: str
    description: str | None = None
    page_url: str | None = None
    api_url: str
    retrieved_at: str | None = None
    expected_market_ids: list[str] = Field(default_factory=list)
    contracts: list[Identification] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class Quote(StrictModel):
    outcome_id: str
    displayed_price: float | None = Field(default=None, ge=0, le=1)
    displayed_at: str | None = None
    best_bid: float | None = Field(default=None, ge=0, le=1)
    best_ask: float | None = Field(default=None, ge=0, le=1)
    midpoint: float | None = Field(default=None, ge=0, le=1)
    last_trade: float | None = Field(default=None, ge=0, le=1)
    book_retrieved_at: str | None = None
    midpoint_retrieved_at: str | None = None
    last_trade_retrieved_at: str | None = None
    book_timestamp: str | None = None
    source_urls: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class RulesInput(StrictModel):
    text: str
    text_sha256: str
    api_url: str
    page_url: str | None = None
    resolution_source: str | None = None
    resolution_status: str | None = None

    @model_validator(mode="after")
    def check_hash(self):
        if self.text_sha256 != digest(self.text):
            raise ValueError("Rules text hash does not match verbatim text")
        return self


class Annotation(StrictModel):
    annotation_id: int
    kind: AnnotationKind
    text: str
    source_url: str
    created_at: str
    rules_version_id: int
    needs_review: bool = False


class RulesVersion(RulesInput):
    rules_version_id: int
    first_retrieved_at: str
    observations: list[str] = Field(default_factory=list)
    annotations: list[Annotation] = Field(default_factory=list)


class Snapshot(StrictModel):
    snapshot_id: int
    retrieved_at: str
    rules_version_id: int | None = None
    quotes: list[Quote]
    warnings: list[str] = Field(default_factory=list)


class Source(StrictModel):
    url: str
    title: str = ""
    published_at: str | None = None
    observed_at: str | None = None

    @field_validator("published_at", "observed_at")
    @classmethod
    def timestamp(cls, value: str | None) -> str | None:
        if value is not None:
            at = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if at.tzinfo is None:
                raise ValueError("Source timestamps require timezone offsets")
        return value

    @field_validator("url")
    @classmethod
    def http_url(cls, value: str) -> str:
        from urllib.parse import urlsplit

        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("Source requires an http(s) URL")
        return value


class Entry(StrictModel):
    entry_id: int
    category: Category
    text: str
    created_at: str
    verified_at: str | None = None
    sources: list[Source] = Field(default_factory=list)


class Relationship(StrictModel):
    relationship_id: int
    from_market: str
    to_market: str
    kind: RelationKind
    explanation: str
    source_url: str | None = None
    created_at: str


# Implications derived from measurement specs (M04) are owned by the deriver, which records it
# in relationships.derivation as "<rule>:<from_spec_id>,<to_spec_id>". Ownership never comes from
# the explanation text, which a user may write freely.


def parse_derived(derivation: str | None) -> tuple[str, list[int]] | None:
    """(rule, spec IDs) of a relationships.derivation value, else None."""
    if not derivation:
        return None
    rule, _, ids = derivation.partition(":")
    return rule, [int(i) for i in ids.split(",")]


class RelationshipDetail(Relationship):
    """A relationship as research responses show it. Never part of research packet v1."""

    verified_at: str | None = None
    relationship_class: RelationshipClass
    role: Literal["constraint", "context"]
    derived_rule: str | None = None  # set on implications derived from measurement specs
    derived_specs: list[int] = Field(default_factory=list)


class ResearchMarket(StrictModel):
    identification: Identification
    status: Status
    followed: bool
    tags: list[str]
    projects: list[str]
    snapshot: Snapshot | None = None
    rules: RulesVersion | None = None
    entries: list[Entry]
    relationships: list[Relationship]
    annotations_for_review: list[Annotation] = Field(default_factory=list)
    last_attempt_at: str | None = None
    last_success_at: str | None = None
    warnings: list[str] = Field(default_factory=list)


class ResearchPacket(StrictModel):
    schema_version: Literal["polyberg_research_packet_v1"] = "polyberg_research_packet_v1"
    generated_at: str
    max_age_hours: float = Field(gt=0)
    selection: str
    events: list[Event]
    markets: list[ResearchMarket]
    warnings: list[str]

    @field_validator("generated_at")
    @classmethod
    def generation_timestamp(cls, value: str) -> str:
        if datetime.fromisoformat(value.replace("Z", "+00:00")).tzinfo is None:
            raise ValueError("Packet generation timestamp requires a timezone")
        return value


class FrozenPacket(StrictModel):
    packet_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    snapshot_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    packet: ResearchPacket | ResearchPacketV2 | ResearchPacketV3 = Field(
        discriminator="schema_version"
    )

    @model_validator(mode="after")
    def snapshot_identity(self):
        if (
            self.packet_id != self.snapshot_sha256
            or digest(canonical(self.packet)) != self.packet_id
        ):
            raise ValueError("Frozen packet identity does not match the canonical snapshot")
        return self


class MarketActivity(StrictModel):
    """Public trading activity stored beside snapshots and included in packet v3."""

    retrieved_at: str
    volume_total: float | None = Field(default=None, ge=0)
    volume_24h: float | None = Field(default=None, ge=0)
    volume_1w: float | None = Field(default=None, ge=0)
    liquidity: float | None = Field(default=None, ge=0)
    price_change_1d: float | None = Field(default=None, ge=-1, le=1)
    price_change_1w: float | None = Field(default=None, ge=-1, le=1)
    spread: float | None = Field(default=None, ge=0, le=1)
    open_interest: float | None = Field(default=None, ge=0)
    open_interest_retrieved_at: str | None = None
    source_urls: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class DepthLevel(StrictModel):
    """Keep exact provider spelling, including trailing zeros."""

    price: str = Field(pattern=r"^[0-9]*[.]?[0-9]+$")
    size: str = Field(pattern=r"^[0-9]*[.]?[0-9]+$")

    @model_validator(mode="after")
    def valid_level(self):
        if Decimal(self.price) > 1 or Decimal(self.size) <= 0:
            raise ValueError("Invalid depth level")
        return self


class BookDepth(StrictModel):
    asset_id: str
    retrieved_at: str
    source_url: str
    book_timestamp: str | None
    book_hash: str | None
    tick_size: str | None
    bids: list[DepthLevel]
    asks: list[DepthLevel]
    warnings: list[str]

    @property
    def best_bid(self) -> Decimal | None:
        return Decimal(self.bids[0].price) if self.bids else None

    @property
    def best_ask(self) -> Decimal | None:
        return Decimal(self.asks[0].price) if self.asks else None

    @property
    def spread(self) -> Decimal | None:
        if self.bids and self.asks:
            with localcontext(prec=self._precision()):
                return self.best_ask - self.best_bid
        return None

    @property
    def book_midpoint(self) -> Decimal | None:
        if self.bids and self.asks:
            with localcontext(prec=self._precision()):
                return (self.best_bid + self.best_ask) / 2
        return None

    def _precision(self) -> int:
        # Fixed-point prices in [0, 1], with room for a carry and a half tick.
        return max(len(self.bids[0].price), len(self.asks[0].price)) + 2


class SnapshotDepth(StrictModel):
    snapshot_id: int
    identification: Identification
    books: dict[str, BookDepth | None]


class CollectedMarket(StrictModel):
    identification: Identification
    retrieved_at: str
    quotes: list[Quote]
    rules: RulesInput | None
    activity: MarketActivity | None = None
    warnings: list[str] = Field(default_factory=list)
    books: dict[str, BookDepth] = Field(default_factory=dict)

    @model_serializer(mode="wrap")
    def collected_fields(self, handler):
        result = handler(self)
        if not self.books:  # Preserve the discovery-only search and inspect responses.
            result.pop("books", None)
        return result

    @model_validator(mode="after")
    def book_identity(self):
        assets = {o.outcome_id: o.asset_id for o in self.identification.outcomes}
        quotes = {q.outcome_id: q for q in self.quotes}
        for key, book in self.books.items():
            quote = quotes.get(key)
            if (
                assets.get(key) != book.asset_id
                or quote is None
                or quote.book_retrieved_at != book.retrieved_at
                or quote.book_timestamp != book.book_timestamp
                or book.source_url not in quote.source_urls
            ):
                raise ValueError("Depth does not match the collected outcome quote")
        return self


class EventFlags(StrictModel):
    """Gamma's negRisk / negRiskAugmented for a fully retrieved event; None when not reported."""

    event_id: str
    neg_risk: bool | None = None
    neg_risk_augmented: bool | None = None


class Discovery(StrictModel):
    events: list[Event] = Field(default_factory=list)
    markets: list[CollectedMarket] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    # Stored as events-table columns, never inside the Event JSON that packet v1 renders.
    event_flags: list[EventFlags] = Field(default_factory=list)


# Viewer models below are returned beside, never inside, the research packet contract.
HistorySpan = Literal["1d", "1w", "1m", "max"]


class PricePoint(StrictModel):
    t: int = Field(ge=0)
    p: float = Field(ge=0, le=1)
    r: int = Field(ge=0)


class PriceSeries(StrictModel):
    outcome_id: str
    label: str
    asset_id: str | None = None
    span: HistorySpan
    source_url: str | None = None
    retrieved_at: str | None = None
    points: list[PricePoint] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class PriceHistory(StrictModel):
    market_id: str
    span: HistorySpan
    series: list[PriceSeries]


class BookLevel(StrictModel):
    price: float = Field(ge=0, le=1)
    size: float = Field(ge=0)
    cumulative: float = Field(ge=0)


class OutcomeBook(StrictModel):
    outcome_id: str
    label: str
    asset_id: str | None = None
    bids: list[BookLevel] = Field(default_factory=list)
    asks: list[BookLevel] = Field(default_factory=list)
    bid_levels: int = 0
    ask_levels: int = 0
    best_bid: float | None = Field(default=None, ge=0, le=1)
    best_ask: float | None = Field(default=None, ge=0, le=1)
    spread: float | None = Field(default=None, ge=-1, le=1)
    book_midpoint: float | None = Field(default=None, ge=0, le=1)
    tick_size: float | None = Field(default=None, ge=0)
    min_order_size: float | None = Field(default=None, ge=0)
    book_timestamp: str | None = None
    retrieved_at: str | None = None
    source_url: str | None = None
    warnings: list[str] = Field(default_factory=list)


class MarketBook(StrictModel):
    market_id: str
    outcomes: list[OutcomeBook]


class FeeSchedule(StrictModel):
    """A market's taker fee as Gamma reports it (docs.polymarket.com/trading/fees).

    fee = shares × rate × (p × (1 − p)) ** exponent, in USDC, charged to takers only.
    """

    market_id: str
    fees_enabled: bool | None = None
    rate: float | None = Field(default=None, ge=0, le=1)
    exponent: float | None = Field(default=None, ge=0)
    taker_only: bool | None = None
    source_url: str
    retrieved_at: str
    warnings: list[str] = Field(default_factory=list)


# Other venues. Information only: Polymarket remains the sole trading venue. These models
# are viewer data and never enter `polyberg_research_packet_v1`.
VenueName = Literal["kalshi", "manifold"]
VenueRelation = Literal["same", "near", "related", "mirror"]
Orientation = Literal["same", "inverted"]
MoneyKind = Literal["real", "play", "forecast"]
PriceKind = Literal["last_trade", "midpoint", "play_money_probability", "community_forecast"]
ExternalStatus = Literal["open", "closed", "resolved", "unknown"]
PolymarketPriceKind = Literal["midpoint", "displayed_price", "last_trade"]


def _http_url(value: str) -> str:
    from urllib.parse import urlsplit

    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Venue URLs must be http(s)")
    return value


class ExternalSource(StrictModel):
    name: str
    url: str

    _url = field_validator("url")(_http_url)


class ExternalRules(StrictModel):
    """Verbatim resolution text as the venue words it; nothing is inferred or rewritten."""

    primary: str
    primary_sha256: str
    secondary: str | None = None
    secondary_sha256: str | None = None
    sources: list[ExternalSource] = Field(default_factory=list)
    terms_url: str | None = None

    @model_validator(mode="after")
    def check_hashes(self):
        if self.primary_sha256 != digest(self.primary):
            raise ValueError("Venue rules hash does not match verbatim text")
        if (self.secondary is None) != (self.secondary_sha256 is None) or (
            self.secondary is not None and self.secondary_sha256 != digest(self.secondary)
        ):
            raise ValueError("Venue secondary rules hash does not match verbatim text")
        if self.terms_url is not None:
            _http_url(self.terms_url)
        return self


class ExternalOutcome(StrictModel):
    key: str
    label: str


class ExternalQuote(StrictModel):
    outcome_key: str
    probability: float | None = Field(default=None, ge=0, le=1)
    price_kind: PriceKind
    best_bid: float | None = Field(default=None, ge=0, le=1)
    best_ask: float | None = Field(default=None, ge=0, le=1)
    volume: float | None = Field(default=None, ge=0)
    volume_unit: str | None = None
    volume_24h: float | None = Field(default=None, ge=0)
    open_interest: float | None = Field(default=None, ge=0)
    open_interest_unit: str | None = None
    traders: int | None = Field(default=None, ge=0)
    forecasters: int | None = Field(default=None, ge=0)
    upstream_as_of: str | None = None
    warnings: list[str] = Field(default_factory=list)


class ExternalMarket(StrictModel):
    venue: VenueName
    external_id: str
    parent_id: str | None = None
    title: str
    url: str | None = None
    api_url: str
    status: ExternalStatus
    close_time: str | None = None
    market_type: str | None = None
    money_kind: MoneyKind
    data_source: str
    delay_note: str | None = None
    mirror_hint: bool = False
    outcomes: list[ExternalOutcome]
    warnings: list[str] = Field(default_factory=list)

    @field_validator("url", "api_url")
    @classmethod
    def http_urls(cls, value: str | None) -> str | None:
        return None if value is None else _http_url(value)


class VenueObservation(StrictModel):
    market: ExternalMarket
    rules: ExternalRules | None = None
    quotes: list[ExternalQuote] = Field(default_factory=list)
    retrieved_at: str


class VenueCandidate(StrictModel):
    venue: VenueName
    external_id: str
    parent_id: str | None = None
    title: str
    url: str | None = None
    status: ExternalStatus
    close_time: str | None = None
    market_type: str | None = None
    money_kind: MoneyKind
    probability: float | None = Field(default=None, ge=0, le=1)
    price_kind: PriceKind
    traders: int | None = Field(default=None, ge=0)
    open_interest: float | None = Field(default=None, ge=0)
    mirror_hint: bool = False
    score: float = Field(default=0, ge=0, le=1)


class VenueLink(StrictModel):
    link_id: int
    market_id: str
    outcome_id: str
    venue: VenueName
    external_id: str
    external_outcome: str
    relation: VenueRelation
    orientation: Orientation
    note: str
    linked_rules_version_id: int | None = None
    created_at: str


class VenueComparison(StrictModel):
    """One user-confirmed link with the latest cached venue observation beside Polymarket."""

    link: VenueLink
    market: ExternalMarket | None = None
    rules: ExternalRules | None = None
    rules_version_id: int | None = None
    rules_changed_since_link: bool = False
    quote: ExternalQuote | None = None
    effective_probability: float | None = Field(default=None, ge=0, le=1)
    derivation: Literal["direct", "inverted"]
    polymarket_probability: float | None = Field(default=None, ge=0, le=1)
    polymarket_price_kind: PolymarketPriceKind | None = None
    polymarket_as_of: str | None = None
    gap_pp: float | None = None
    retrieved_at: str | None = None
    warnings: list[str] = Field(default_factory=list)


class VenueSummary(StrictModel):
    link_id: int
    venue: VenueName
    relation: VenueRelation
    title: str | None = None
    money_kind: MoneyKind | None = None
    price_kind: PriceKind | None = None
    effective_probability: float | None = Field(default=None, ge=0, le=1)
    gap_pp: float | None = None
    retrieved_at: str | None = None


# --- Research packet v2 (M05): the relationship context of the selected markets -----------
# Everything here is read from stored records at freeze time. Constraints are computed from
# verified deterministic relationships; every other relationship is context, never a number.

PACKET_V2 = "polyberg_research_packet_v2"


class ContextConstraint(StrictModel):
    kind: str
    members: list[str]
    provenance: str


class ContextRelationshipItem(StrictModel):
    relationship_id: int
    from_market: str
    to_market: str
    kind: RelationKind
    relationship_class: RelationshipClass
    verified: bool
    explanation: str
    source_url: str | None = None
    reason: str  # why it does not constrain


class ContextRelationships(StrictModel):
    """Relationships that do not constrain, by class. ``deterministic`` holds only those that
    are unverified or involve a market that is not Yes/No."""

    deterministic: list[ContextRelationshipItem]
    probabilistic: list[ContextRelationshipItem]
    hypothesis: list[ContextRelationshipItem]
    context: list[ContextRelationshipItem]


class ContextSpec(StrictModel):
    market_id: str
    spec_id: int
    observable_key: str
    aggregation: str
    window_start: str | None = None
    window_end: str
    rolling_days: int | None = None
    operator: str
    threshold: float | None = None
    band_low: float | None = None
    band_high: float | None = None
    rounding: str | None = None
    revision_policy: str
    vessel_scope: str
    rule_quote: str
    source: str
    status: Literal["proposed", "verified", "rejected"]
    effective: Literal["proposed", "verified", "rejected", "stale"]
    stale: bool
    stale_reason: str | None = None


class ObservableMember(StrictModel):
    market_id: str
    question: str
    spec_id: int
    effective: str
    selected: bool


class ContextObservable(StrictModel):
    observable_key: str
    markets: list[ObservableMember]


class RelatedLink(StrictModel):
    selected_market: str
    kind: str  # a relationship kind, or "shared_observable"
    relationship_class: Literal["deterministic", "probabilistic", "hypothesis", "context",
                                "observable"]  # fmt: skip
    relationship_id: int | None = None
    verified: bool


class RelatedMarket(StrictModel):
    market_id: str
    question: str
    links: list[RelatedLink]
    retrieved_at: str | None = None
    quotes: list[Quote]


class Catalyst(StrictModel):
    market_id: str
    entry_id: int
    text: str
    created_at: str
    verified_at: str | None = None
    sources: list[Source]


class StudyCandidate(StrictModel):
    market: str
    side: Literal["YES", "NO"]
    kind: str
    min_pnl: float
    max_pnl: float
    uncovered: list[str]  # scenario keys: the YES contracts joined by "+", or "none"
    uncovered_labels: list[str]  # the same scenarios as the hedge explorer labels them


class StudySummary(StrictModel):
    study_id: int
    market_id: str
    computed_at: str
    note: str | None = None
    result_sha256: str
    primary_side: Literal["YES", "NO"]
    primary_shares: float
    primary_entry_price: float
    sizing_mode: str
    sizing_value: float
    candidates: list[StudyCandidate]


class ContextVenue(StrictModel):
    """A confirmed link to another venue (``comparison.link``) and its latest cached comparison,
    with the venue's verbatim rules and whether they changed since the link was confirmed.
    Information only: Polymarket remains the sole trading venue."""

    market_id: str
    comparison: VenueComparison
    information_only: Literal[True] = True


ObservedStatus = Literal["met", "not_met", "open"]
OBSERVED_NOTE = "Plain arithmetic on stored rows; not a forecast."


class ObservedPoint(StrictModel):
    date: str
    value: int | None  # the spec scope's total for the date; None when a category is missing
    first_seen_at: str | None  # latest first_seen_at among the categories summed
    vintages: int  # most stored values for any summed category on this date


class ObservedReadout(StrictModel):
    spec_id: int
    market_id: str
    observable_key: str
    aggregation: str
    operator: str
    threshold: float | None
    band_low: float | None
    band_high: float | None
    rolling_days: int | None
    rounding: str | None
    revision_policy: str
    categories: list[str]
    window_start: str
    window_end: str
    data_through: str | None
    days_total: int
    days_elapsed: int
    days_remaining: int
    missing_dates: list[str]
    value: float | None  # the aggregate so far, from the latest values
    compared_value: float | None  # ``value`` after the spec's rounding
    latest_status: ObservedStatus  # from the latest values only
    met_in_any_vintage: bool | None  # sticky_first_qualifying specs only
    first_met_at: str | None
    status: ObservedStatus  # as the spec's revision policy reads it
    revised_dates: list[str]
    note: str = OBSERVED_NOTE


class ContextObserved(StrictModel):
    """A selected market's verified spec read against stored observations (M06)."""

    market_id: str
    spec_id: int | None
    readout: ObservedReadout | None
    reason: str | None  # why there is no read-out
    latest: list[ObservedPoint]  # the spec range's values, each with when Polyberg first saw it


class PacketContext(StrictModel):
    @model_serializer(mode="wrap")
    def _absent_observed(self, handler):
        data = handler(self)
        if self.observed is None:
            data.pop("observed", None)
        return data

    constraints: list[ContextConstraint]
    relationships: ContextRelationships
    specs: list[ContextSpec]
    observables: list[ContextObservable]
    # Added in M06. ``None`` means the field is absent: a v2 packet frozen before M06 parses
    # and serializes to its original bytes, so its snapshot hash and exports still verify.
    observed: list[ContextObserved] | None = None
    related_markets: list[RelatedMarket]
    catalysts: list[Catalyst]
    hedge_studies: list[StudySummary]
    venues: list[ContextVenue]
    warnings: list[str]


class ResearchPacketV2(StrictModel):
    """Everything in v1, unchanged and in the same order, plus ``context``."""

    schema_version: Literal["polyberg_research_packet_v2"] = PACKET_V2
    generated_at: str
    max_age_hours: float = Field(gt=0)
    selection: str
    events: list[Event]
    markets: list[ResearchMarket]
    warnings: list[str]
    context: PacketContext

    @field_validator("generated_at")
    @classmethod
    def generation_timestamp(cls, value: str) -> str:
        return ResearchPacket.generation_timestamp(value)


class RewardConfig(StrictModel):
    id: int = Field(ge=0)
    asset_address: str = Field(pattern=r"^0x[0-9a-fA-F]{40}$")
    start_date: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    end_date: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    rate_per_day: float = Field(ge=0)
    total_rewards: float = Field(ge=0)
    total_days: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def ordered_dates(self):
        if date.fromisoformat(self.start_date) > date.fromisoformat(self.end_date):
            raise ValueError("Invalid reward window")
        return self


class RewardTerms(StrictModel):
    min_size_shares: float = Field(ge=0)
    max_spread_cents: float = Field(ge=0)
    configs: list[RewardConfig]


class LadderRow(StrictModel):
    price: str
    displayed_at_price: str
    cumulative_shares: str
    cumulative_notional: str
    empty_ticks_from_previous: int | None


class DepthSide(StrictModel):
    levels: list[LadderRow]
    status: Literal["priced", "insufficient_depth", "unreliable"]
    vwap: str | None
    notional: str | None


class DepthMetrics(StrictModel):
    best_bid: str | None
    best_ask: str | None
    empty_ticks_inside_spread: int | None
    sell_into_bids: DepthSide
    buy_from_asks: DepthSide


class ComponentOrigin(StrictModel):
    status: Literal["observed", "partial", "unavailable", "retained"]
    snapshot_id: int | None
    retrieved_at: str | None
    provider_timestamp: str | None = None


class OutcomeEvidence(StrictModel):
    components: dict[str, ComponentOrigin]
    book: BookDepth | None
    freshness: Literal["missing", "stale", "future", "fresh"]
    derived: DepthMetrics | None


class RewardEvidence(StrictModel):
    status: str
    result: str
    retrieved_at: str | None
    source_url: str | None
    sponsored: bool | None
    terms: RewardTerms | None


class MarketEvidence(StrictModel):
    snapshot_id: int
    status: Literal["complete", "partial"]
    activity: MarketActivity | None
    outcomes: dict[str, OutcomeEvidence]
    rewards: RewardEvidence


PACKET_V3 = "polyberg_research_packet_v3"
SHARE_PATTERN = r"^[0-9]{1,18}([.][0-9]{1,18})?$"


class ResearchPacketV3(ResearchPacketV2):
    """The context packet with a pinned, offline view of displayed liquidity."""

    schema_version: Literal["polyberg_research_packet_v3"] = PACKET_V3
    refresh_id: int
    refresh_status: Literal["complete", "partial"]
    started_at: str
    finished_at: str
    depth_shares: str = Field(pattern=SHARE_PATTERN)
    evidence: dict[str, MarketEvidence]


AnyPacket = ResearchPacket | ResearchPacketV2 | ResearchPacketV3


def parse_packet(text: str | bytes) -> AnyPacket:
    """A stored or exported packet of any version, chosen by its ``schema_version``."""
    data = json.loads(text)
    if isinstance(data, dict) and data.get("schema_version") == PACKET_V3:
        return ResearchPacketV3.model_validate_json(text)
    if isinstance(data, dict) and data.get("schema_version") == PACKET_V2:
        return ResearchPacketV2.model_validate_json(text)
    return ResearchPacket.model_validate_json(text)


FrozenPacket.model_rebuild()
