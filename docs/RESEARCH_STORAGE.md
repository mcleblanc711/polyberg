# Research storage and migrations

The default path is `data/research/research.sqlite3`. Set `POLYBERG_RESEARCH_DB` or pass `--db PATH`; an explicit flag wins. Research databases, sidecars and `reports/research/` exports are gitignored. No existing YAML/JSON file is imported, renamed, removed or modified.

Python owns every database connection. Electron never opens SQLite: it spawns `python -m polyberg.cli --db <main-process path> research rpc`, passes a strict JSON request on stdin and receives JSON on stdout. Renderer requests cannot change the database path, supply shell commands, choose legacy stages or read arbitrary artifacts.

## Schema 1

`research/storage.py` defines numbered SQL migrations. On open the application reads `PRAGMA user_version`, rejects unsupported future versions, and applies pending migrations under a single `BEGIN IMMEDIATE` transaction. DDL, version updates and default-project creation commit together; an error rolls all of them back. Migration statements are recognized with SQLite's `complete_statement`, including trigger bodies. Normal reopen operations do not write to storage.

Every connection enables foreign keys and a 5,000 ms busy timeout. All application timestamps use UTC with an explicit offset. User source publication and observation timestamps retain their original, timezone-qualified values. Raw upstream date fields are preserved separately and never silently interpreted as rules deadlines.

| Tables | Records |
| --- | --- |
| `events`, `markets`, `outcomes` | Stable public identities, lifecycle, research status, follow state and explicit outcomes |
| `refresh_attempts`, `market_snapshots`, `outcome_quotes` | Successful, partial or failed refreshes; immutable snapshots and component quotes |
| `rules_versions`, `rules_observations`, `rules_annotations` | Verbatim versioned rules, observations (including unavailable rules) and sourced annotations tied to versions |
| `projects`, `project_markets`, `tags` | Default/named projects, memberships and market tags |
| `research_entries`, `sources`, `entry_sources` | Categorized entries and source provenance; explicit observation verification |
| `relationships` | Explicit directed or symmetric market pairs and explanations |
| `workspace_history` | Follow, status, membership, tag, note and verification actions |
| `packet_snapshots`, `exports` | Frozen packet input and completed export records |

JSON columns store validated allowlisted objects for immutable views; no raw API or legacy payload is stored. Append-only tables have SQLite triggers rejecting updates/deletes. Market metadata and outcome identities can advance; each historical snapshot retains the identification observed at its retrieval. Notes and memberships remain when a market is unfollowed or archived. Repeated archive is idempotent; unarchive restores the previous status.

Rules deduplication hashes the full allowlisted rules version, including source URLs and established resolution metadata. `text_sha256` separately hashes only the verbatim text. Old versions and annotations remain available after text changes or a later unavailable response. Earlier annotations are flagged for review, never silently applied to a changed version.

## Schema 2

Migration 2 adds two tables. Databases at schema 1 upgrade in place on the next open, and a failed upgrade rolls back to schema 1.

| Table | Records |
| --- | --- |
| `market_activity` | Allowlisted volume, liquidity, price-change, spread and open-interest figures, keyed to the snapshot they were collected with. Append-only, with immutable triggers |
| `price_history_fetches` | Latest validated price-history series per (outcome, span `1d`/`1w`/`1m`/`max`), with its supplying URL, retrieval time and warnings |

`price_history_fetches` is the one deliberate exception to append-only storage. It is a cache of public series that can be re-read: a successful fetch inserts the new row and deletes older rows for that outcome and span in the same transaction. Failed fetches write nothing. Neither table is read by packet building, so `polyberg_research_packet_v1` is unchanged.

## Schema 3

Migration 3 adds other-venue context. Databases at schema 2 upgrade in place on the next open, and a failed upgrade rolls back to schema 2.

| Table | Records |
| --- | --- |
| `venue_rules_versions` | Verbatim external rules (primary/secondary text with SHA-256, http(s) sources, terms URL) per (venue, external market), deduplicated by content hash. Append-only |
| `venue_observations` | Every successful read of an external market: allowlisted market metadata, quotes, data source and rules version. Append-only, shared by every link to that market; the latest row serves the cache |
| `venue_links` | User-confirmed links from a Polymarket outcome to an external market outcome, with relation, orientation, note and the rules version seen when linking |

