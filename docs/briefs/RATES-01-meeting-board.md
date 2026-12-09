+++
title = "Rate-meetings board: central-bank decision markets by bank and meeting"
+++

## Goal

The user's focus on 2026-12-08 is central-bank rate decisions, starting with the Bank of Canada
announcement of 2026-12-09. They want to see related markets together: if the BoC hikes, how do
the January, March and April BoC markets reprice, and how do the Fed, ECB and Bank of England
curves sit beside it. Today nothing groups markets by bank or meeting, `relationships` is empty,
and the only cross-market logic is `exactly_one` within one meeting.

Add a read-only board, the display slice of RATES-00 M10 and M12, ahead of the families (M09) and
decision-spec (M10) tables that later replace its title reading. It writes nothing and creates no
edge, spec or constraint.

## Scope

1. **Parser** (`research/rates.py`).
   - `bank_of(text)` returns the one bank a text names (`boc`, `fed`, `ecb`, `boe`, `boj`), or
     None for none or several.
   - `parse_rate_bucket(question)` returns bank, bucket key, change bounds in bp (None =
     open-ended) and label. It covers the wordings in the live workspace:
     - BoC "increase/decrease the target for the overnight rate by 25 bps / 50+ bps …" and
       "make no change …";
     - Fed "increase/decrease interest rates by …" and "no change in Fed interest rates";
     - ECB "announce a 25 bps increase …", "announce no change …" and "decrease the deposit
       facility rate by …";
     - BoE "Bank of England increases interest rates by …", "No change in Bank of England’s
       interest rates …" and "decrease the Bank Rate by …".
   - Each wording is matched as a whole sentence (case-insensitive, spaces collapsed), and
     only 25 and 50+ moves map to buckets. The sentence must name its own bank and no other. Anything else (other sizes, decimals, "at least",
     counts, paths, two banks, extra clauses) is None: never guessed.
   - Bank names match in any case, except that the Fed is matched only as "Fed" or "FED" (the
     lower-case word is a verb).
2. **Board** (`rate_board(workspace, project, since, now)`).
   - Reads the project (or followed markets), grouped by event.
   - A meeting is an event whose stored contracts (every stored contract of the event, not only
     those selected) all parse to distinct buckets of one bank. Missing buckets are listed with
     a warning, kept on the last decision when the meeting has ended.
   - One read of the event's stored contracts decides its shape, end and lifecycle (for meetings
     and other markets alike); the cells and listed contracts are the selected ones from that
     same read. The last decision's winner is read from every stored bucket of that meeting,
     so it is found even when the settled contract is outside the project.
   - Meetings are ordered by the parsed instant of their latest contract end. An ended meeting
     without an end date never displaces a dated last decision.
   - Each bucket shows the Yes price of the latest snapshot by retrieval time: the midpoint
     read in that refresh, else the displayed price, and its source. A value the workspace only
     retained from an earlier refresh after a failed read is not a current price. The Yes outcome
     is found in each snapshot's own identification; without one there is no price.
   - Per meeting: the raw sum; `expected_change_bps` on the normalised buckets with 50+ valued at
     ±50 bp (labelled as an assumption); `cumulative_expected_bps` across upcoming meetings (the
     sum of expectations, labelled as not a joint distribution).
   - `since`: each price is compared with the latest snapshot at or before it, with the
     baseline's time, and the expectation and cumulative are given for the baseline too. A market
     with no snapshot by then has no baseline and no delta.
   - Meetings whose contracts have all ended (UX01 `is_ended`) collapse into `last_decision`,
     with the bucket whose Yes price settled at 0.99 or more, read from prices and not the
     official record, and a count of earlier ended meetings.
   - Events that are rate-related but not meeting-shaped are `other_markets` of every bank named
     in the event title or a contract question, with raw prices and deltas; events naming
     several banks, or mixing read and unread contracts, carry a warning. Markets naming no bank
     are left out.
   - `since` must be an ISO 8601 date or date-time (`T` separator, `Z`/`±HH:MM`/no zone) of at
     most 40 characters with real calendar values, hours 00–23, minutes and seconds 00–59 and
     offsets up to ±23:59, in Python and in the desktop validator alike.
3. **RPC and CLI**: `rate_board` (`project`, `since`), `research rate-board --project --since`.
4. **GUI** (`RateBoard.tsx`).
   - **Rate meetings** in the research toolbar opens the board for the selected project. An
     answer is shown only while its project and comparison are still selected.
   - Clicking a price opens that contract, loading it by ID when the sidebar does not list it
     (for example an ended contract with Show closed off). If that load fails, the pane says so
     for that contract instead of showing another. Only the newest open or selection may update
     the pane, even when the same contract is opened twice, and a copy loaded by an earlier open
     never stands in for a later load that is pending or failed.
   - Other-market events list every selected contract, ended ones marked "ended".
   - One table per bank: meetings as rows, the five buckets, Σ (flagged when more than 3 points
     from 1), E[Δ] and cumulative E[Δ]. Clicking a price opens its contract.
   - "Compare with": none, 1 h, 6 h, 24 h or a chosen local time (seeded an hour ago), saved as
     `polyberg:research.boardSince`. Deltas carry their sign as well as their colour.
   - Notes on the source of prices, the raw sum, the assumption and the cumulative.
5. **Docs**: `docs/RESEARCH_WORKFLOW.md`.

## Out of scope

- Official decisions, the meeting calendar and decision specs (M10); families (M09).
- Any joint distribution, conditional model or independence product (M13).
- Constraints or relationships between meetings.
- Price-history event studies (M14); the board compares snapshots only.

## Acceptance criteria

- Every bucket wording above parses; the listed non-bucket questions return None.
- The board orders meetings by end date, shows the raw sum, the normalised expectation and the
  cumulative, prefers the midpoint, and compares with the right baseline snapshot.
- Ended meetings collapse into the last decision; missing buckets and mixed events are listed
  with a warning, never dropped silently. An ended other-market event is hidden unless it carries
  a warning; one that does stays listed, marked "ended".
- The board writes no rows.
- RPC, CLI and the desktop validator accept `rate_board` with `since`, and refuse a bad time.
- Ruff, pytest, the GUI tests, typecheck and build pass.
