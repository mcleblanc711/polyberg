+++
title = "PortWatch import: accept the chart download, named by its file name"
+++

## Goal

M07 refused the chart CSV from a chokepoint's PortWatch page because the file does not say
which chokepoint it covers. That download is the one-click export PortWatch offers, as CSV or
XLSX. The labelled "Daily Chokepoints Data" table is harder to get. The user's decision
(2026-12-06) is to import the chart download. The user names each file after its chokepoint,
for example `hormuz.csv`, and Polyberg takes the chokepoint from that file name. The file name
is a label the user chose. Polyberg never infers the chokepoint from the numbers.

The chart layout is
`DateTime, Container, Dry Bulk, General Cargo, Roll-on/roll-off, Tanker, 7-day Moving Average`
and sometimes `Prior Year: 7-day Moving Average`. One row covers one day. The file has no
total. PortWatch defines `n_cargo` as the sum of the four non-tanker types and `n_total` as
`n_cargo + n_tanker`. On every row of four real downloads (Hormuz, Malacca, Panama, Suez; 11,536
checked rows) the file's own 7-day moving average equals the mean of the five types summed.

## Scope

1. **Parser** (`research/observations/portwatch.py`).
   - `parse(content, *, today, file_name=None)`. A file with `portname` is the table and is
     read as before. The file name plays no part in reading a table.
   - **Chart files.** A file without `portname` whose header holds `DateTime` and the five
     vessel-type columns is a chart file. Its chokepoint comes from the file name, through
     `chart_chokepoint(file_name)`:
     - Only the stem's ASCII letters are compared, lower-cased. Case, spaces, `-`, `_`, digits
       and brackets are ignored, so `babElMandeb.csv`, `hormuz (1).csv` and
       `Strait_of_Hormuz.csv` all match.
       A stem with any non-ASCII letter matches nothing, and a name holding `/` or `\` is
       read whole (never cut at a separator) and so matches nothing.
     - The letters must then equal a tracked key (`hormuz`, `bab_el_mandeb`, `suez`, `panama`,
       `malacca`) or a PortWatch name that `CHOKEPOINTS` lists.
     - Any other name, such as `arrivals-of-ships.csv`, is refused with `ChartDownload`. The
       message says to name the file after its chokepoint and lists the accepted names. It
       still mentions the labelled table as the alternative.
   - **Values.** Each of the five types is read as a count, with the same rules as the table.
     `cargo` (the four non-tanker types) and `total` (all five) are derived only on a day where
     all five are present. An empty cell is missing, so that day gets no derived values.
   - **Self-check.** The `7-day Moving Average` column is required. Where a row has a value
     and the file has all five types for that day and the six before it, the value must equal
     the mean of the derived totals, within 1e-6. Otherwise the whole file is refused, naming
     the line. This proves that the derived total is PortWatch's total. It also catches a file
     whose columns are not transit calls.
   - **Capacity chart.** The capacity chart has the same header, with tonnes in the cells. A
     chart cell above `CHART_MAX_COUNT` (5,000) refuses the file with a message that this
     looks like the capacity chart, not transit calls.
   - `Prior Year: 7-day Moving Average` is ignored.
   - Dates, duplicates, the future-date check, strict quoting and row limits are unchanged.
2. **Store.**
   - `import_file` passes the file name to the parser.
   - A chart import records `source = "portwatch_chokepoint_chart"`. A table import keeps
     `portwatch_daily_chokepoints`. So it stays on record which imports carried derived totals.
   - `untracked` is 0 for a chart file.
   - The result adds `chokepoint`: the chart's key, or null for a table.
3. **GUI.**
   - The import dialog accepts several files at once. They import one after another, each in
     its own transaction.
   - The card shows one line per file: the summary for a file that imported, or its refusal.
     One bad file does not stop the others.
   - The download hint explains both formats and the file-name rule.
4. **CLI.** `observations-import` accepts one or more files, imports them in turn, and exits
   non-zero if any file was refused.
5. **Fixtures and docs.**
   - The chart fixtures become importable under a chokepoint file name.
   - Synthetic chart content for a bad 7DMA, a capacity-sized cell and a missing cell is
     built inline in the tests from the real header.
   - The repo is public, so no real IMF rows are committed. `data/portwatch/` is gitignored
     for real downloads.
   - The RESEARCH_WORKFLOW and RESEARCH_STORAGE docs cover the chart import and the new
     source value.

## Out of scope

- XLSX import. It would need a new dependency, and the same export is offered as CSV.
- Choosing a chokepoint in the GUI or CLI other than by file name.
- Any network access to PortWatch.
- Schema or packet changes. `observation_imports.source` is free text, and packets do not
  carry it.
- Changes to the readout. Derived `total` and `cargo` are stored like published ones, so
  every spec scope reads unchanged.

## Acceptance criteria

- `hormuz.csv`, `bab-el-mandeb.csv`, `babElMandeb.csv`, `Strait_of_Hormuz.csv` and
  `hormuz (1).csv`, holding the chart fixture, import as their chokepoint. `arrivals-of-ships.csv`, `oil.csv` and `hormuz-oil.csv` are refused
  with `ChartDownload` and nothing is stored.
- Derived `total` and `cargo` equal the sums. A day with an empty cell stores the cells it has
  and no derived values.
- A 7DMA off by 0.01 on one row refuses the file and names that line. So does a missing 7DMA
  column, or a cell above 5,000 (the capacity chart).
- A table import followed by a chart import of the same days changes no value when the counts
  agree. When they differ, the chart import writes a new vintage.
- A verified Hormuz spec reads out from a chart-only import.
- Table imports are byte-for-byte as before: the existing M06 and M07 tests pass, with only the
  chart-refusal tests rewritten for the new rule.
- The CLI imports several files, prints one summary per file and exits non-zero if any file
  was refused.
- The GUI imports several files and shows a line per file. The renderer test pins the refusal
  text.
- Lint, the Python tests and the GUI test, typecheck and build all pass.
