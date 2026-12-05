+++
title = "PortWatch import: refuse the unlabelled chart download and say what to download"
+++

## Goal

M06 imports the labelled "Daily Chokepoints Data" CSV. The file people actually download from a
chokepoint's PortWatch page is the chart CSV (`arrivals-of-ships.csv`):
`DateTime, Container, Dry Bulk, General Cargo, Roll-on/roll-off, Tanker, 7-day Moving Average`
and sometimes `Prior Year: 7-day Moving Average`. It does not say which strait, region or canal
it covers, and it has no total. Today the import refuses it with "it has no date column", which
does not tell the user what to do.

The user's decision: keep the labelled table as the only accepted format. Polyberg must not
guess a chart file's chokepoint. When a chart file arrives, the importer refuses it and says
which file to download instead.

## Scope

1. **Parser** (`research/observations/portwatch.py`). Recognise a header that has no `portname`
   and has `DateTime` plus the five vessel-type columns. Refuse it with a fixed message, raised
   as `ChartDownload`, a subclass of `FileRejected`. The message says the file names no
   strait, region or canal, and asks for the "Daily Chokepoints Data" CSV with its `portname`
   column. The capacity chart has the same header and gets the same refusal. A file with
   `portname` is the table, whatever else it carries.
2. **CLI and GUI.** Both show that message unchanged.
   - The Observed data card always shows a hint naming the file to download and the five
     tracked chokepoints.
   - The import summary says how many rows for untracked chokepoints were skipped.
3. **Fixtures.** Synthetic files in the real chart layout: BOM, unquoted and quoted forms, and
   the Prior Year column. The repo is public, so no real IMF rows are committed.
4. **Docs.** RESEARCH_WORKFLOW says which file to download and how to recognise it.
5. **Carried follow-ups.**
   - A GUI test that the Affected panel keeps the newer answer when an older request resolves
     or fails after it. This was the M05 non-blocking item.
   - Explicit UTF-8 for the two remaining implicit-encoding file calls in
     `tests/test_research.py`.

## Out of scope

- Importing the chart layout, choosing a chokepoint for a file, or deriving totals from
  vessel types.
- Any network access to PortWatch.
- Changes to stored data, schema, packets or interface contracts.

## Acceptance criteria

- Both chart fixtures and an inline capacity-chart file are refused with `ChartDownload` and
  the guidance message. Nothing is stored.
- The CLI prints the guidance and exits non-zero.
- Table imports are unchanged, including a table that carries extra chart-like columns.
- The GUI's list of tracked chokepoints matches the parser's `CHOKEPOINTS` (a pytest checks
  this).
- The Affected stale-response tests fail when the panel's `alive` guard is removed.
- Lint, the Python tests and the GUI test, typecheck and build all pass.
