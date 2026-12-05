"""Read an IMF PortWatch daily chokepoints file that the user downloaded themselves (M06).

Polyberg never fetches PortWatch. The IMF's terms prohibit bulk download "by automated
technology without explicit permission", so the user downloads the "Daily Chokepoints Data"
CSV from portwatch.imf.org in a browser and imports the file. This module only reads that text.

Strict and allowlisted:

- Only the known columns are read; every other column is ignored.
- A date must be a calendar date, given in ISO form or ArcGIS's "YYYY/MM/DD" export form, with
  an optional midnight-UTC time. The ``year``, ``month`` and ``day`` columns must agree with it
  when present.
- A transit count must be a whole number from 0 to ``MAX_COUNT``. An empty cell is a missing
  value, never zero.
- Only the five chokepoints the measurement specs read are kept; rows for others are counted
  and skipped.
- The chart CSV on a chokepoint's page names no chokepoint. It is refused with a message
  saying which file to download instead (``ChartDownload``); Polyberg never guesses the
  chokepoint.
- Any malformed row rejects the whole file with a fixed message naming its line. Nothing from
  the file is echoed back except that line number and the column name.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass, field
from datetime import date

SOURCE = "portwatch_daily_chokepoints"
SOURCE_URL = "https://portwatch.imf.org"
MAX_BYTES = 32_000_000
MAX_ROWS = 500_000
MAX_COUNT = 100_000
MAX_DAYS = 400
METRIC = "transit_calls"

# Column -> vessel category. PortWatch's ``n_cargo`` is every non-tanker type and ``n_total``
# is cargo plus tanker; both are stored as published, never recomputed.
CATEGORIES = {
    "n_container": "container",
    "n_dry_bulk": "dry_bulk",
    "n_general_cargo": "general_cargo",
    "n_roro": "roro",
    "n_tanker": "tanker",
    "n_cargo": "cargo",
    "n_total": "total",
}
# PortWatch names for the chokepoints the M04 specs read (``portwatch:<key>:transit_calls``).
CHOKEPOINTS = {
    "hormuz": ("strait of hormuz", "hormuz strait"),
    "bab_el_mandeb": ("bab el mandeb strait", "strait of bab el mandeb"),
    "suez": ("suez canal",),
    "panama": ("panama canal",),
    "malacca": ("malacca strait", "strait of malacca"),
}
_NAMES = {name: key for key, names in CHOKEPOINTS.items() for name in names}
_DATE = re.compile(
    r"^([0-9]{4})[-/]([0-9]{2})[-/]([0-9]{2})(?:[ T]00:00(?::00(?:\.0+)?)?(?:Z|[+-]00(?::?00)?)?)?$"
)
_COUNT = re.compile(r"^[0-9]{1,9}$")  # ASCII digits only: int() also reads other scripts
_PART = re.compile(r"^[0-9]{1,4}$")
_READ = ("date", "year", "month", "day", "portname", *CATEGORIES)


class FileRejected(ValueError):
    """The file is not a PortWatch daily chokepoints file Polyberg can read."""


# The CSV behind the chart on a chokepoint's PortWatch page ("arrivals-of-ships.csv"). Its rows
# are one chokepoint's daily counts by vessel type, with a 7-day moving average, but nothing in
# the file says which chokepoint, and the capacity chart has the same header with tonnes in the
# cells. Polyberg does not guess: it asks for the labelled daily chokepoints table instead.
CHART_COLUMNS = frozenset(
    {"datetime", "container", "dry bulk", "general cargo", "roll-on/roll-off", "tanker"}
)
CHART_DOWNLOAD = (
    "This is a PortWatch chart download, which does not say which strait, region or canal it "
    'covers. Download the "Daily Chokepoints Data" CSV from PortWatch instead: it labels '
    "every row with its chokepoint in a portname column."
)


class ChartDownload(FileRejected):
    """The file is a chokepoint page's chart CSV, which names no chokepoint."""


def observable_key(chokepoint: str) -> str:
    return f"portwatch:{chokepoint}:{METRIC}"


def chokepoint(name: str) -> str | None:
    """The spec key for a PortWatch chokepoint name, or None when Polyberg does not track it."""
    normal = " ".join(name.lower().replace("-", " ").split())
    return _NAMES.get(normal)


@dataclass(frozen=True)
class Row:
    chokepoint: str
    observation_date: str
    values: dict[str, int]  # vessel category -> transit calls; a missing value is absent
    source_version: str  # SHA-256 of the row as read


@dataclass
class Parsed:
    rows: list[Row] = field(default_factory=list)
    rows_read: int = 0
    untracked: int = 0  # rows for chokepoints the specs do not read
    latest: str | None = None  # latest date among tracked rows


