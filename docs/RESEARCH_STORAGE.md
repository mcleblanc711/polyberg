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

## Backups and upgrades

For a consistent backup while the application is open, use SQLite's backup API or the `sqlite3 .backup` command. A simple file copy is suitable when all CLI and desktop processes using the database are closed. Keep backups and exported packets private according to the content of your own research notes.

Future migrations must be assigned the next schema number, retain previous migrations, and be covered by rollback/reopen tests. The application deliberately has no automatic downgrade, legacy-data migration or background database replacement. To experiment with a fresh workspace, choose a different `--db` path.

## Frozen exports

`packet_snapshots.data` stores the complete `polyberg_research_packet_v1` JSON (or `polyberg_research_packet_v2`, chosen by its `schema_version`), including one generation time and resolved freshness threshold. The packet ID and snapshot hash equal the SHA-256 of canonical UTF-8 JSON (sorted keys, two-space indentation, one trailing LF). Renderers read that persisted object; later environment settings, wall-clock changes or workspace edits cannot alter a repeated render.

Exports live under `reports/research/<packet_id>/` (or `<--output-dir>/<packet_id>/`). All four files are validated and rendered in memory, written into a sibling staging directory, followed by `manifest.json`, and published with a directory rename. The manifest maps the four allowlisted filenames to their exact byte hashes. `verify_export()` rejects missing manifests, missing/modified files, snapshot hash mismatches and content that differs from a deterministic render of the canonical snapshot. Existing incomplete destinations are rejected, not treated as complete or silently overwritten. The desktop returns rendered content only after export completion.
