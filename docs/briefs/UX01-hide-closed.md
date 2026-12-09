+++
title = "Hide closed markets by default in the research workspace"
+++

## Goal

The research sidebar and public search list every stored or found market, including closed
ones. The user said on 2026-12-08 that this clutters the workspace ("I don't need to see closed
markets, especially by default"). In the live workspace, 84 of 339 stored markets have ended:
5 are stored as closed or archived, and the rest are daily Hormuz markets still stored as open
because they were never refreshed after they closed. Search results also include the closed
child contracts of open events.

Hide ended markets by default and let the user show them again with one toggle that is
remembered. Hiding changes what is listed, never what is stored or computed.

## Scope

1. **Ended rule** (`research/models.py`): `is_ended(identification, now)`.
   - True when `lifecycle` is `closed`, `archived` or `inactive`.
   - True when the market is stored as `active` but `trading_end` is more than `ENDED_GRACE`
     (36 hours) before `now`. Gamma end dates can be placeholders: the BoC December 2026
     market ends at 00:00 UTC on the day of a 14:45 UTC announcement, so a plain date check
     would hide it before the decision.
   - The date rule never applies to an `unknown` lifecycle. A missing or unreadable end never
     ends a market, and a far-future end never overflows. A date without a zone is read as UTC.
2. **List** (`research/service.py`, `list`): drop ended markets unless `include_closed` is set
   or one market is named with `market`. Return `hidden_closed`, the number left out.
   `workspace.select` is unchanged, so refresh, packets and project membership still see every
   market. The CLI gains `research list --include-closed`.
3. **Search** (`search`): when `include_closed` is false, drop ended child contracts from
   `markets` and from each event's `contracts`, and return `hidden_closed`. An event's
   `expected_market_ids` stays its full child set, because following an event follows every
   child (a neg-risk event needs all of them). Each event carries `open_market_ids`, counted on
   the full event, in both modes.
4. **Affected** (`research/affected.py`): each reached market carries `lifecycle` and `ended`.
   Ended markets are kept and flagged, not hidden: a resolved market is still evidence on a
   path.
5. **GUI.**
   - A "Show closed" checkbox in the research toolbar, saved in localStorage as
     `polyberg:research.showClosed` (default off). It drives `include_closed` on `list` and
     `search`, and shows the hidden count while it is off.
   - While search results are shown, toggling clears them and re-runs the last query in the
     new mode, and only the newest answer is kept. A failed re-run leaves no results of the old
     mode on screen. A request that finishes after the toggle changed reloads the
     sidebar with the current filters.
   - The sidebar heading says how many closed contracts are hidden. Search results say how many
     were hidden, and an event whose open count differs from its full count shows both.
   - The affected list shows a badge on an ended market (its lifecycle, or "ended" for a stale
     open row).
6. **Docs**: `docs/RESEARCH_WORKFLOW.md`.

## Out of scope

- Hedge default candidates and spec "propose for event" keep closed siblings: they reason over
  a whole neg-risk event.
- The Legacy registry screens already collapse expired rows by date.
- Refreshing stale rows to fix their stored lifecycle; the next refresh does that already.

## Acceptance criteria

- `list` (followed, all saved, project) hides ended markets by default, reports
  `hidden_closed`, and returns them all with `include_closed`; a named market is always listed.
- A market whose end passed less than 36 hours ago is still listed; one past 36 hours is not.
- Search drops ended children but keeps every ID in `expected_market_ids`.
- Affected results flag ended markets and still include them.
- The GUI requests carry `include_closed` only when the toggle is on, and the desktop validator
  accepts them.
- Ruff, pytest, the GUI tests, typecheck and build pass.
