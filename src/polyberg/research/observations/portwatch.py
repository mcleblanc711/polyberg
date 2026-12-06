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
- The chart CSV on a chokepoint's page (M08) names no chokepoint inside it. The user names the
  file after its chokepoint ("hormuz.csv"), and that file name is the label. Any other name is
  refused (``ChartDownload``); Polyberg never infers a chokepoint from the numbers. The chart
  has no total: ``cargo`` and ``total`` are derived from the five types, as PortWatch defines
  them, and the file's own 7-day moving average must agree with the derived total.
- Any malformed row rejects the whole file with a fixed message naming its line. Nothing from
  the file is echoed back except that line number and the column name.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from fractions import Fraction

SOURCE = "portwatch_daily_chokepoints"
CHART_SOURCE = "portwatch_chokepoint_chart"  # cargo and total derived from the five types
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
_DIGITS = re.compile(r"^[0-9]+$")
_MEAN = re.compile(r"^[0-9]{1,9}(?:\.[0-9]{1,20})?$")  # plain decimal, as the chart writes it
_READ = ("date", "year", "month", "day", "portname", *CATEGORIES)
_CHART_READ = ("datetime", "container", "dry bulk", "general cargo", "roll-on/roll-off", "tanker",
               "7-day moving average")  # fmt: skip


class FileRejected(ValueError):
    """The file is not a PortWatch daily chokepoints file Polyberg can read."""


# The CSV behind the chart on a chokepoint's PortWatch page ("arrivals-of-ships.csv"): one
# chokepoint's daily counts by vessel type with a 7-day moving average, and nothing in the file
# that says which chokepoint. The user names the file after it; ``chart_chokepoint`` reads that.
CHART_COLUMNS = frozenset(
    {"datetime", "container", "dry bulk", "general cargo", "roll-on/roll-off", "tanker"}
)
CHART_TYPES = {
    "container": "container",
    "dry bulk": "dry_bulk",
    "general cargo": "general_cargo",
    "roll-on/roll-off": "roro",
    "tanker": "tanker",
}
CHART_MEAN = "7-day moving average"
CHART_MAX_COUNT = 5_000  # daily calls by one type; the capacity chart's tonnes run far above it
CHART_TOLERANCE = Fraction(1, 1_000_000)  # compared exactly: |published - mean| <= 1e-6
CHART_FILE_NAMES = ("hormuz", "bab_el_mandeb", "suez", "panama", "malacca")
CHART_DOWNLOAD = (
    "This is a PortWatch chart download, which does not say which strait, region or canal it "
    "covers. Name the file after its chokepoint before importing it: "
    + ", ".join(f"{n}.csv" for n in CHART_FILE_NAMES)
    + '. Or download the "Daily Chokepoints Data" CSV, which labels every row with its '
    "chokepoint in a portname column."
)
CAPACITY_CHART = (
    "the counts are too large for daily transit calls: this looks like the capacity chart "
    "(tonnes), not the transit calls chart"
)


class ChartDownload(FileRejected):
    """A chokepoint page's chart CSV whose file name does not name a tracked chokepoint."""


def _letters(text: str) -> str:
    """Lower-case ASCII letters only: "babElMandeb", "bab-el-mandeb (1)" -> "babelmandeb".

    Characters are filtered before lower-casing, so a non-ASCII letter whose lower case is
    ASCII ("İ", the Kelvin sign) never counts as a letter.
    """
    return "".join(c for c in text if c.isascii() and c.isalpha()).lower()


# Every accepted file-name stem, reduced to its letters: each tracked key and PortWatch name.
_FILE_NAMES = {_letters(name): key for key, names in CHOKEPOINTS.items() for name in (key, *names)}


def chart_chokepoint(file_name: str | None) -> str | None:
    """The tracked chokepoint a chart file's name gives, or None when it names none.

    Case, spaces, ``-``, ``_``, digits and brackets are ignored, so "hormuz (1).csv",
    "babElMandeb.csv" and "Strait_of_Hormuz.csv" all name a chokepoint. Whatever letters
    remain must be exactly a tracked key or a PortWatch name: "arrivals-of-ships.csv" and
    "hormuz-oil.csv" name none. A stem with any non-ASCII letter names none, and so does a
    name containing ``/`` or ``\\``: the name is the file's own base name, never cut at a
    separator.
    """
    if not file_name or "/" in file_name or "\\" in file_name:
        return None  # read whole: on Linux "Suez\\hormuz.csv" is one name, not Suez's folder
    stem = file_name[: -len(".csv")] if file_name.lower().endswith(".csv") else file_name
    if not stem.strip() or any(c.isalpha() and not c.isascii() for c in stem):
        return None  # a non-ASCII letter is a word Polyberg cannot read, like "-oil"
    return _FILE_NAMES.get(_letters(stem))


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
    chart: str | None = None  # a chart file's chokepoint (named by its file name); None: table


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