Links are user assertions. Triggers allow only setting `removed_at` once and reject deletes, so a link changes by unlink and relink, and every change is also recorded in `workspace_history`. A partial unique index prevents duplicate active links. Kalshi markets are stored by bare ticker, so links survive a change of data source. `venue` has no CHECK constraint, so another venue can be added without rebuilding the table. No venue table is read by packet building, so `polyberg_research_packet_v1` is unchanged.

## Schema 4

Migration 4 supports relationships as scenario constraints and the hedge explorer. Databases at schema 3 upgrade in place on the next open, and a failed upgrade rolls back to schema 3.

| Table | Column | Records |
| --- | --- | --- |
| `relationships` | `verified_at TEXT NULL` | When the user verified the relationship. Set by `relationship-verify`, cleared by `relationship-unverify` and by re-relating the same pair (the assertion changed, so it must be verified again). Only `mutually_exclusive`, `exhaustive` and `implication` can be verified |
| `events` | `neg_risk INTEGER NULL` | Gamma `negRisk` from the last full event retrieval: 1, 0, or NULL when the payload did not say |
| `events` | `neg_risk_augmented INTEGER NULL` | Gamma `negRiskAugmented`, likewise |

Each verification change writes a `workspace_history` row (`relationship_verified` / `relationship_unverified`) for both markets. The neg-risk flags are columns, not fields of the stored `Event` JSON, and the relationship verification, class and constraint role are returned only in research responses (`RelationshipDetail`), so `polyberg_research_packet_v1` output is byte-identical. The `scenarios` and `hedge` operations write nothing: books and fee schedules are live reads.

## Schema 5

Migration 5 adds measurement specs: machine-readable readings of a market's resolution rule (M04). Databases at schema 4 upgrade in place on the next open, and a failed upgrade rolls back to schema 4.

| Column of `measurement_specs` | Records |
| --- | --- |
| `spec_id`, `market_id` | One row per change. The latest row for a market is its current spec |
| `observable_key` | The series the rule reads, for example `portwatch:hormuz:transit_calls` |
| `aggregation` | `SUM`, `MAX`, `MIN`, `MEAN`, `ROLLING_MEAN_ON`, `MAX_ROLLING_MEAN` or `FIRST_PASSAGE_BY` |
| `window_start`, `window_end`, `rolling_days` | Inclusive dates. `window_start` is NULL when the market's creation date is unknown. `rolling_days` is set only for rolling means |
| `operator`, `threshold`, `band_low`, `band_high` | `>=`, `>`, `<=`, `<` with a threshold, or `between` with an inclusive band |
| `rounding` | How the value is rounded before comparison, or NULL when the rules do not say |
| `revision_policy` | `final_published`, `sticky_first_qualifying` or `unknown` |
| `vessel_scope` | Which vessel types count, as the rules list them |
| `rules_version_id`, `rules_sha256`, `rule_quote` | The rules version the spec reads, its text hash, and the exact span of text quoted. The quote must be a substring of that text |
| `identity_sha256` | SHA-256 of the market question and trading-start date when the spec was written (a review row keeps the hash of the spec it reviewed). Thresholds are read from the title and windows can start at the trading start, so a change to either makes the spec stale |
| `status`, `source`, `created_at`, `note` | `proposed`, `verified` or `rejected`; `parser:portwatch` or `manual` |

Rows are append-only (UPDATE and DELETE are refused by trigger): proposing, editing, verifying and rejecting each add a row and a `workspace_history` entry. A spec whose `rules_sha256` differs from the market's latest rules version, or whose `identity_sha256` differs from the market's current question and trading-start **date**, is **stale**: responses mark it stale and it never counts as verified, whatever its status says. A change to the trading start's time of day or timestamp format alone (`…T00:00:00Z` vs `…T08:30:00.000Z`) keeps the spec current.