def _date(text: str, line: int) -> str:
    match = _DATE.match(text.strip())
    if match is None:
        raise FileRejected(f"Line {line}: the date is not a calendar date")
    try:
        return date(*(int(part) for part in match.groups())).isoformat()
    except ValueError:
        raise FileRejected(f"Line {line}: the date is not a calendar date") from None


def _count(text: str, line: int, column: str) -> int | None:
    text = text.strip()
    if text == "":
        return None
    if not _COUNT.match(text) or int(text) > MAX_COUNT:
        raise FileRejected(f"Line {line}: {column} must be a whole number from 0 to {MAX_COUNT}")
    return int(text)


def _check_quotes(text: str) -> None:
    """Quotes as RFC 4180 allows them, or ``FileRejected`` naming the line.

    Python's reader, even when strict, keeps a quote inside an unquoted field as text, so a
    stray quote would turn a tracked chokepoint's name into an untracked one and its row would
    be skipped silently. A quote may only open a field, close it before a comma or line end,
    or be doubled inside a quoted field.
    """
    line, quoted, start, i, opened = 1, False, True, 0, 1
    while i < len(text):
        char = text[i]
        if quoted:
            if char == '"':
                if text[i + 1 : i + 2] == '"':
                    i += 1
                elif text[i + 1 : i + 2] not in ("", ",", "\r", "\n"):
                    raise FileRejected(f"Line {line}: the row is not valid CSV")
                else:
                    quoted = False
            elif char == "\n":
                line += 1
        elif char == '"':
            if not start:
                raise FileRejected(f"Line {line}: the row is not valid CSV")
            quoted, opened = True, line
        elif char == "\n":
            line += 1
        start = not quoted and char in ",\n\r"
        i += 1
    if quoted:  # never closed: name the line where the quote opened
        raise FileRejected(f"Line {opened}: the row is not valid CSV")


def parse(content: str, *, today: str) -> Parsed:
    """Every tracked row of the file, or ``FileRejected`` naming the first bad line."""
    if len(content.encode("utf-8")) > MAX_BYTES:
        raise FileRejected(f"The file is larger than {MAX_BYTES // 1_000_000} MB")
    text = content.removeprefix("\ufeff")
    _check_quotes(text)  # a stray quote is an error, not a silently mended cell
    reader = csv.reader(io.StringIO(text), strict=True)
    try:
        header = next(reader)
    except StopIteration:
        raise FileRejected("The file is empty") from None
    except csv.Error:
        raise FileRejected("The file is not a CSV file") from None
    columns: dict[str, int] = {}
    for i, name in enumerate(header):
        normal = name.strip().lower()
        if normal in _READ and normal in columns:
            raise FileRejected(f"The header names the {normal} column twice")
        columns.setdefault(normal, i)
    if "portname" not in columns and CHART_COLUMNS <= columns.keys():
        raise ChartDownload(CHART_DOWNLOAD)
    for needed in ("date", "portname", "n_total"):
        if needed not in columns:
            raise FileRejected(
                f"The file is not PortWatch daily chokepoints data: it has no {needed} column"
            )
    parts = [c for c in ("year", "month", "day") if c in columns]
    counts = [c for c in CATEGORIES if c in columns]
    parsed = Parsed()
    seen: dict[tuple[str, str], Row] = {}
    try:
        for record in reader:
            line = reader.line_num
            if not any(cell.strip() for cell in record):
                continue
            parsed.rows_read += 1
            if parsed.rows_read > MAX_ROWS:
                raise FileRejected(f"The file has more than {MAX_ROWS} rows")
            if len(record) != len(header):
                raise FileRejected(f"Line {line}: the row does not have one value per column")
            day = _date(record[columns["date"]], line)
            if day > today:
                raise FileRejected(f"Line {line}: the date is after today")
            expected = {"year": day[:4], "month": day[5:7], "day": day[8:]}
            for name in parts:
                cell = record[columns[name]].strip()
                if cell and (not _PART.match(cell) or int(cell) != int(expected[name])):
                    raise FileRejected(f"Line {line}: {name} does not match the date")
            values = {}
            for column in counts:
                value = _count(record[columns[column]], line, column)
                if value is not None:
                    values[CATEGORIES[column]] = value
            key = chokepoint(record[columns["portname"]])
            if key is None:
                parsed.untracked += 1
                continue
            version = hashlib.sha256(repr((key, day, sorted(values.items()))).encode()).hexdigest()
            row = Row(key, day, values, version)
            earlier = seen.get((key, day))
            if earlier is not None:
                if earlier.values != values:
                    raise FileRejected(
                        f"Line {line}: {key} {day} appears twice with different values"
                    )
                continue
            seen[(key, day)] = row
            parsed.rows.append(row)
            parsed.latest = max(parsed.latest or day, day)
    except csv.Error:
        raise FileRejected(f"Line {reader.line_num}: the row is not valid CSV") from None
    return parsed
