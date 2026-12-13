"""Numbered, transactional SQLite migrations and research-only persistence."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from polyberg.config import repo_path
from polyberg.research.models import canonical, utcnow

MIGRATIONS = [
    (
        1,
        """
CREATE TABLE events (
 event_id TEXT PRIMARY KEY, data TEXT NOT NULL
);
CREATE TABLE markets (
 market_id TEXT PRIMARY KEY, event_id TEXT, identification TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'discovered'
 CHECK(status IN ('discovered','screening','researching','monitoring','rejected','archived')),
 previous_status TEXT, followed INTEGER NOT NULL DEFAULT 0 CHECK(followed IN (0,1)),
 last_attempt_at TEXT, last_success_at TEXT, created_at TEXT NOT NULL
);
CREATE INDEX markets_event ON markets(event_id);
CREATE TABLE outcomes (
 outcome_id TEXT PRIMARY KEY, market_id TEXT NOT NULL REFERENCES markets(market_id),
 ordinal INTEGER NOT NULL, label TEXT NOT NULL, token_id TEXT, position_id TEXT, asset_id TEXT,
 UNIQUE(market_id, ordinal)
);
CREATE TABLE refresh_attempts (
 attempt_id INTEGER PRIMARY KEY, market_id TEXT REFERENCES markets(market_id),
 reference TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('success','partial','failed')), message TEXT
);
CREATE TABLE rules_versions (
 rules_version_id INTEGER PRIMARY KEY, market_id TEXT NOT NULL REFERENCES markets(market_id),
 content_hash TEXT NOT NULL, data TEXT NOT NULL, first_retrieved_at TEXT NOT NULL,
 UNIQUE(market_id, content_hash)
);
CREATE TABLE rules_observations (
 observation_id INTEGER PRIMARY KEY, market_id TEXT NOT NULL REFERENCES markets(market_id),
 rules_version_id INTEGER REFERENCES rules_versions(rules_version_id), retrieved_at TEXT NOT NULL
);
CREATE TABLE rules_annotations (
 annotation_id INTEGER PRIMARY KEY,
 rules_version_id INTEGER NOT NULL REFERENCES rules_versions(rules_version_id),
 kind TEXT NOT NULL, text TEXT NOT NULL, source_url TEXT NOT NULL, created_at TEXT NOT NULL,
 needs_review INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE market_snapshots (
 snapshot_id INTEGER PRIMARY KEY, market_id TEXT NOT NULL REFERENCES markets(market_id),
 attempt_id INTEGER NOT NULL REFERENCES refresh_attempts(attempt_id),
 rules_version_id INTEGER REFERENCES rules_versions(rules_version_id),
 retrieved_at TEXT NOT NULL, identification TEXT NOT NULL, warnings TEXT NOT NULL
);
CREATE TABLE outcome_quotes (
 snapshot_id INTEGER NOT NULL REFERENCES market_snapshots(snapshot_id),
 outcome_id TEXT NOT NULL REFERENCES outcomes(outcome_id), data TEXT NOT NULL,
 PRIMARY KEY(snapshot_id, outcome_id)
);
CREATE TABLE projects (
 project_id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL
);
CREATE TABLE project_markets (
 project_id INTEGER NOT NULL REFERENCES projects(project_id),
 market_id TEXT NOT NULL REFERENCES markets(market_id),
 PRIMARY KEY(project_id,market_id)
);
CREATE TABLE tags (
 market_id TEXT NOT NULL REFERENCES markets(market_id), tag TEXT NOT NULL,
 PRIMARY KEY(market_id,tag)
);
CREATE TABLE research_entries (
 entry_id INTEGER PRIMARY KEY, market_id TEXT NOT NULL REFERENCES markets(market_id),
 category TEXT NOT NULL, text TEXT NOT NULL, created_at TEXT NOT NULL, verified_at TEXT
);
CREATE TABLE sources (
 source_id INTEGER PRIMARY KEY, content_hash TEXT NOT NULL UNIQUE, data TEXT NOT NULL
);
CREATE TABLE entry_sources (
 entry_id INTEGER NOT NULL REFERENCES research_entries(entry_id),
 source_id INTEGER NOT NULL REFERENCES sources(source_id), PRIMARY KEY(entry_id,source_id)
);
CREATE TABLE relationships (
 relationship_id INTEGER PRIMARY KEY,
 from_market TEXT NOT NULL REFERENCES markets(market_id),
 to_market TEXT NOT NULL REFERENCES markets(market_id), kind TEXT NOT NULL,
 explanation TEXT NOT NULL, source_url TEXT, created_at TEXT NOT NULL,
 CHECK(from_market != to_market), UNIQUE(from_market,to_market,kind)
);
CREATE TABLE workspace_history (
 history_id INTEGER PRIMARY KEY, market_id TEXT NOT NULL REFERENCES markets(market_id),
 action TEXT NOT NULL, detail TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE packet_snapshots (
 packet_id TEXT PRIMARY KEY, snapshot_sha256 TEXT NOT NULL, data TEXT NOT NULL,
 generated_at TEXT NOT NULL
);
CREATE TABLE exports (
 export_id INTEGER PRIMARY KEY, packet_id TEXT NOT NULL REFERENCES packet_snapshots(packet_id),
 directory TEXT NOT NULL, manifest TEXT NOT NULL, created_at TEXT NOT NULL
);
""",
    )
]

# Append-only provenance is enforced by SQLite as well as by the Python API.
_IMMUTABLE = (
    "refresh_attempts",
    "market_snapshots",
    "outcome_quotes",
    "rules_versions",
    "rules_observations",
    "sources",
    "packet_snapshots",
    "workspace_history",
    "exports",
)


def _immutable(tables: tuple[str, ...]) -> str:
    return "\n".join(
        f"CREATE TRIGGER immutable_{table}_{action.lower()} BEFORE {action} ON {table} "
        "BEGIN SELECT RAISE(ABORT, 'Immutable research record'); END;"
        for table in tables
        for action in ("UPDATE", "DELETE")
    )


MIGRATIONS[0] = (1, MIGRATIONS[0][1] + _immutable(_IMMUTABLE))
# Activity is append-only provenance like snapshots. Price history is a prunable cache:
# each (outcome, span) keeps only its latest successful retrieval.
MIGRATIONS.append(
    (
        2,
        """
CREATE TABLE market_activity (
 snapshot_id INTEGER PRIMARY KEY REFERENCES market_snapshots(snapshot_id),
 market_id TEXT NOT NULL REFERENCES markets(market_id), data TEXT NOT NULL
);
CREATE INDEX market_activity_market ON market_activity(market_id, snapshot_id);
CREATE TABLE price_history_fetches (
 fetch_id INTEGER PRIMARY KEY, outcome_id TEXT NOT NULL REFERENCES outcomes(outcome_id),
 span TEXT NOT NULL CHECK(span IN ('1d','1w','1m','max')),
 source_url TEXT NOT NULL, retrieved_at TEXT NOT NULL, points TEXT NOT NULL,
 warnings TEXT NOT NULL
);
CREATE INDEX price_history_latest ON price_history_fetches(outcome_id, span, fetch_id);
"""
        + _immutable(("market_activity",)),
    )
)
# Other venues. Versioned rules and observations are append-only provenance shared by every
# link to the same external market. Links are user assertions: they change only by removal.
# `venue` has no CHECK so a venue can be added without rebuilding the table.
_VENUE_LINK_COLUMNS = (
    "link_id",
    "market_id",
    "outcome_id",
    "venue",
    "external_id",
    "external_outcome",
    "relation",
    "orientation",
    "note",
    "linked_rules_version_id",
    "created_at",
)
MIGRATIONS.append(
    (
        3,
        """
CREATE TABLE venue_rules_versions (
 venue_rules_version_id INTEGER PRIMARY KEY, venue TEXT NOT NULL, external_id TEXT NOT NULL,
 content_hash TEXT NOT NULL, data TEXT NOT NULL, first_retrieved_at TEXT NOT NULL,
 UNIQUE(venue, external_id, content_hash)
);
CREATE TABLE venue_observations (
 observation_id INTEGER PRIMARY KEY, venue TEXT NOT NULL, external_id TEXT NOT NULL,
 data_source TEXT NOT NULL,
 venue_rules_version_id INTEGER REFERENCES venue_rules_versions(venue_rules_version_id),
 retrieved_at TEXT NOT NULL, market TEXT NOT NULL, quotes TEXT NOT NULL
);
CREATE INDEX venue_observations_latest ON venue_observations(venue, external_id, observation_id);
CREATE TABLE venue_links (
 link_id INTEGER PRIMARY KEY, market_id TEXT NOT NULL REFERENCES markets(market_id),
 outcome_id TEXT NOT NULL REFERENCES outcomes(outcome_id), venue TEXT NOT NULL,
 external_id TEXT NOT NULL, external_outcome TEXT NOT NULL,
 relation TEXT NOT NULL CHECK(relation IN ('same','near','related','mirror')),
 orientation TEXT NOT NULL CHECK(orientation IN ('same','inverted')), note TEXT NOT NULL,
 linked_rules_version_id INTEGER REFERENCES venue_rules_versions(venue_rules_version_id),
 created_at TEXT NOT NULL, removed_at TEXT
);
CREATE UNIQUE INDEX venue_links_active
 ON venue_links(market_id, outcome_id, venue, external_id, external_outcome)
 WHERE removed_at IS NULL;
CREATE INDEX venue_links_market ON venue_links(market_id, link_id);
CREATE TRIGGER venue_links_removal_only BEFORE UPDATE ON venue_links
 WHEN OLD.removed_at IS NOT NULL OR NEW.removed_at IS NULL OR """
        + " OR ".join(f"NEW.{c} IS NOT OLD.{c}" for c in _VENUE_LINK_COLUMNS)
        + """
 BEGIN SELECT RAISE(ABORT, 'Venue links change only by removal'); END;
CREATE TRIGGER venue_links_no_delete BEFORE DELETE ON venue_links
 BEGIN SELECT RAISE(ABORT, 'Immutable research record'); END;
"""
        + _immutable(("venue_rules_versions", "venue_observations")),
    )
)

# Relationships and scenarios (M03). A relationship constrains scenarios only once the user has
# verified it; re-relating a pair clears the verification. Neg-risk flags come from a full Gamma
# event retrieval and live in columns, not in the stored Event JSON, so research packet v1 output
# is unchanged. NULL means the public payload did not say.
MIGRATIONS.append(
    (
        4,
        """
ALTER TABLE relationships ADD COLUMN verified_at TEXT;
ALTER TABLE events ADD COLUMN neg_risk INTEGER CHECK(neg_risk IN (0,1));
ALTER TABLE events ADD COLUMN neg_risk_augmented INTEGER CHECK(neg_risk_augmented IN (0,1));
""",
    )
)

# Measurement specs (M04): machine-readable readings of a market's resolution rule, bound to the
# rules version they quote. Append-only: every change (proposal, edit, verification, rejection)
# is a new row, and the latest row per market is current. A spec whose rules_sha256 no longer
# matches the market's latest rules text, or whose identity_sha256 no longer matches the market's
# question and trading start (thresholds come from the title, and windows from the trading
# start), is stale and never counts as verified.
# relationships.derivation marks rows the spec deriver owns ("<rule>:<spec_id>,<spec_id>"); NULL,
# including every row written before schema 5, is a user's assertion and is never touched.
MIGRATIONS.append(
    (
        5,
        """
CREATE TABLE measurement_specs (
 spec_id INTEGER PRIMARY KEY,
 market_id TEXT NOT NULL REFERENCES markets(market_id),
 observable_key TEXT NOT NULL,
 aggregation TEXT NOT NULL CHECK(aggregation IN ('SUM','MAX','MIN','MEAN','ROLLING_MEAN_ON',
  'MAX_ROLLING_MEAN','FIRST_PASSAGE_BY')),
 window_start TEXT, window_end TEXT NOT NULL, rolling_days INTEGER CHECK(rolling_days >= 1),
 operator TEXT NOT NULL CHECK(operator IN ('>=','>','<=','<','between')),
 threshold REAL, band_low REAL, band_high REAL,
 rounding TEXT,
 revision_policy TEXT NOT NULL CHECK(revision_policy IN ('final_published',
  'sticky_first_qualifying','unknown')),
 vessel_scope TEXT NOT NULL,
 rules_version_id INTEGER NOT NULL REFERENCES rules_versions(rules_version_id),
 rules_sha256 TEXT NOT NULL, rule_quote TEXT NOT NULL,
 identity_sha256 TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('proposed','verified','rejected')),
 source TEXT NOT NULL, created_at TEXT NOT NULL, note TEXT
);
CREATE INDEX measurement_specs_market ON measurement_specs(market_id, spec_id);
CREATE INDEX measurement_specs_observable ON measurement_specs(observable_key);
ALTER TABLE relationships ADD COLUMN derivation TEXT;
"""
        + _immutable(("measurement_specs",)),
    )
)

# Saved hedge studies (M05): a hedge request and its result, stored as computed. Append-only like
# every other research record; a re-run is a new study. Inputs and results use the neutral leg
# names of the hedge explorer (primary, candidates), never account-shaped keys.
MIGRATIONS.append(
    (
        6,
        """
CREATE TABLE hedge_studies (
 study_id INTEGER PRIMARY KEY,
 market_id TEXT NOT NULL REFERENCES markets(market_id),
 inputs TEXT NOT NULL,
 result TEXT NOT NULL,
 result_sha256 TEXT NOT NULL,
 computed_at TEXT NOT NULL,
 note TEXT
);
CREATE INDEX hedge_studies_market ON hedge_studies(market_id, study_id);
"""
        + _immutable(("hedge_studies",)),
    )
)


# Observations (M06): PortWatch daily transit calls imported from a file the user downloaded.
# Append-only: a value that differs from the latest stored one for the same observable, date,
# metric and vessel category is a new row (a new vintage); earlier rows stay. Every import is
# recorded, including one that changed nothing.
MIGRATIONS.append(
    (
        7,
        """
CREATE TABLE observation_imports (
 import_id INTEGER PRIMARY KEY,
 source TEXT NOT NULL,
 source_url TEXT NOT NULL,
 file_name TEXT NOT NULL,
 file_sha256 TEXT NOT NULL,
 window_start TEXT NOT NULL,
 window_end TEXT NOT NULL,
 imported_at TEXT NOT NULL,
 rows_read INTEGER NOT NULL,
 rows_untracked INTEGER NOT NULL,
 rows_outside_window INTEGER NOT NULL,
 values_new INTEGER NOT NULL,
 values_unchanged INTEGER NOT NULL
);
CREATE TABLE observations (
 observation_id INTEGER PRIMARY KEY,
 import_id INTEGER NOT NULL REFERENCES observation_imports(import_id),
 observable_key TEXT NOT NULL,
 observation_date TEXT NOT NULL,
 metric TEXT NOT NULL CHECK(metric IN ('transit_calls')),
 vessel_category TEXT NOT NULL CHECK(vessel_category IN
  ('container','dry_bulk','general_cargo','roro','tanker','cargo','total')),
 value INTEGER NOT NULL CHECK(value >= 0),
 retrieved_at TEXT NOT NULL,
 first_seen_at TEXT NOT NULL,
 source_url TEXT NOT NULL,
 source_version TEXT NOT NULL
);
CREATE INDEX observations_series
 ON observations(observable_key, metric, vessel_category, observation_date, observation_id);
CREATE VIEW observation_latest AS
 SELECT o.* FROM observations o WHERE o.observation_id = (
  SELECT MAX(x.observation_id) FROM observations x
  WHERE x.observable_key = o.observable_key AND x.observation_date = o.observation_date
   AND x.metric = o.metric AND x.vessel_category = o.vessel_category);
CREATE VIEW observation_vintages AS
 SELECT o.*, (SELECT COUNT(*) FROM observations x
  WHERE x.observable_key = o.observable_key AND x.observation_date = o.observation_date
   AND x.metric = o.metric AND x.vessel_category = o.vessel_category) AS vintages
 FROM observations o;
"""
        + _immutable(("observation_imports", "observations")),
    )
)


MIGRATIONS.append(
    (
        8,
        """
CREATE TABLE outcome_depth (
 snapshot_id INTEGER NOT NULL, outcome_id TEXT NOT NULL, data TEXT NOT NULL,
 PRIMARY KEY(snapshot_id, outcome_id),
 FOREIGN KEY(snapshot_id, outcome_id) REFERENCES outcome_quotes(snapshot_id, outcome_id)
);
"""
        + _immutable(("outcome_depth",)),
    )
)


MIGRATIONS.append(
    (
        9,
        """
CREATE TABLE market_rewards (
 snapshot_id INTEGER PRIMARY KEY REFERENCES market_snapshots(snapshot_id),
 data TEXT NOT NULL
);
"""
        + _immutable(("market_rewards",)),
    )
)


MIGRATIONS.append(
    (
        10,
        """
CREATE TABLE refresh_runs (
 refresh_id INTEGER PRIMARY KEY, request TEXT NOT NULL
);
CREATE TABLE refresh_manifests (
 refresh_id INTEGER PRIMARY KEY REFERENCES refresh_runs(refresh_id), result TEXT NOT NULL
);
CREATE INDEX snapshots_by_market ON market_snapshots(market_id, snapshot_id);
"""
        + _immutable(("refresh_runs", "refresh_manifests")),
    )
)


def _statements(script: str):
    statement = ""
    for character in script:
        statement += character
        if character == ";" and sqlite3.complete_statement(statement):
            yield statement
            statement = ""
    if statement.strip():
        raise ValueError("Incomplete research migration statement")


def database_path(path: Path | str | None = None) -> Path:
    return (
        Path(
            path
            or os.environ.get("POLYBERG_RESEARCH_DB")
            or repo_path("data", "research", "research.sqlite3")
        )
        .expanduser()
        .resolve()
    )


class Store:
    def __init__(self, path: Path | str | None = None):
        self.path = database_path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.execute("PRAGMA busy_timeout = 5000")
        try:
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if version > MIGRATIONS[-1][0]:
                raise ValueError("Research database schema is newer than this application")
            if version == MIGRATIONS[-1][0]:
                return  # Read-only opens do not touch storage or trigger watchers.
            with self.transaction():
                version = self.db.execute("PRAGMA user_version").fetchone()[0]
                if version > MIGRATIONS[-1][0]:
                    raise ValueError("Research database schema is newer than this application")
                for number, script in MIGRATIONS:
                    if number > version:
                        # executescript commits implicitly; execute each statement inside BEGIN.
                        for statement in _statements(script):
                            self.db.execute(statement)
                        self.db.execute(f"PRAGMA user_version = {number}")
                self.db.execute(
                    "INSERT OR IGNORE INTO projects(name,created_at) VALUES ('default',?)",
                    (utcnow(),),
                )
        except BaseException:
            self.close()
            raise

    @contextmanager
    def transaction(self, *, read_only: bool = False):
        self.db.execute("BEGIN" if read_only else "BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def one(self, sql: str, params: tuple = ()) -> dict | None:
        row = self.db.execute(sql, params).fetchone()
        return dict(row) if row else None

    def all(self, sql: str, params: tuple = ()) -> list[dict]:
        return [dict(row) for row in self.db.execute(sql, params).fetchall()]

    def history(self, market_id: str, action: str, detail: str) -> None:
        self.db.execute(
            "INSERT INTO workspace_history(market_id,action,detail,created_at) VALUES (?,?,?,?)",
            (market_id, action, detail, utcnow()),
        )

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def record_export(self, packet_id: str, directory: Path, manifest: dict):
        with self.transaction():
            self.db.execute(
                "INSERT INTO exports(packet_id,directory,manifest,created_at) VALUES (?,?,?,?)",
                (packet_id, str(directory), canonical(manifest), utcnow()),
            )
