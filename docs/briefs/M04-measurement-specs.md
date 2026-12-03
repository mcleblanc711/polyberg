+++
title = "Measurement specs, shared observables and maritime derivations"
+++

## Goal

Make resolution rules machine-readable for the quantitative maritime markets, so separate
contracts are understood as transformations of one underlying series. Derive verified
implications between them, and the M03 constraints then use these automatically. Example: a
seven-day transit total ≥ 22 implies a daily peak ≥ 4. Background: "Observables" in
`docs/RESEARCH_ARCHITECTURE.md`.

## Scope

1. **Storage schema 5: `measurement_specs`.** Append-only by trigger, like the other versioned
   research tables. Each change is a new row; the latest row per market is current. Columns:
   - `spec_id`, `market_id`, `observable_key` (for example `portwatch:hormuz:transit_calls`).
   - `aggregation`: `SUM`, `MAX`, `MIN`, `MEAN`, `ROLLING_MEAN_ON`, `MAX_ROLLING_MEAN` or
     `FIRST_PASSAGE_BY`.
   - `window_start`, `window_end` (dates, inclusive), `rolling_days` (for rolling means).
   - `operator` (`>=`, `>`, `<=`, `<`, `between`), `threshold`, `band_low`, `band_high`.
   - `rounding` (nullable).
   - `revision_policy`: `final_published`, `sticky_first_qualifying` or `unknown`.
   - `vessel_scope` (free text, for example "container, dry bulk, ro-ro, general cargo,
     tanker").
   - `rules_version_id` and `rules_sha256`, which must match the market's current rules
     version, plus `rule_quote`: the exact span of rule text the spec reads.
   - `status`: `proposed`, `verified` or `rejected`. Plus `source` (`parser:<name>` or
     `manual`), `created_at` and `note`.
   - A spec whose `rules_sha256` no longer matches the market's latest rules version is
     **stale**. A stale spec is reported as stale and never counts as verified, even if its
     status says verified.
2. **Parser `research/specs/portwatch.py`.** It is deterministic (no model call) and proposes
   specs from a market's verbatim rules text for the PortWatch families actually listed:
   - weekly transit-call totals and bands ("total number of transit calls … for all days from
     A through B, inclusive") → `SUM` over [A, B] with the band or threshold;
   - 7-day moving average ≥ X "for any date between market creation and D" →
     `MAX_ROLLING_MEAN`, `rolling_days = 7`. The window starts at the market's creation date
     from the stored identification or trading start; if that is unknown, leave it null and
     add a warning;
   - 7-day moving average on a specific date → `ROLLING_MEAN_ON`;
   - single-day transit thresholds ("on any day by D") → `MAX` over the window;
   - `revision_policy`: the sentence "Revisions … will not disqualify a previously published
     data point" → `sticky_first_qualifying`; otherwise `unknown` unless the text is explicit.

   Recognise the chokepoint name for the `observable_key`, starting with Hormuz, Bab el-Mandeb,
   Suez, Panama and Malacca. Text the parser cannot read fully gives *no* proposal plus a
   reason; never a partial guess. Parsed specs are always `proposed`.
3. **Operations.**
   - `spec-propose` (run the parser for a market or event);
   - `spec-set` (manual entry or edit, which creates a new row);
   - `spec-verify` and `spec-reject`;
   - `specs` (list for markets, with stale flags);
   - `observables` (markets grouped by `observable_key`).

   Wire them through `service.py`, `cli.py` and `gui/src/shared/research.ts` with strict
   allowlists.
4. **Derivations `research/derive.py`.** These apply only to pairs of **verified, non-stale**
   specs with the same `observable_key`, the same `vessel_scope`, the same `rounding` and the
   same, known `revision_policy`. Otherwise, return the reason no inference was made. Rules,
   each a separate named function:
   - same aggregation and window, `>=` with a higher threshold ⇒ the lower threshold;
   - `FIRST_PASSAGE_BY` or `MAX_ROLLING_MEAN` with window A ⊆ window B, same threshold ⇒ B.
     Window containment matters: markets created later start later;
   - `SUM` over an n-day window ≥ s ⇒ `MAX` over the same window ≥ ⌈s/n⌉, for nonnegative
     integer counts;
   - `MAX` over W′ ⊆ W ≥ m ⇒ `SUM` over W ≥ m;
   - a band whose lower bound is ≥ t ⇒ the `>=` t threshold on the same aggregation and window;
   - `ROLLING_MEAN_ON` date d ≥ x ⇒ `MAX_ROLLING_MEAN` over a window containing d ≥ x. This
     needs a known rounding.

   Mean-type rules refuse when `rounding` is unknown. Results are stored in `relationships` as
   `implication` with an explanation `derived:<rule>:<spec_id>,<spec_id>` and `verified_at`
   set. A derived relationship is removed (unverified, with history) as soon as either spec
   stops being verified or goes stale. If the user already has an `implication` for the same
   pair, leave theirs untouched and report the derivation as confirming it; never overwrite
   user text. `build_constraints` (M03) needs no change beyond reading them.
5. **GUI.**
   - **Rules sub-tab:** the current spec with its status, stale flag and rule quote; Propose /
     Edit / Verify / Reject actions; a manual form for anything the parser declines.
   - **Relationships sub-tab:** derived implications show their rule and spec IDs.
   - **Shared observables:** a small list of sibling markets on the same `observable_key` in
     the Overview or Relationships sub-tab.
6. **Docs.** `RESEARCH_STORAGE.md` (schema 5), `RESEARCH_WORKFLOW.md` (operations and the
   verification workflow), and a README bullet and screenshot.

## Out of scope

- Fetching PortWatch data (M06). M04 reads rules only.
- Non-maritime parsers: elections, central banks, CPI. Manual `spec-set` covers them.
- A solver over daily paths or over more than two specs at once.
- Model-based extraction.
- Packet changes (M05).

## Acceptance criteria

- **Fixtures** are the real Gamma rule texts for each supported family, copied into tests with
  invented IDs.
  - Each parses to the expected spec, with `rule_quote` an exact substring of the rules.
  - A deliberately altered text that the parser cannot fully read yields no proposal and a
    reason.
- **Weekly total versus daily peak.** Verified `SUM` ≥ 22 and `MAX` ≥ 4 specs on the same
  Hormuz week derive the implication. `scenarios` for the pair then has three scenarios, not
  four: {sum YES, max NO} is excluded.
  - The `hedge` / `scenarios` output reports `guaranteed_arbitrage` only when fake book prices
    make the minimum net positive. With other prices it does not.
- **Nested deadlines.**
  - Two `MAX_ROLLING_MEAN ≥ 60` specs, the first window inside the second, derive first ⇒
    second, and the impossible combination is excluded.
  - Windows that are not nested, different revision policies, or different vessel scopes
    derive nothing and say why.
- **Stale specs.** A rules change (a new rules version) makes the spec stale and removes its
  derived implication. Re-verifying restores it.
- Migration 5 rollback and reopen tests pass. Packet v1 is byte-identical. The isolation tests
  still pass.
- GUI tests for the new operations' validation and for the Rules sub-tab's spec rendering.
- Lint, the Python tests and the GUI test, typecheck and build all pass.
