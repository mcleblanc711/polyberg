"""Stored observations (M06): import a PortWatch file, then read the series and its vintages.

An import parses the whole file before it opens the write transaction; a rejected file writes
nothing. Inside the transaction, each value is compared with the latest stored value for the same
observable, date, metric and vessel category. Only a value that differs, or is new, becomes a row.
Its ``retrieved_at`` is this import's time, and its ``first_seen_at`` is too, unless the same
value was stored for that date and category before (a revision that reverts): then it keeps
the earliest time Polyberg saw that value. Every import writes one ``observation_imports`` row,
so an import that changed nothing is still on record.

A chart file (M08) is recorded with ``source = portwatch_chokepoint_chart``: its ``cargo`` and
``total`` values were derived from the five vessel types, not published.
"""

from __future__ import annotations

from datetime import date, timedelta

from polyberg.research.models import digest, utcnow
from polyberg.research.observations import portwatch
from polyberg.research.workspace import Workspace

MAX_DAYS = portwatch.MAX_DAYS


def _back(day: str, days: int) -> str:
    """``days`` before ``day``, or the first calendar date when that is earlier (M08 r2)."""
    end = date.fromisoformat(day)
    return (end - min(timedelta(days=days), end - date.min)).isoformat()


def window(start: str | None, end: str | None, latest: str | None) -> tuple[str, str]:
    """The import window: as given, or the ``MAX_DAYS`` days ending at the file's latest date."""
    for value in (start, end):
        if value is not None:
            try:
                date.fromisoformat(value)
            except ValueError:
                raise ValueError("Dates must be written YYYY-MM-DD") from None
    if end is None:
        if latest is None:
            raise ValueError("The file has no rows for a tracked chokepoint")
        end = latest
    if start is None:
        start = _back(end, MAX_DAYS - 1)
    if start > end:
        raise ValueError("The window start must not be after its end")
    span = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    if span > MAX_DAYS:
        raise ValueError(f"An import window is at most {MAX_DAYS} days")
    return start, end


def import_file(
    workspace: Workspace,
    content: str,
    file_name: str,
    *,
    start: str | None = None,
    end: str | None = None,
    today: str | None = None,
) -> dict:
    name = file_name.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not name or len(name) > 200:
        raise ValueError("A file name of 1 to 200 characters is required")
    # A chart's chokepoint is read from the whole name given, never the cut-down ``name``.
    parsed = portwatch.parse(
        content, today=today or date.today().isoformat(), file_name=file_name.strip()
    )
    if parsed.latest is None:  # refused whatever window is given: nothing to record
        raise ValueError("The file has no rows for a tracked chokepoint")
    start, end = window(start, end, parsed.latest)
    inside = [r for r in parsed.rows if start <= r.observation_date <= end]
    now = utcnow()
    with workspace.store.transaction():
        # Compare first, so the immutable import row is written once with its totals.
        fresh: list[tuple[str, str, str, int, str, str]] = []
        unchanged = 0
        for row in inside:
            key = portwatch.observable_key(row.chokepoint)
            for category, value in sorted(row.values.items()):
                latest = workspace.store.one(
                    "SELECT value FROM observation_latest WHERE observable_key=? AND "
                    "observation_date=? AND metric=? AND vessel_category=?",
                    (key, row.observation_date, portwatch.METRIC, category),
                )
                if latest is not None and latest["value"] == value:
                    unchanged += 1
                else:
                    # A value that returns to a number seen before keeps when it was first seen.
                    seen = workspace.store.one(
                        "SELECT MIN(first_seen_at) AS at FROM observations WHERE observable_key=? "
                        "AND observation_date=? AND metric=? AND vessel_category=? AND value=?",
                        (key, row.observation_date, portwatch.METRIC, category, value),
                    )["at"]
                    fresh.append((key, row.observation_date, category, value,
                                  row.source_version, seen or now))  # fmt: skip
        cursor = workspace.db.execute(
            "INSERT INTO observation_imports(source,source_url,file_name,file_sha256,window_start,"
            "window_end,imported_at,rows_read,rows_untracked,rows_outside_window,values_new,"
            "values_unchanged) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (portwatch.CHART_SOURCE if parsed.chart else portwatch.SOURCE, portwatch.SOURCE_URL,
             name, digest(content), start, end, now,
             parsed.rows_read, parsed.untracked, len(parsed.rows) - len(inside), len(fresh),
             unchanged),
        )  # fmt: skip
        import_id = cursor.lastrowid
        workspace.db.executemany(
            "INSERT INTO observations(import_id,observable_key,observation_date,metric,"
            "vessel_category,value,retrieved_at,first_seen_at,source_url,source_version) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            [(import_id, key, day, portwatch.METRIC, category, value, now, first_seen,
              portwatch.SOURCE_URL, version)
             for key, day, category, value, version, first_seen in fresh],
        )  # fmt: skip
    record = workspace.store.one(
        "SELECT * FROM observation_imports WHERE import_id=?", (import_id,)
    )
    keys = sorted({portwatch.observable_key(r.chokepoint) for r in inside})
    return {"import": record, "observable_keys": keys, "chokepoint": parsed.chart}


def imports(workspace: Workspace) -> list[dict]:
    return workspace.store.all("SELECT * FROM observation_imports ORDER BY import_id DESC")


def _range(key: str, start: str | None, end: str | None) -> tuple[str, tuple]:
    clause, params = "observable_key=? AND metric=?", [key, portwatch.METRIC]
    if start is not None:
        clause += " AND observation_date>=?"
        params.append(start)
    if end is not None:
        clause += " AND observation_date<=?"
        params.append(end)
    return clause, tuple(params)


def latest(workspace: Workspace, key: str, start: str | None = None, end: str | None = None):
    """The latest stored value per date and vessel category ("latest value per date")."""
    clause, params = _range(key, start, end)
    return workspace.store.all(
        f"SELECT observation_date, vessel_category, value, first_seen_at, observation_id "
        f"FROM observation_latest WHERE {clause} ORDER BY observation_date, vessel_category",
        params,
    )


def vintages(workspace: Workspace, key: str, start: str | None = None, end: str | None = None):
    """Every stored value, oldest first ("all vintages for a date")."""
    clause, params = _range(key, start, end)
    return workspace.store.all(
        f"SELECT observation_date, vessel_category, value, first_seen_at, observation_id, "
        f"import_id, vintages FROM observation_vintages WHERE {clause} "
        f"ORDER BY observation_date, vessel_category, observation_id",
        params,
    )


def data_through(workspace: Workspace, key: str) -> str | None:
    row = workspace.store.one(
        "SELECT MAX(observation_date) AS d FROM observations WHERE observable_key=?", (key,)
    )
    return row["d"] if row else None


DEFAULT_DAYS = 90


def observable(workspace: Workspace, key: str, start: str | None, end: str | None) -> dict:
    """One observable's latest values and every vintage over a window of at most MAX_DAYS."""
    through = data_through(workspace, key)
    end = end or through
    if end is None:
        return {"observable_key": key, "data_through": None, "window_start": start,
                "window_end": None, "latest": [], "vintages": []}  # fmt: skip
    if start is None:
        start = _back(end, DEFAULT_DAYS - 1)
    start, end = window(start, end, None)
    return {
        "observable_key": key,
        "data_through": through,
        "window_start": start,
        "window_end": end,
        "latest": latest(workspace, key, start, end),
        "vintages": [v for v in vintages(workspace, key, start, end) if v["vintages"] > 1],
    }