Migration 5 also adds `relationships.derivation TEXT NULL`. Implications derived from two verified, current specs are `relationships` rows with `derivation = '<rule>:<spec_id>,<spec_id>'` (explanation `derived:<rule>:<spec_id>,<spec_id>`, `verified_at` set). Ownership comes only from that column: every row with `derivation` NULL, including every row written before schema 5 whatever its explanation says, is the user's and is never changed by the deriver. Re-relating a derived pair clears `derivation`, making it the user's (unverified) assertion. Derived rows are kept in step with the specs in the same transaction as the change that affects them (a spec operation, or a refresh that brings new rules), so the database never holds a stale spec beside an active derived implication: added when derived (`derived_relationship_added`), and unverified, never deleted, when a spec stops being verified or goes stale (`derived_relationship_removed`). Neither specs nor derived rows are part of `polyberg_research_packet_v1`: packets show only the user's relationships, so packet output is byte-identical whatever the specs say.

## Schema 6

Migration 6 adds saved hedge studies (M05). Databases at schema 5 upgrade in place on the next open.

| Column of `hedge_studies` | Records |
| --- | --- |
| `study_id`, `market_id` | One row per save; `market_id` is the hypothetical primary's market |
| `inputs` | Canonical JSON of the hedge request: `primary`, `candidates`, `sizing`, `fee_rate`, `scenario_probabilities`, `reduce_fraction`. A probability key that names no scenario of the analysis is refused, and nothing is written |
| `result`, `result_sha256` | Canonical JSON of the analysis as computed, and its SHA-256. Reading a study whose result no longer matches its hash is refused |
| `computed_at`, `note` | When the analysis ran, and the user's optional note |

Rows are append-only (UPDATE and DELETE are refused by trigger); saving again writes a new study, and each save adds a `workspace_history` entry. Leg fields use the hedge explorer's neutral names (`primary`, `candidates`); nothing is an account position.

## Schema 7

Migration 7 adds observations (M06): IMF PortWatch daily transit calls imported from files the user downloads. Databases at schema 6 upgrade in place on the next open.

| Column of `observation_imports` | Records |
| --- | --- |
| `import_id`, `imported_at` | One row per import, including an import that changed nothing |
| `source`, `source_url` | `portwatch_daily_chokepoints` (the labelled table) or `portwatch_chokepoint_chart` (a chart download named after its chokepoint, M08, whose `cargo` and `total` were summed from the five types), and `https://portwatch.imf.org` |
| `file_name`, `file_sha256` | The picked file's base name and the SHA-256 of its text |
| `window_start`, `window_end` | The dates read: as given, or the 400 days ending at the file's latest date (at most 400, and never before 0001-01-01) |
| `rows_read`, `rows_untracked`, `rows_outside_window` | Rows in the file, rows for chokepoints no spec reads, rows outside the window |
| `values_new`, `values_unchanged` | Values stored as new rows, and values equal to the latest stored one |

