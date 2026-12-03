+++
title = "PortWatch observations with vintages, read against verified specs"
+++

## Goal

Ingest IMF PortWatch daily chokepoint transit data into the research workspace without ever
overwriting a revised value. Then show, for each verified measurement spec (M04), where the
observed series stands against the threshold. Read-only, with no forecasting. Background:
"Observables" in `docs/RESEARCH_ARCHITECTURE.md`.

## Scope

1. **Spike first.** Record the findings in `docs/RESEARCH_STORAGE.md` before writing the
   adapter.
   - Confirm PortWatch's public daily chokepoint data endpoint (it is believed to be an ArcGIS
     feature service behind portwatch.imf.org), its terms of use, its field names (chokepoint
     identifier, date, transit calls by vessel type), its update cadence and how revisions
     appear.
   - Capture real responses, trimmed, as test fixtures.
   - If the endpoint or terms make automated reads inappropriate, stop. Report back in place of
     building the adapter.
2. **Storage schema 7: `observations`.** Append-only by trigger. Columns:
   - `observable_key`, `observation_date`, `metric`, `vessel_category`, `value`;
   - `retrieved_at`;
   - `first_seen_at`: when Polyberg first saw this exact value, not when the source published
     it;
   - `source_url`, `source_version` (the service's edit date or ETag when available,
     otherwise a hash of the row).

   A changed value for the same key, date, metric and vessel category is a new row; earlier
   rows stay. Views: "latest value per date" and "all vintages for a date".
3. **Adapter `research/observations/portwatch.py`.**
   - Use the shared GET-only `polyberg.http` client and fixed host allowlists, with field
     allowlists and range checks (nonnegative integers; dates inside the requested window).
   - Upstream errors become fixed messages, following `research/venues/`.
   - Map chokepoints to the M04 `observable_key`s: Hormuz, Bab el-Mandeb, Suez, Panama,
     Malacca.
   - Network reads finish before the write transaction. A refresh with no changes writes only
     a retrieval record.
4. **Operations.** Wire `observations-refresh` (by observable key and date range, capped at 400
   days) and `observations` (series and vintages) through `service.py`, `cli.py` and
   `gui/src/shared/research.ts`.
5. **Spec read-out.** For each verified, non-stale spec on an observable with data, a read-only
   status:
   - the observed aggregate so far over the spec window (for example the weekly sum to date, or
     the highest 7-day mean so far);
   - the threshold, days elapsed and remaining, and missing dates;
   - whether the condition is already met;
   - for `sticky_first_qualifying` specs, whether any *vintage* ever met it;
   - a flag when a later vintage changed a value inside the window.

   This status is plain arithmetic on stored rows. No projection or forecast.
6. **GUI.** An "Observed data" card on the market Overview for markets with a verified spec:
   - a hand-written SVG series with the threshold line and window shading (reuse
     `research/chart.ts`);
   - the spec read-out;
   - a revisions badge.

   A refresh button calls `observations-refresh`.
7. **Packets.** If M05 has landed, add `## Observed data` to packet v2 context: per spec, the
   read-out and the latest values with `first_seen_at`. v1 stays unchanged.
8. **Docs.** `RESEARCH_STORAGE.md` (schema 7, spike findings), `RESEARCH_WORKFLOW.md`, and a
   README bullet and screenshot.

## Out of scope

- Forecasting of any kind: trailing averages as predictions, bootstrap, regression, regime or
  survival models, Monte Carlo.
- AIS, satellite or commercial shipping data. Carrier and insurance advisories stay as manually
  entered research sources.
- Scheduled or background refresh. Refresh is manual.
- Correlation or lead-lag estimation across routes.

## Acceptance criteria

- The spike findings are written down. Fixtures are real, trimmed responses with no account or
  personal data.
- **Revisions.** Refreshing a fixture in which one date's value changes keeps both rows. The
  latest view shows the new value; the vintage view shows both, each with its own
  `first_seen_at`.
- **Read-outs.** For a weekly `SUM` spec and a `MAX_ROLLING_MEAN` spec, the read-out matches
  hand-computed values, including missing dates and an already-met condition.
  - A `sticky_first_qualifying` spec reports "met" when an earlier vintage qualified and a later
    revision dropped below the threshold.
- Malformed rows, out-of-range values and unexpected hosts are rejected, with fixed messages.
- Migration 7 rollback and reopen tests pass. The isolation tests pass. Packet v1 is
  byte-identical.
- Lint, the Python tests and the GUI test, typecheck and build all pass.