def parse(content: str, *, today: str, file_name: str | None = None) -> Parsed:
    """Every tracked row of the file, or ``FileRejected`` naming the first bad line.

    ``file_name`` matters only for a chart file, whose chokepoint it names.
    """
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
        return _parse_chart(reader, header, today, file_name)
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
    except csv.Error as error:
        raise _csv_rejected(reader.line_num, error) from None
    return parsed


def _parse_chart(reader, header: list[str], today: str, file_name: str | None) -> Parsed:
    """A chart file's rows for the chokepoint its file name gives (M08).

    ``cargo`` and ``total`` are derived on days where all five types have a value, and the
    file's own 7-day moving average must equal the mean of the derived totals wherever the
    file holds the seven days it covers. That check is what makes the derived total
    PortWatch's total rather than an assumption.
    """
    key = chart_chokepoint(file_name)
    if key is None:
        raise ChartDownload(CHART_DOWNLOAD)
    columns: dict[str, int] = {}
    for i, name in enumerate(header):
        normal = name.strip().lower()
        if normal in _CHART_READ and normal in columns:
            raise FileRejected(f"The header names the {normal} column twice")
        columns.setdefault(normal, i)
    if CHART_MEAN not in columns:
        raise FileRejected(
            "Line 1: the chart file has no 7-day moving average column, which Polyberg needs to "
            "check the vessel counts"
        )
    parsed = Parsed(chart=key)
    seen: dict[str, Row] = {}
    means: list[tuple[int, str, Fraction]] = []  # (line, date, published 7-day mean), every row
    totals: dict[str, int] = {}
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
            day = _date(record[columns["datetime"]], line)
            if day > today:
                raise FileRejected(f"Line {line}: the date is after today")
            values: dict[str, int] = {}
            for column, category in CHART_TYPES.items():
                cell = record[columns[column]].strip()
                # Checked before the 0..MAX_COUNT rule, so tonnes get the capacity message
                # whatever their width or zero padding.
                if _DIGITS.match(cell) and _above(cell, CHART_MAX_COUNT):
                    raise FileRejected(f"Line {line}: {CAPACITY_CHART}")
                value = _count(cell, line, column)
                if value is not None:
                    values[category] = value
            if len(values) == len(CHART_TYPES):
                values["cargo"] = sum(v for c, v in values.items() if c != "tanker")
                values["total"] = values["cargo"] + values["tanker"]
            mean = _mean_cell(record[columns[CHART_MEAN]], line)
            if mean is not None:  # a duplicate row's mean is checked too
                means.append((line, day, mean))
            earlier = seen.get(day)
            if earlier is not None:
                if earlier.values != values:
                    raise FileRejected(
                        f"Line {line}: {key} {day} appears twice with different values"
                    )
                continue
            version = hashlib.sha256(repr((key, day, sorted(values.items()))).encode()).hexdigest()
            row = Row(key, day, values, version)
            seen[day] = row
            if "total" in values:
                totals[day] = values["total"]
            parsed.rows.append(row)
            parsed.latest = max(parsed.latest or day, day)
    except csv.Error as error:
        raise _csv_rejected(reader.line_num, error) from None
    for line, day, mean in means:
        week = [totals.get(d) for d in _week(day)]
        if (
            len(week) == 7
            and None not in week
            and abs(Fraction(sum(week), 7) - mean) > CHART_TOLERANCE
        ):
            raise FileRejected(
                f"Line {line}: the 7-day moving average does not match the vessel counts"
            )
    return parsed


def _mean_cell(text: str, line: int) -> Fraction | None:
    """The published mean as an exact decimal, so the tolerance is applied exactly."""
    text = text.strip()
    if text == "":
        return None
    if not _MEAN.match(text):
        raise FileRejected(f"Line {line}: the 7-day moving average is not a number")
    return Fraction(text)


def _week(day: str) -> list[str]:
    """The day and the six before it; fewer near the start of the calendar, so never checked."""
    first = date.fromisoformat(day)
    try:
        return [(first - timedelta(days=i)).isoformat() for i in range(7)]
    except OverflowError:
        return []


def _above(digits: str, cap: int) -> bool:
    """Whether an ASCII digit string of any width or padding is above ``cap``."""
    digits = digits.lstrip("0")
    width = len(str(cap))
    return len(digits) > width or (len(digits) == width and digits > str(cap))


def _csv_rejected(line: int, error: csv.Error) -> FileRejected:
    """The reader's error as a fixed message naming the line; never the cell's text."""
    if "field larger than field limit" in str(error):
        return FileRejected(
            f"Line {line}: a value is longer than {csv.field_size_limit()} characters"
        )
    return FileRejected(f"Line {line}: the row is not valid CSV")
