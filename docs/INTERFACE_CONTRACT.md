# Interface Contract

Pinned on-disk artifacts consumed across sessions and (eventually) across
repos. **Do not change the shape of anything documented here without updating
this file in the same PR** (see CLAUDE.md). `decision_export.json` will be
added to this contract when it lands.

## canonical.json — `polyberg_research_packet_v1`

Default producer: `polyberg packet build`. Models: `research/models.py`.
Schema: `schemas/research_packet.schema.json` (Draft 2020-12). Every object forbids unknown
fields. This is independent of the legacy session contract below and contains no raw API,
portfolio, account, order or legacy-artifact sections.

| Field | Meaning |
| --- | --- |
| `schema_version` | Literal `polyberg_research_packet_v1` |
| `generated_at` | Single persisted UTC generation/freshness anchor |
| `max_age_hours` | Resolved positive freshness threshold, default 36 |
| `selection` | Explicit market, event, project, or followed selection |
| `events` | Separate event identity, description, source URLs, expected child IDs and contract identities |
| `markets` | Allowlisted identity/all outcomes, lifecycle/research status, follow state, tags/projects, current immutable snapshot and component timestamps, verbatim versioned rules, annotations, research entries/sources and relationships |
| `warnings` | Selection/event completeness and freshness warnings; per-market and per-quote warnings remain with those records |

Missing market rules are `null`. Event descriptions never replace rules. Market rules retain
exact text, text SHA-256, API/page sources, first retrieval and all observations of that
version. `annotations_for_review` retains earlier sourced annotations after a rules change;
these are separate from the current rules version's established annotations. Outcome IDs
are `<Gamma market ID>:<public index>`; label, CTF token ID and V2 asset/position ID stay
separate. Displayed prices, bids, asks, midpoints and last trades are independent nullable
fields. Trading end is not a resolution deadline. Missing child snapshots are explicit.

The complete packet JSON is persisted before rendering. Its SHA-256 identifies the frozen
snapshot and export subdirectory. Repeated render reads the saved anchor, freshness threshold,
evidence, annotations and warnings without consulting the clock, environment, network or
live workspace. GPT and Claude instructions differ; the bytes between
`<!-- BEGIN SHARED EVIDENCE -->` and `<!-- END SHARED EVIDENCE -->` are identical to `shared.md`.
Both include the same snapshot hash. The JSON evidence block in shared Markdown equals
`canonical.json`.

```
reports/research/<packet_id>/
  canonical.json
  shared.md
  gpt.md
  claude.md
  manifest.json
```

`manifest.json` uses `polyberg_research_export_v1`, includes `packet_id`,
`snapshot_sha256`, and the four filename → UTF-8-byte-SHA-256 entries in `files`.
A sibling staging directory is populated and the manifest written last, then the complete
directory is renamed into place. Readers validate the manifest and all file hashes before
accepting an export. No legacy pointers or artifact names are used.

Desktop IPC uses the strict `research.service.Request` contract over JSON stdin. The
TypeScript allowlist is `gui/src/shared/research.ts`. Research requests cannot supply a
legacy stage, arbitrary subprocess argument, database path, output path or legacy artifact.
Other-venue operations (`venue_search`, `venue_preview`, `venue_link`, `venue_unlink`, `venues`) take an allowlisted `venue`, `relation` and `orientation`, an `external_id` matching `^[A-Za-z0-9._:-]{1,200}$` and a positive `link_id`; their results and the `list` `venues` summary travel outside `polyberg_research_packet_v1`, which is unchanged. M05 adds `hedge_save` (the `hedge` fields plus an optional `text` note), `hedge_studies` and `affected` (`market`, optional `depth` 1–3), and a `context` boolean on `packet` and `compare`. M06 adds `observations_import` (`content`: the text of a PortWatch file of at most 32 MB, which only the main process reads after the user picks it; `file_name`; optional `date_from`/`date_to`) and `observations` (`market`, or `observable_key` with optional `date_from`/`date_to`). Database access and export verification belong to Python. Legacy IPC is gated on explicit
per-window workspace selection. Research watchers cover only research database/sidecars
and research exports.