| Column of `observations` | Records |
| --- | --- |
| `observation_id`, `import_id` | One row per value Polyberg had not seen, and the import that brought it |
| `observable_key` | `portwatch:<chokepoint>:transit_calls`, the key M04 specs read (Hormuz, Bab el-Mandeb, Suez, Panama, Malacca) |
| `observation_date`, `metric`, `vessel_category` | The UTC date, `transit_calls`, and one of `container`, `dry_bulk`, `general_cargo`, `roro`, `tanker`, `cargo` (every non-tanker type) or `total`, as PortWatch publishes them |
| `value` | Whole transit calls, 0 to 100000 |
| `retrieved_at`, `first_seen_at` | The import that stored the row, and when Polyberg first saw this exact value for this date and category (an earlier import's time when the value returns to a number seen before), not when PortWatch published it |
| `source_url`, `source_version` | The source, and a SHA-256 of the file row the value came from |

Both tables are append-only (UPDATE and DELETE are refused by trigger). A value that differs from the latest stored value for the same observable, date, metric and vessel category is a new row, a new *vintage*; earlier rows stay. A value that later reverts to an earlier number is another new row, and it keeps the `first_seen_at` of the first time that number was seen. The view `observation_latest` gives the latest value per date and category; `observation_vintages` gives every row with the number of vintages for its date and category.

### Why files and not an adapter (the M06 spike, 2026-12-04)

- **The service.** PortWatch publishes daily chokepoint data as a public, query-only ArcGIS table, `Daily_Chokepoints_Data`, at `services9.arcgis.com/weJ1QsnbMYJlCHdG/ArcGIS/rest/services/Daily_Chokepoints_Data/FeatureServer/0`.
  - Fields: `date` (date only, UTC), `year`, `month`, `day`, `portid`, `portname`, and the counts `n_container`, `n_dry_bulk`, `n_general_cargo`, `n_roro`, `n_tanker`, `n_cargo` and `n_total`.
  - It also has the matching `capacity_*` tonnage columns and `ObjectId`.
  - A query returns at most 10,000 records. The service records its last edit time (`editingInfo.lastEditDate`).
- **The terms.** The item's licence points to the IMF terms of use.
  - They say: "The IMF prohibits bulk download of information by automated technology without explicit permission".
  - They require written permission for "Copying or downloading IMF Content in any systematic way".
  - Commercial reuse of IMF data needs permission from copyright@imf.org. Reuse otherwise needs attribution ("Sources: UN Global Platform; IMF PortWatch").
  - PortWatch's own terms, about and FAQ pages render only in a browser and were not read. No update cadence or revision practice was confirmed.
- **The decision.** Because of these terms, Polyberg makes no request to PortWatch or its ArcGIS service. The user downloads a chokepoint's chart CSV (named after its chokepoint) or the Daily Chokepoints Data CSV in a browser and imports it (`research observations-import`, or **Import PortWatch files…** on the Overview).
  - Revisions are found by comparing each import with what is stored. That is why every value records when Polyberg first saw it.
- **Both layouts.** The parser reads only the columns it knows. A count must be a whole number from 0 to 100000; an empty cell is missing, never zero. A date after today, a ragged row, or the same chokepoint and date twice with different values each reject the whole file with a fixed message naming the line. Nothing is written.
- **The Daily Chokepoints Data table** (`source = portwatch_daily_chokepoints`).
  - Dates may be ISO or ArcGIS's `YYYY/MM/DD 00:00:00+00`. `year`, `month` and `day` must agree with `date`.
  - Each row's `portname` gives its chokepoint. Rows for chokepoints no spec reads are counted in `rows_untracked`. The file name plays no part.
  - `n_cargo` and `n_total` are stored as published.
- **A chart download** (M08, `source = portwatch_chokepoint_chart`).
  - The columns are `DateTime`, the five vessel types and `7-day Moving Average`; `Prior Year: 7-day Moving Average` is ignored. A file without the moving-average column is refused (line 1).
  - The chokepoint comes from the file name. Only its ASCII letters are compared, and they must equal a tracked key or PortWatch name. A name with a non-ASCII letter or a `/` or `\` (the name is read whole, never cut at a separator), or any other name, is refused with `ChartDownload`. `rows_untracked` is always 0.
  - `cargo` and `total` are stored as the sums of the four non-tanker types and of all five, on days where all five have a value.
  - Each published moving average, including one on a duplicate row, must be within 1e-6 of the mean of the summed totals over its day and the six before (compared exactly) wherever the file holds all seven. Otherwise the file is refused at that line.
  - A digit-only cell above 5,000, of any width or zero padding, refuses the file as the capacity chart (tonnes). This applies to cells within the CSV reader's field-size limit (131,072 characters). A longer field, in either layout, is refused at its line as longer than that limit.
- The test fixtures are synthetic files in both layouts (`tests/fixtures/portwatch/README.md`).

## Schema 8 · Snapshot order books (M1-003)

The owner confirmed M1-002 as N/A for the [offline BoC path](M1-001-baseline-audit.md)
at `9cb723f`. The 15-market refresh, board and both frozen packet versions passed
again in the linked worktree. The reported live issue remains unreproduced.

Migration 8 adds one append-only table, `outcome_depth`. Its primary key
`(snapshot_id, outcome_id)` references the same pair in `outcome_quotes`.
The JSON in `data` contains one allowlisted book. Follow and refresh write it in
the snapshot transaction from the existing book read. No raw payload is stored.
The key identifies the observation even if the provider repeats a hash or time.

Use `Workspace.snapshot_depth(snapshot_id)` for the historical event, market,
condition and outcome mapping and a `books` entry per outcome ID. A value of
`None` means unavailable, including older snapshots, price-only responses and
failed reads. A retained quote never carries a ladder forward. An observed book
with an empty side has an empty list and a null best price for that side. The
live viewer still displays at most ten levels per side and writes nothing.
Packet v1/v2, the board and existing CLI and desktop responses keep their shapes.

### Public book contract and normalization

The [GET /book reference](https://docs.polymarket.com/api-reference/market-data/get-order-book)
checked 2026-12-13 identifies the requested token as the asset and the market as
the condition ID. It documents a string timestamp. We retain it verbatim without
inferring units. The local UTC retrieval time, request URL, optional provider hash
and tick size travel with each book. This covers the returned arrays only.
Upstream completeness, live BoC identifiers and live timestamp units were not
verified. No live smoke was run.

- Use the snapshot's v1 token or v2 position ID. Skip ambiguous asset mappings.
  Require a matching response asset and check the condition when supplied.
  Reject an unidentifiable book or a response without either side array.
- Preserve fixed-point decimal text, including trailing zeros. Accept exact
  integers too. Omit invalid levels with a warning (including floats already
  decoded with possible precision loss, prices outside [0,1] or nonpositive
  sizes). Tick size must be positive and at most one. Price-only arrays on a
  legacy response can still supply quote extrema.
- Sort bids descending and asks ascending using decimal arithmetic. Preserve
  duplicate prices in response order with a warning, without aggregating them.
  Retain crossed books with a warning and signed spread. Missing or malformed
  sides are flagged. Spread and book midpoint require both sides. The separate
  endpoint midpoint remains independent. Exact values are available on
  `BookDepth`; the old quote fields remain floats.

### Upgrade and recovery

Back up before opening with schema 8. To restore schema 7, close all connections,
keep the newer database separately, restore the backup to a clean path without
sidecars and open that copy with the prior version. Later observations remain
only in the newer database. There is no automatic downgrade. The offline check
`.venv/bin/pytest -q tests/test_m1_001_baseline.py tests/test_m1_003_depth.py`
exercises a populated schema-7 copy, forced DDL rollback, upgrade, frozen packet
hashes and renders, CLI/RPC reads, and restore from the closed backup.

## Schema 9 · Market reward observations (M1-004)

Migration 9 adds the append-only `market_rewards` table. Its primary key
`snapshot_id` references `market_snapshots`. One optional JSON observation
applies to the condition and token set in that snapshot's immutable identification.
The adapter requires an exact asset-to-outcome mapping (case-insensitive labels)
and matching condition before accepting terms. The first request URL includes
the condition and sponsorship scope. Retrieval time is UTC at completion of
the attempt. Network calls finish before the snapshot transaction. The quote,
depth and reward records commit together. No credentials or raw payloads enter
the database. Existing packets and desktop responses have no new fields.

`Workspace.snapshot_rewards(snapshot_id)` evaluates freshness when read.
It never copies another snapshot's rewards. An older or unrequested snapshot
returns `unavailable`. Failures preserve their cause category (`unidentified`,
`failed`, `missing`, `incomplete` or `malformed`) without response data.
For an identified and fully paginated observation, status is local to the
queried configuration scope.

- **Active** requires a positive daily rate inside a window. Dates have no
  verified boundary time or inclusivity rule. Exclude the boundary dates and
  one calendar day on either side from positive conclusions.
- **Inactive** means the matching market explicitly lists no configurations
  or lists only configurations starting at least two UTC dates ahead. An
  absent market, empty page or incomplete listing cannot establish this.
- **Unknown** covers an observation from the future or remaining ambiguous
  cases such as near-boundary dates, expired-only rows or zero rates.
- **Stale** applies when the read exceeds the configured context age or the
  UTC day changes, whichever comes first. Original terms and times remain
  available as historical evidence.

### Provider evidence and limits

Checked 2026-12-13. The [condition endpoint](https://docs.polymarket.com/api-reference/rewards/get-raw-rewards-for-a-specific-market)
covers present and future configurations. Refresh requests `sponsored=true`
so the daily rate includes sponsored contributions per provider semantics.
The adapter also accepts `sponsored=False` for a separate standard-scope read.
It follows cursors to `LTE=` with a four-page cap and rejects repeated cursors,
partial pages, conflicting thresholds and duplicate config identities. The
[active catalog](https://docs.polymarket.com/api-reference/rewards/get-current-active-rewards-configurations)
uses different sponsorship filtering. We do not scan it or infer absence from it.

The [program](https://docs.polymarket.com/programs/liquidity-rewards) and
[public display](https://polymarket.com/rewards) give the minimum in shares
and the maximum distance from the size-adjusted midpoint in cents. The book's
minimum and bid-ask spread have different meanings. Keep rates and totals in
their reported asset, without assuming a currency or computing one from the
other. The adapter uses the existing JSON numeric transport. It makes no
claim about decimal text precision or individual eligibility.

Back up before opening schema 8 with this build. For recovery, close all
connections and restore the pre-upgrade backup to a clean path with no
sidecars for use with the older binary. Retain the newer file separately.
`tests/test_m1_004_rewards.py` exercises the copied schema-8 upgrade, rollback,
restore, immutable depth, packet hashes, reads and write failures.

## Schema 10 · Refresh manifests (M1-005)

Migration 10 adds two immutable tables and a market snapshot index. Back
up a populated schema-9 database before first open. The migration runs in
one transaction. For rollback after a successful upgrade, close all clients,
keep the upgraded file separately and restore the backup to a clean path
without sidecars for the older binary. Existing observations and frozen
packet bytes are unchanged. Older snapshots have no invented refresh ID.

1. `refresh_runs` assigns a database-local ID and records the requested
   selection, known identities and start time before collecting public data.
2. Collection uses sequential public GETs outside the write transaction.
   Parent event responses are reused within a run. Open interest batches
   up to 20 conditions. Books, midpoint and last trade use separate reads
   per identified asset. Optional reward reads allow four pages per market.
   The shared allowance is 512 attempts including retries, with no new
   request started after 180 seconds. A request already in flight can
   finish later. Public clients use a 15-second socket timeout.
3. There is at most one retry per read and eight per run. For HTTP 429
   retry only with a parsed Retry-After of zero or one second. For 502,
   503 or 504 use that delay or 250 ms without a parsed value. Reject
   larger parsed delays. Timeouts and interrupted bodies are not retried.
4. A second transaction publishes successful market snapshots, failed
   attempts, updated relationships and the single `refresh_manifests` result
   together. Replaying publication for that ID returns the stored result.
   A separate refresh always gets a new ID. Older market observations
   arriving late are marked superseded. Retrieval time determines the
   latest snapshot, with snapshot ID breaking ties.

The manifest distinguishes atomic publication from simultaneous observation.
Each component records its own acquisition time where available. The raw
book timestamp has no assumed unit. An unavailable component has no invented
observation time. The immutable intent alone reads as `unfinished`.
See [operator recovery](RESEARCH_WORKFLOW.md#check-one-refresh-across-the-board-and-packet)
and `tests/test_m1_005_refresh.py` for interrupted writes, migration rollback,
reopen, retry bounds and selection checks.

## Backups and upgrades

For a consistent backup while the application is open, use SQLite's backup API or the `sqlite3 .backup` command. A simple file copy is suitable when all CLI and desktop processes using the database are closed. Keep backups and exported packets private according to the content of your own research notes.

Future migrations must be assigned the next schema number, retain previous migrations, and be covered by rollback/reopen tests. The application deliberately has no automatic downgrade, legacy-data migration or background database replacement. To experiment with a fresh workspace, choose a different `--db` path.

## Frozen exports

`packet_snapshots.data` stores the full JSON for `polyberg_research_packet_v1`, `polyberg_research_packet_v2` or `polyberg_research_packet_v3`, selected by `schema_version`, including one generation time and resolved freshness threshold. The packet ID and snapshot hash equal the SHA-256 of canonical UTF-8 JSON (sorted keys, two-space indentation, one trailing LF). Renderers read that persisted object; later environment settings, wall-clock changes or workspace edits cannot alter a repeated render.

Exports live under `reports/research/<packet_id>/` (or `<--output-dir>/<packet_id>/`). All four files are validated and rendered in memory, written into a sibling staging directory, followed by `manifest.json`, and published with a directory rename. The manifest maps the four allowlisted filenames to their exact byte hashes. `verify_export()` rejects missing manifests, missing/modified files, snapshot hash mismatches and content that differs from a deterministic render of the canonical snapshot. Existing incomplete destinations are rejected, not treated as complete or silently overwritten. The desktop returns rendered content only after export completion.


Packet v3 freezes the selected refresh ID, capture interval, component origins,
activity, normalized book levels, derived depth and reward observations alongside
v2 context. This is an opt-in export change on schema 10. No existing packet is
rewritten. Older clients can still read their v1 and v2 packets but need this
version to render v3. The export manifest and filenames remain unchanged.