The Python `research.service.Request` accepts optional `depth_shares` on
`packet` only. Supply it as a positive decimal string with a positive
integer `refresh_id`. The Python request also accepts `refresh_id` for a
pinned `rate_board` or a stored `refresh_manifest` lookup. Set `manifest`
on `refresh` to include the run in the response. These CLI and Python
options do not expand the desktop request allowlist. Desktop packet builds
still offer v1 and v2. Render responses can also carry v3.

## canonical.json — `polyberg_research_packet_v2` (opt-in context)

Producer: `polyberg packet build --context` (also `research compare --context`, and the
desktop's **Include context (packet v2)** checkbox, off by default). Model:
`ResearchPacketV2` in `research/models.py`. Schema: `schemas/research_packet_v2.schema.json`
(Draft 2020-12; every object forbids unknown fields). Without either opt-in flag the packet is v1,
byte-identical to before v2 existed.

v2 carries every v1 field, unchanged and in the same order, with `schema_version`
`polyberg_research_packet_v2`, then one more top-level field, `context`. Everything in
`context` is read from stored records when the packet is frozen: no network, no live clock.

| `context` field | Meaning |
| --- | --- |
| `constraints` | Computed from verified deterministic relationships (including implications derived from measurement specs) and neg-risk events among the selected Yes/No markets, each with its provenance |
| `relationships` | Every other relationship touching a selected market, grouped as `deterministic` (unverified, or a market is not Yes/No), `probabilistic`, `hypothesis` and `context`, each with explanation, source URL and why it does not constrain. Withdrawn derived implications are omitted |
| `specs` | Each selected market's current measurement spec with `effective` status and stale flag and reason |
| `observables` | Markets whose current, not rejected, spec reads the same `observable_key` as a selected market, marked `selected` or not |
| `related_markets` | Unselected markets linked to a selected one by a relationship or a shared observable, with how they are linked, their latest stored quotes and retrieval time |
| `catalysts` | Research entries with category `catalyst` on selected or related markets, with their sources |
| `hedge_studies` | Saved hedge studies whose primary is a selected market: the hypothetical primary and sizing, and per candidate its class, P&L range and uncovered scenario keys, with the stored result's SHA-256 |
| `venues` | Per confirmed other-venue link, the latest cached `comparison` (the same `VenueComparison` the Venues tab shows): the link itself (venue, external ID and outcome, relation, orientation, note), the venue market, its verbatim rules and version, `rules_changed_since_link`, the quote and the gap. `information_only` is always `true` |
| `observed` | Per selected market with a current spec: the M06 read-out of its verified spec against stored PortWatch observations (aggregate so far, status, days, missing and revised dates, sticky vintage check) and the window's values each with `first_seen_at`; or the reason there is none. Arithmetic on stored rows, never a forecast |
| `warnings` | Constraint warnings (for example the linked-market cap) |

The packet ID is still the SHA-256 of the canonical JSON, so it changes when any context
input changes. `shared.md` renders eight context sections after the per-market sections, in
this order, each saying "none" when empty: `## Verified constraints`, `## Context
relationships (not constraints)`, `## Measurement specs and shared observables`, `## Observed
data`, `## Related markets`, `## Catalysts`, `## Saved hedge studies`, `## Other venues (information only)`. The
GPT and Claude instructions for v2 add eight analysis questions and state that constraints and
study payoffs are computed while context relationships are hypotheses. The export layout and
manifest (`polyberg_research_export_v1`) are unchanged across v1, v2 and v3.
`verify_export` and `packet render` read all three.

## canonical.json — `polyberg_research_packet_v3` (opt-in depth and rewards)

`polyberg packet build --project PROJECT --refresh-id ID --depth-shares SIZE`
produces `ResearchPacketV3`. Its [Draft 2020-12 schema](../schemas/research_packet_v3.schema.json)
includes all v2 fields with the version set to `polyberg_research_packet_v3`.
The four export filenames, hash algorithm and manifest remain unchanged.

| Additional field | Meaning |
| --- | --- |
| `refresh_id` | Database-local ID of the refresh covering the selected snapshots. Related context can include other observations. |
| `refresh_status` | Complete or partial at collection time. A build rejects failed or superseded market selections and incomplete parent context. |
| `started_at`, `finished_at` | UTC bounds of the collection, separate from each acquisition time and the packet generation time |
| `depth_shares` | Requested shares as decimal text, up to 18 digits before and after the point |
| `evidence` | Map by selected Gamma market ID with immutable snapshot ID, status, activity, rewards and outcomes keyed by outcome ID |

Each outcome carries `components` for displayed price, book quote, depth,
midpoint and last trade. Each records collection status, observation
snapshot and acquisition time when available. Retained quotes identify
their original snapshot. `book` contains the normalized source levels,
asset, URL, retrieval time, opaque provider timestamp, hash, tick size
and warnings. `freshness` is fresh, stale, future or missing at generation.
When depth is unavailable, `book` and `derived` are null.

`derived` contains the best bid and ask and calculated ladders. Each
side includes displayed size at each price, cumulative shares, cumulative
notional before fees, and gaps measured in empty ticks. Gaps are null
without a usable grid. VWAP and size-specific notional are null for
`insufficient_depth` or `unreliable` sides. Prices and quantities are
decimal strings. Displayed quantities cannot establish queue rank.

`rewards` gives the collection result and status at generation, retrieval
time, source and sponsorship flag. Nullable terms include a minimum in
shares, maximum spread in cents, and configurations with asset, date
window, daily rate and total. Check status before reading historical terms.
An unknown or missing reward is no evidence of a payout.

## canonical_session.json — `polyberg_session_v1`

The canonical artifact of every **legacy** packet build. One session dir per
packet-producing CLI run:

```
reports/sessions/<session_id>/
  canonical_session.json     ← written first, after in-memory validation
  <packet artifacts>         ← rendered FROM the validated JSON
  manifest.json              ← written last; its presence marks completeness
reports/latest_session.txt   ← bare session_id of the newest complete session
```

Schema: `schemas/canonical_session.schema.json` (Draft 2020-12,
`additionalProperties: false`; 20 top-level keys required, plus the optional
`resolution_status`). Validation
helpers: `polyberg.validators.validate_canonical_session_payload` (in-memory)
and `validate_canonical_session` (file). Producer models live in
`polyberg.packet_builder.session`.

### Key table

Raw sections store inputs verbatim; derived sections are recomputed from the
raw sections + `build_parameters` and are stored for audit/consumer
convenience only — they must never be treated as an independent source of
truth.

| Key | Kind | Contents |
|---|---|---|
| `schema_version` | const | `"polyberg_session_v1"` |
| `session_id` | id | `session_YYYY-MM-DD_HHMMSS` (+ optional `_N` collision suffix); always matches the dir name |
| `generated_at` | anchor | `state.now.isoformat()` — identical string to the packets' `packet_generated_at`; re-parsing it reproduces every rendered timestamp byte-exactly |
| `mode` | const | `"research_only"` (the session's own pin; `fresh_context.live_state.mode` is stored untouched) |
| `execution_allowed` | const | `false` |
| `operating_constraints` | derived | `no_market_orders` / `use_sell_ladders` / `avoid_99c_dispute_tax` (bools coerced with `is True`) + const `automated_execution: false`, `human_review_required: true` |
| `source_timestamps` | derived | as_of strings per source (nullable) + `static_reference` sub-object (null-valued entries when rules are embedded, `{}` otherwise) |
| `fresh_context` | **raw** | `{"live_state": <LiveState dump>}` |
| `static_reference` | **raw** | `{"trading_principles": <text>, "stable_rules": <text>}` when the run writes a rules artifact; `{}` otherwise |
| `portfolio` | **raw** | `Portfolio.model_dump(mode="json")` |
| `open_orders` | **raw** | `OpenOrders.model_dump(mode="json")` |
| `market_registry` | **raw** | full `MarketRegistry.model_dump(mode="json")`; packet trimming is re-derived |
| `order_books` | **raw** | `{"raw": <order_books.json dict or null>, "markdown": <order_books.md text or null>}` |
| `resolution_status` | **raw**, optional | `<live/resolution_status.json dict>` or `null` when `polyberg resolution-status` has not run. Always written by current producers; absent from sessions written before it existed, which still validate and reconstruct with `null`. Drives the oracle gate items in `completeness_audit.missing_info` and an artifact-staleness line in `freshness_audit.warnings` |
| `market_snapshot` | **raw** | `MarketSnapshot.model_dump(mode="json")`, or `{}` when the build ran without a snapshot |
| `catalysts` | **raw** | `{"markdown": <recent_catalysts.md text>}`; windowed watch lists are derived |
| `freshness_audit` | derived | `{"warnings": [...], "live_state_as_of": ...}` |
| `completeness_audit` | derived | `{"missing_info", "blocking_warnings", "priceable_markets", "unpriceable_markets"}` |
| `gate_status` | placeholder | `{}` — reserved for a later severity/gating pass |
| `exposure_summary` | derived | `{"by_thesis_bucket": [...], "is_fallback": bool, "concentration_warnings": [...]}` |
| `build_parameters` | **raw** | see below |

### `build_parameters` (why it exists)

Trim flags change derived content — the active set, catalyst window, and book
scope. Without them the JSON could not re-render its packets, so they are part
of the contract: `targets`, `include_resolved`, `catalyst_window_hours`
(resolved to a number), `books_for` (`active`/`all`), `type_filter`
(`{category, thesis_bucket, rule_key}` or null), `max_context_age_hours`
(resolved; **audit-only** — it is re-read from the environment at render
time), `context_dir`, `snapshot_path` (both null for default builds).

### Reconstruction guarantee

`packet_state_from_session(payload)` losslessly rebuilds the factual state
from the raw sections; `canonical_packet_from_session(payload)` re-derives the
full packet from it plus `build_parameters`. Production rendering uses exactly
this path — every artifact in a session dir was rendered from the validated
JSON, not from the in-memory objects that produced it — and round-trip tests
(`tests/test_canonical_session.py`) prove `render(from_json) ==
render(in_memory)` for the GPT, Claude, and legacy packets.

### Const invariants

`execution_allowed: false`, `mode: "research_only"`,
`operating_constraints.automated_execution: false`,
`operating_constraints.human_review_required: true` are pinned three ways: as
Pydantic `Literal` fields, as schema `const`s, and by construction (no
producer function takes a parameter that can set them —
`tests/test_canonical_session.py` asserts all three).

### Write ordering / failure semantics

Payload is validated **in memory before any file or dir exists**; a validation
failure has zero filesystem effects. Then: claim session dir → write
`canonical_session.json` → render artifacts from the payload → write
`manifest.json` → swap `latest_session.txt` (temp file + `os.replace`) → write
mirrors. There is no rollback: a session dir **without `manifest.json` is an
abandoned session** and consumers must ignore it; the previous pointer stays
intact.

Same-second runs claim `_2`, `_3`, … suffixed dirs (`mkdir(exist_ok=False)`
retry); the id inside the JSON and manifest always matches the final dir name.

## manifest.json

Schema: `schemas/session_manifest.schema.json`.
`{"session_id": ..., "created_at": <== generated_at>, "files": {<key>:
<session-dir-relative filename>}}`. `files` always contains
`"canonical_session": "canonical_session.json"`; the manifest itself is never
listed — manifest-written-last is the completeness marker.

## reports/latest_session.txt

The bare `session_id` plus a trailing newline — no paths, so the artifact is
relocatable. Consumers resolve `reports/sessions/<session_id>/` themselves and
should verify `manifest.json` exists before trusting the dir.

## Mirroring (transitional)

Each packet artifact is also written byte-identical to its pre-session output
location (`reports/generated/`, `dist/packets/`, or the `--output` path) so
the GUI and existing habits keep working. Mirrors are a compatibility shim:
once the GUI resolves `latest_session.txt`, mirroring will be deprecated —
treat the session dir as the source of truth.

## Versioning

Additive, backward-compatible changes (new optional structure inside
permissive sections) may keep `polyberg_session_v1`. Any breaking change —
removing/renaming a key, changing a type, tightening a const — requires
bumping to `polyberg_session_v2`, a new schema file, and a migration note
here.

Changes under v1:

- **2026-10: optional `resolution_status` top-level key.** Additive: it is
  not in `required`, so every earlier session still validates, and
  `packet_state_from_session` reads it with `.get()` so earlier sessions
  reconstruct unchanged. A consumer pinned to the pre-change schema file
  would reject new sessions (`additionalProperties: false`); in-repo
  consumers validate against the checked-in schema, so none are affected.

## Privacy note

Sessions embed the full local context (real portfolio, proxy wallet via
`live_state`). `reports/sessions/**` and `reports/latest_session.txt` are
gitignored; keep identifying data in gitignored `*.local.yaml` overlays as
usual and never commit session dirs.
