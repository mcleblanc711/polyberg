+++
title = "Rate decisions, elections and shipping: Bank of Canada monetary-policy vertical (assessment)"
+++

Status: **for review**. This document is the first deliverable of the vertical: an
architecture and feasibility assessment, proposed data model, source audit, statistical
methodology and phased backlog. Nothing below is built yet. Each backlog item gets its own
brief in the M01 format and goes through the milestone-review loop only after this assessment
is accepted.

Written 2026-12-08, the day before the Bank of Canada (BoC) decision of 2026-12-09.

## Goal

Focus the research workspace's relationship graph and related-markets features on three
market families: **interest-rate decisions**, **elections** and **shipping**. Add a
monetary-policy vertical that combines three capabilities, starting with the Bank of Canada and
built so that other central banks can follow:

1. **Institutional forecast intelligence.** Collect immutable vintages of BoC forecasts from
   RBC, Scotiabank, TD, BMO, CIBC, National Bank and Desjardins, and evaluate them
   historically.
2. **Conditional monetary-policy forecasting.** Model the statistical dependence between
   consecutive decisions.
3. **Prediction-market intelligence.** Compare calibrated forecasts with Polymarket prices,
   study repricing, and find hypothetical hedges and discrepancies.

It remains research only. `execution_allowed` stays `false`, nothing places or sizes an order,
and positions stay hypothetical.

## Decisions taken (2026-12-08)

1. **Scoring lives in polyberg-prophet.**
   - polyberg captures forecast vintages and official decisions, and exports them through a
     pinned contract.
   - prophet scores them in a new **official-series ground-truth tier**. That needs an
     amendment to prophet's invariant 1 (market resolution only), made in prophet's own PR.
     The new tier is never mixed into market-resolution scores.
   - Meeting-specific calls ("hike 25 bp on Dec 9") already fit prophet as it is: they are
     claims about a binary Polymarket bucket market, with `p_market_at_post` as the reference.
2. **Statistical modelling is allowed, with guardrails.**
   - This lifts "probabilistic inference" from *Deliberately not built* in
     `docs/RESEARCH_ARCHITECTURE.md`.
   - Standard library only: transition counts with a stated smoothing, and n shown on every
     number.
   - Model output reaches the scenario engine only when the user adopts it as
     `scenario_probabilities` in a hedge study. **It never becomes a constraint.**
3. **Forecast capture is assisted and manual.**
   - Bank documents are read and transcribed: numbers, URL, publication date, content hash and
     the exact quote.
   - The transcribed rows are committed as evidence under `data/evidence/rates/`, with each
     publisher cited on every row. The bank documents themselves are not stored. The working
     research database stays local under the gitignored `data/research/`.
4. **Elections family scope:** Canadian federal, Canadian provincial, US and other
   international.

## Phase 0: what was captured before the decision

The capture was taken on 2026-12-08 around 12:30 UTC, with refreshes at about 18:55 UTC. The
working copy is in the local research workspace; the evidence is committed in
[`data/evidence/rates/2026-12-08/`](../../data/evidence/rates/2026-12-08/README.md) (forecast
rows, survey tables, the official change series, every Polymarket quote and price history of
the day, and the frozen packet, with SHA-256 sums). No code changed.

**Research project `rate-decisions`** (30 markets):
- four BoC events: Dec 991303, Jan 1280517, Mar 1280528, Apr 1495537;
- two Fed reference events: Dec 770450, Jan 770451;
- a fresh quote snapshot of every outcome, and the full price history of the 20 BoC markets;
- an immutable v2 packet (`packet_snapshots`, `selection = project:rate-decisions`).

**`data/research/rates/2026-12-08/`:**
- **Valet data:** V39079 (business-daily target rate, 4,585 observations) and B114039
  (change-only target series, 35 changes since 2009-04-21).
- **MPS Q3-2026:** the HTML page, with tables 2.1 and 2.2 transcribed to CSV.
- **`forecast_vintages.csv`:** 30 rows from 11 documents, in the proposed import format. Each
  row carries its URL, publication date and precision, content SHA-256, capture mode and
  exact quote. BMO is recorded as *missing*: no current note was found.

Lessons from that capture feed into the data model below:

- **Forecasts are not all dated targets.**
  - Two Scotiabank pieces published the same day disagree on the terminal rate: "3½% or
    higher" in the Global Week Ahead against a "3.25% peak in early 2027" base case. Both are
    *cycle-peak* forecasts without a dated target.
  - A *lean* ("we've leaned toward … another hike in December") is not a point forecast.
- **Some sources are explicitly probabilistic.** Scotiabank gives a 30% probability that the
  policy rate is at or above 4% at the end of 2027.
- **Some numbers look like probabilities but are not.** The Reuters poll's "24 of 30" is a
  share of respondents, and the MPS quartiles show dispersion across respondents.
- **Secondary sources are common.** TD Securities and CIBC calls were reachable only through
  news write-ups. TD Securities (strategists) and TD Economics are different sources with
  different calls: on Oct 28 TD Economics expected the next hike in Q1-2027.
- **A file at a stable URL can be stale.** National Bank's fixed-income monitor URL still
  served the September 2026 issue, which predates the October hike.

## Feasibility verdict

**Feasible** on the existing SQLite workspace, the standard library and Pydantic, with no new
dependencies. By value:

| Capability | Near-term value | Main limit |
| --- | --- | --- |
| Official decisions + decision specs (automatic met/not-met readouts) | High | Needs a curated meeting calendar, since a rate series cannot show holds |
| Immutable vintage capture | High: it cannot be reconstructed later without hindsight risk | Manual effort, about 8 meetings × 7 banks a year |
| Market vs MPS vs banks comparison per meeting | High | MPS is quarterly; there is no free OIS |
| Conditional decision model | Medium | About 200 decisions since FAD dates began in Dec 2000; regime cells are thin |
| Institutional accuracy rankings | Low for a year or more | Small n; archive backfill is lower trust |
| LLM incremental-value study | Later | Needs a forecasting harness (whiskeyjack-style) and many resolved questions |

## Audit facts (verified 2026-12-08)

### Polymarket rate-decision markets

**BoC.** Four negRisk events, each with five binary markets over the *change* in the target
rate (−50+ bp, −25 bp, no change, +25 bp, +50+ bp), never the level.
- Prices at capture (Yes midpoints, approximate):
  - Dec: +25 at 0.97.
  - Jan: hold 0.57, +25 0.38.
  - Mar: hold 0.67, +25 0.31.
  - Apr: hold 0.66, +25 0.21.
- There are **no BoC path, count or year-end markets**. Cross-meeting relationships among the
  BoC markets are therefore purely statistical.

**Other banks.** The Fed, ECB, Bank of England and Bank of Japan decision events use the same
five-bucket structure, with bank-specific wording such as "deposit facility rate", "Bank Rate"
and "uncollateralized overnight call rate". One parser family can cover them. The Fed also has
a count market ("How many Fed rate cuts in 2026?", event 51456), which *is* a deterministic
function of its meeting outcomes.

### Repository

**Reusable as is:**

| Piece | Location | Use |
| --- | --- | --- |
| `exactly_one` for complete neg-risk events | `research/constraints.py` | Rate buckets within a meeting |
| Scenario engine | `scenarios.py` | Classification of hedges |
| Hedge explorer | `research/hedging.py` | Its optional user probabilities, validated in `_probabilities`, are the one entry point for model output |
| Follow/refresh snapshots | `research/workspace.py` | Market capture |
| Price history | `research/history.py` | Market capture |
| Packet v2 context | `research/context.py` | Grows an opt-in section |

**Reusable as a pattern:**

| Pattern | Location |
| --- | --- |
| Spec propose/verify/stale lifecycle, `rule_quote` exact-substring check, `identity_hash` | `research/measurement.py` |
| Append-only `_immutable()` triggers and numbered `MIGRATIONS` | `research/storage.py` |
| `observations` vintage semantics (`first_seen_at`, `source_version`, `observation_latest`) | `research/observations/` |
| Derivation ownership (`relationships.derivation`) | `research/derive.py` |

**Not reusable as is:**
- `observations` is PortWatch-locked: its `metric`, `vessel_category` and non-negative
  integer checks.
- `measurement_specs.aggregation` and `operator` do not describe a discrete decision bucket.
  New tables are cleaner than rebuilding these.
- Rebuilding a table in SQLite to relax a CHECK risks the append-only triggers.

**Sibling repositories:**

| Repository | Relevant content | Use |
| --- | --- | --- |
| **polyberg-prophet** | Per (source × topic) beat-market rate with Beta-Binomial shrinkage, `p_market_at_post` as-of lookup, append-only scoring | Its sources are X accounts, outcomes are binary and resolved by markets only, and its scope excludes elections. The official-series tier and an institution source type are new there. Note: prophet depends on polyberg-core, contrary to its own "self-contained" rule; that is for prophet to settle. |
| **polyberg-core** | `summarize_beta_binomial` and `brier_decomposition` | Prophet-side scoring. Has no market-family enum; the closest is `ThesisBucket`, which has no rates bucket. |
| **fedarbscanner** (standalone scripts) | Bucket-label parser and path enumeration from per-meeting distributions to count and year-end distributions | Ideas worth copying (not importing). Its paths treat meetings as **independent**, which this vertical must not do. |
| **whiskeyjack-bot `docs/SOURCE-ALPHA.md`** | Separates *exposure*, *declared use*, *influence* (forecast change when a source is removed) and *value* (proper-score change); random-subset ablation with a noise floor, bootstrap over posts and BH-FDR; continuous log scoring in `scoring.py:score_continuous` | The later LLM-contribution study |

**No hits anywhere** for Bank of Canada, BoC, CORRA, OIS, Valet, any of the seven banks, or
"Market Participants Survey".

## Families and the relationship graph

### The family

A typed **family** goes on the *event*, with a free **subject**:

| Family | Subject examples |
| --- | --- |
| `rate_decision` | `boc`, `fed`, `ecb`, `boe`, `boj` |
| `election` | `ca-federal`, `ab-provincial`, `bc-provincial`, `us-federal`, `intl:<iso>` |
| `shipping` | `hormuz`, `bab_el_mandeb`, `malacca`, `panama`, `suez` |

How it works:
- **Proposed** by deterministic title rules, never by a model, and **confirmed** by the user.
  This is the same propose/verify shape as specs; an unconfirmed family is shown as a
  proposal.
- Drives:
  - discovery presets per family;
  - a GUI family filter;
  - grouping in `affected` and in packet v2 `related_markets`.
- A market can relate across families, but grouping and presets are per family.
- The family enum lives in polyberg until prophet consumes it (the CLAUDE.md "≥ 2 repos" rule
  for polyberg-core).

### Edges by family

There are **no new edge kinds**. The existing 12 kinds and their fixed classes are kept.

| Family | Deterministic (constrain once verified or derived) | Statistical / hypothesis (context only) |
| --- | --- | --- |
| rate_decision | Within one meeting: `exactly_one` from the neg-risk event (exists). Path, count, year-end and "by-date" markets: a new derive rule, **`decision_path`**, combines verified decision specs with the official starting level. Example: "Dec +50+ bp ⇒ end-2026 rate ≥ 3.00%" when Dec is the last 2026 meeting and the start is 2.50%. | Consecutive meetings of one bank: `correlated`, annotated with the conditional model's numbers (with n). Across banks (BoC↔Fed): `correlated` or a `causal` hypothesis. |
| election | Winner events: `exactly_one`. Candidate ⇒ party wins: user-verified `implication`. Count markets ("how many of 6 by-elections will the Liberals win"): a derived **SUM** over per-riding winner markets, analogous to PortWatch `sum_to_max`, with bounds as implications. Seat-threshold specs: majority ⇒ most seats. | Polls, momentum, turnout: context. Election ⇒ policy: `causal` hypothesis. |
| shipping | Existing PortWatch specs and the five derive rules. Only the family tag is new. | Disruption ⇒ freight or oil: `causal` hypothesis. |
| cross-family | None. | Shipping disruption → oil → CPI → BoC hikes, and an election → fiscal path → rates: `causal` hypothesis edges, shown as research questions. |

`decision_path` needs care with the open-ended **50+** buckets: a 50+ move gives only a lower
bound on the level, so only the implications that a bound proves are derived.

## Proposed data model

These are new tables (migrations 8 and up). **Existing tables are not altered.** Every table is
append-only through `_immutable()`, the latest row wins where a row can be superseded, and every
change is a new row.

**Units:**
- Rates are **integer basis points**. `level_bps` (an absolute rate, e.g. 275) and
  `change_bps` (a move, e.g. +25) are separate quantities and never share a column without a
  `quantity` discriminator.
- Probabilities are floats in [0, 1] and appear only where a source states a probability.

### Families

```
event_families(
  row_id INTEGER PRIMARY KEY, event_id TEXT NOT NULL REFERENCES events(event_id),
  family TEXT NOT NULL CHECK(family IN ('rate_decision','election','shipping')),
  subject TEXT NOT NULL,                       -- 'boc', 'ca-federal', 'hormuz', ...
  status TEXT NOT NULL CHECK(status IN ('proposed','confirmed','rejected')),
  assigned_by TEXT NOT NULL CHECK(assigned_by IN ('rule','user')),
  rule TEXT, assigned_at TEXT NOT NULL)
```

### Official central-bank data

```
cb_meetings(                                    -- official schedule: holds exist as rows
  row_id INTEGER PRIMARY KEY, bank TEXT NOT NULL, meeting_date TEXT NOT NULL,
  announced_at_utc TEXT NOT NULL,              -- e.g. 2026-12-09T14:45:00Z
  source_url TEXT NOT NULL, retrieved_at TEXT NOT NULL, status TEXT NOT NULL
  CHECK(status IN ('proposed','verified','rejected')))

policy_decisions(                               -- vintaged like observations
  row_id INTEGER PRIMARY KEY, bank TEXT NOT NULL, meeting_date TEXT NOT NULL,
  level_before_bps INTEGER NOT NULL, level_after_bps INTEGER NOT NULL,
  change_bps INTEGER NOT NULL CHECK(change_bps = level_after_bps - level_before_bps),
  announced_at TEXT NOT NULL, source_url TEXT NOT NULL, source_version TEXT NOT NULL,
  retrieved_at TEXT NOT NULL, first_seen_at TEXT NOT NULL)
```

The `cb_meetings` calendar is curated from the BoC's published schedule and verified by the
user. Valet gives the level; the calendar gives the decision dates, including holds. A decision
row is written only when a meeting is matched to the level series. A meeting with no matching
row is reported, never assumed to be a hold.

### Decision specs

These are the rate-market counterpart of measurement specs.

```
decision_specs(
  spec_id INTEGER PRIMARY KEY, market_id TEXT NOT NULL REFERENCES markets(market_id),
  bank TEXT NOT NULL, meeting_date TEXT NOT NULL, quantity TEXT NOT NULL
  CHECK(quantity IN ('change_bps','level_bps')),
  low_bps INTEGER, high_bps INTEGER,           -- inclusive; NULL = open-ended (e.g. +50 or more)
  rules_version_id INTEGER NOT NULL REFERENCES rules_versions(rules_version_id),
  rules_sha256 TEXT NOT NULL, rule_quote TEXT NOT NULL, identity_sha256 TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('proposed','verified','rejected')),
  source TEXT NOT NULL, created_at TEXT NOT NULL, note TEXT)
```

The stale and verify semantics are identical to `measurement_specs`: a rules change or an
identity change makes a spec stale. The parser covers the five-bucket wording of each bank.
Parser fixtures use invented text in the real sentence shapes, as for PortWatch; the committed
evidence capture is for checking the research, not test input.

### Forecast vintages

The Phase 0 CSV is this model flattened.

```
forecast_sources(source_key TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN
  ('institution','survey','consensus','market','naive','model')), name TEXT NOT NULL,
  parent TEXT)                                 -- 'td_securities' and 'td_economics' are distinct

forecast_documents(
  doc_id INTEGER PRIMARY KEY, source_key TEXT NOT NULL REFERENCES forecast_sources,
  title TEXT NOT NULL, url TEXT NOT NULL, published_at TEXT NOT NULL,
  published_precision TEXT NOT NULL CHECK(published_precision IN ('minute','day','month')),
  captured_at TEXT NOT NULL, content_sha256 TEXT NOT NULL,
  capture_mode TEXT NOT NULL CHECK(capture_mode IN ('live','secondary','archive','manual')),
  archive_url TEXT, note TEXT)

forecasts(
  forecast_id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL REFERENCES forecast_documents,
  bank TEXT NOT NULL,
  target_kind TEXT NOT NULL CHECK(target_kind IN
    ('meeting','quarter_end','year_end','annual_avg','cycle_peak')),
  target TEXT,                                 -- '2026-12-09', '2027Q1', '2027'; NULL for an undated peak
  quantity TEXT NOT NULL CHECK(quantity IN ('level_bps','change_bps')),
  statistic TEXT NOT NULL CHECK(statistic IN ('point','lean','lower_bound','median','p25','p75',
    'probability','respondent_share')),
  value_bps INTEGER, probability REAL CHECK(probability BETWEEN 0 AND 1),
  bucket_low_bps INTEGER, bucket_high_bps INTEGER, n_respondents INTEGER,
  quote TEXT NOT NULL, note TEXT)
```

**Derived `usable_at`.** This is the earliest time a forecast can be said to have been public:

| Case | `usable_at` |
| --- | --- |
| Live capture with minute precision | `published_at` |
| Date-only publication | the conservative **end of that day** in the publisher's time zone |
| Month-only publication | the end of the month |
| `archive` capture | the archive snapshot time |
| Any case | never earlier than `published_at` |

A live capture made after the target was decided is still stored, but it is ineligible for that
target.

### Model runs and the export

```
rate_studies(study_id INTEGER PRIMARY KEY, bank TEXT NOT NULL, inputs TEXT NOT NULL,
  result TEXT NOT NULL, result_sha256 TEXT NOT NULL, computed_at TEXT NOT NULL, note TEXT)
```

This is shaped like `hedge_studies`: canonical inputs (the history window, the Dirichlet α, the
conditioning, the data `as_of`) and the result as computed.

**Export contract.** `institutional_forecasts_export.json` v1 holds sources, documents,
forecasts, decisions, meetings and `usable_at`. It is pinned in `docs/INTERFACE_CONTRACT.md`
and is the only input prophet reads. Decision specs and market prices are exported only as
public identifiers and quotes.

## Source availability audit

| Source | Access | Format | History | Terms | Automation | Trust tier |
| --- | --- | --- | --- | --- | --- | --- |
| BoC Valet API (V39079, B114039, CORRA) | Public GET, JSON | Series | V39079 from 2009-04-21; B114039 changes from 2009; older history via other series | Free reuse with attribution; respect rate limits | **Automated adapter**, GET only, through `polyberg.http` | Official |
| BoC meeting schedule (FAD dates, 09:45 ET) | Bank web pages | HTML | Dec 2000 onward | As above | **Curated** YAML/CSV, user-verified | Official |
| BoC Market Participants Survey | Bank web page per quarter | HTML tables, no CSV | Quarterly | As above | Parser for tables 2.1 and 2.2, run on a user-supplied URL | Official survey. 2.1 = dispersion across respondents; 2.2 = average probabilities |
| RBC Economics (Financial Markets Monthly / Monthly Forecast Update) | Public | HTML + PDF, quarter-end table | Monthly | Publisher copyright; cite on every row | Assisted manual | Institution, live |
| Scotiabank (Global Week Ahead, Insights & Views, Capital Markets Special Reports) | Public | PDF | Weekly / ad hoc | Publisher copyright; cite on every row | Assisted manual | Institution, live |
| TD Economics / TD Securities | Public (Economics); Securities mostly through news write-ups | HTML; secondary | Per decision | Publisher copyright; cite on every row | Assisted manual | Live / **secondary** |
| BMO Economics | Public site, not retrieved this time | HTML / PDF | — | Publisher copyright; cite on every row | Manual | Missing on 2026-12-08 |
| CIBC Economics | Primary note not retrieved; secondary write-up | HTML | — | Publisher copyright; cite on every row | Manual | Secondary |
| National Bank (Monthly Fixed Income Monitor, Market View) | Public PDF at stable URLs | PDF | Monthly / ad hoc | Publisher copyright; cite on every row | Assisted manual. **Watch stale files at stable URLs** | Institution, live |
| Desjardins (Weekly Commentary / BoC previews) | Public | HTML + PDF | Weekly | Publisher copyright; cite on every row | Assisted manual | Institution, live |
| Consensus polls (Reuters; consensus columns in bank tables) | News / bank tables | Text | Per decision | Copyright | Manual citation only | Consensus, secondary |
| OIS / CORRA futures (Montréal Exchange CRA) | Licensed or exchange data | — | — | Not free for redistribution | **Gap**: manual entry with a quote, or a licensed feed later | Market |
| Wayback Machine snapshots of bank pages | Public | Archive | Varies | Archive terms | Manual backfill | **Archive**: lower trust, reported separately |
| Polymarket | Public Gamma / CLOB / Data API | Existing adapters | Market lifetime | Existing | Existing | Market |
| Naive benchmarks (no change; repeat last move; unconditional frequencies) | Computed | — | Full | — | Computed | Benchmark |

## Statistical methodology

### Leakage controls (all capabilities)

- **Eligibility.** A forecast counts toward a decision only if `usable_at < announced_at` of
  that meeting.
  - The horizon is `announced_at − usable_at` for meeting targets, and the time to the period
    end for quarter-end and year-end targets.
- **Archive vintages** (Wayback backfill) are reported separately and never pooled with live
  vintages without a label.
- **Regimes.** The regime used to *condition* a model must be computable at the time, from
  data known then: the direction of the last move, and CPI against the 1–3% band using the
  release available on that date. Ex-post cycle labels ("easing cycle 2024–25") are used only
  to *stratify reports*.
- **No re-retrieval.** Stored vintages are never re-fetched to "fill in" a field. A changed
  document is a new document row.

### Capability 1: institutional accuracy

This is specified here and computed in prophet from the export.

**Target kinds are never mixed.** Meeting calls, quarter-end levels, year-end levels and cycle
peaks are scored separately.

**Measures by horizon bucket, then by regime:**
- Level forecasts, in bp: mean error (bias, signed), MAE and RMSE.
- Meeting calls:
  - direction hit rate, with a Beta-Binomial shrunk posterior and credible interval (prophet's
    existing method);
  - hit rate for the size of the move.
- **Timing:** the lead time of a source's first correct call of a turning point (first hike
  after holds or cuts, first cut after holds or hikes), against consensus.

**Incremental value against consensus:**
- an encompassing regression of `actual − consensus` on `source − consensus` across
  eligible targets;
- the beat-consensus rate, shrunk;
- consensus is the MPS median when available, otherwise the published poll consensus, and the
  choice is labelled.

**Benchmarks:**
- naive no change;
- naive repeat-last-move;
- MPS median;
- Polymarket-implied: the expected change from raw bucket prices, with the 50+ buckets valued
  at a stated representative value. This is shown as an assumption.
- OIS, when available.

**No point→probability conversion without a documented calibration.** The only proposed method
is an empirical error distribution per source × target kind × horizon bucket:
- quantised to 25 bp;
- smoothed with a stated Dirichlet α;
- produced only when n ≥ a pre-registered minimum.

Below that minimum, a point forecast stays a point forecast.

**Small samples.** Every score carries n and an interval. "Insufficient evidence" is an
explicit outcome. Most sources are expected to show no significant skill against consensus.

### Capability 2: conditional decision model

This lives in polyberg as `rate_studies`.

- **Data.** The official decision sequence on fixed announcement dates (Dec 2000 onward, about
  200 meetings), from `cb_meetings` and `policy_decisions`, bucketed like the Polymarket
  markets: ≤−50, −25, 0, +25, ≥+50 bp.
- **Model.**
  - Order-1 Markov transition counts between consecutive decisions, with order 2 as a
    sensitivity check.
  - Each row is smoothed with a stated Dirichlet α (default 0.5, Jeffreys).
  - Optional regime conditioning, using the time-available states above. Regime cells are
    shrunk toward the unconditioned row, with a pooling weight shown.
  - Every probability is printed with the counts behind it.
- **Joint over upcoming meetings.** The chain product of the conditional rows, starting from
  the last *official* decision. It is always shown next to the **independence** product of the
  Polymarket marginals, because the market's marginals cannot identify a joint distribution.
  The difference between them is the quantity of interest.
- **Validation.**
  - Rolling-origin (expanding window) out-of-sample log score and Brier, against naive
    benchmarks and, where history exists, MPS and Polymarket.
  - Isotonic (PAV) reliability diagrams.
  - Results are reported with intervals, including nulls.
- **Pre-registration** in the SOURCE-ALPHA style. Before any result is read, a file fixes:
  - the metrics, α and conditioning variables;
  - the analysis points (e.g. now, then after every four decisions);
  - the hypotheses, each written so it can fail.
- **Use.** A study's distribution can be adopted by the user into a hedge study as
  `scenario_probabilities`. It is labelled "statistical (model, n=…)" there. It is never a
  constraint, and never applied to an incomplete scenario space; the existing rule in
  `hedging.py` already refuses that.

### Capability 3: prediction-market intelligence

**Per-meeting comparison panel.** For each meeting it shows:
- raw Polymarket bucket midpoints with their **sum**. Overround is shown and never silently
  rescaled. A normalised view is a separate, labelled transform.
- the model's distribution;
- MPS table 2.1 (a level, converted to an implied change against the official level at the
  time, and labelled as dispersion);
- MPS table 2.2, where its target matches;
- bank calls, with `usable_at` and the capture mode;
- naive benchmarks.

**Discrepancies.**
- The gap is reported per bucket, in probability points.
- It is information only. There is no "edge" claim without fees and executable depth, which the
  existing hedge explorer computes from the live book.

**Repricing event studies.**
- Fixed windows (for example −1 h, +15 min, +1 h, +1 d) around BoC announcements and major
  releases (CPI, LFS, GDP), from stored price history.
- A curated release calendar, user-verified like the meeting calendar.
- Cross-meeting repricing (how January moves when December resolves) is descriptive.

**Hypothetical hedges.**
- The existing hedge explorer, on BoC neg-risk events and across meetings.
- Cross-meeting links stay context. Only verified deterministic links (`decision_path`) remove
  scenarios.

### Source accuracy vs contribution to an LLM forecast

These are two different quantities:
- A source's **historical accuracy** is how close its own forecasts came (capability 1, in
  prophet).
- Its **incremental contribution to an LLM forecast** is its *value* in the SOURCE-ALPHA sense:
  the proper-score change when its cluster is removed from the packet, under a fixed model,
  prompt and information cutoff.

A source can be accurate yet add nothing to the LLM, for example when it repeats consensus that
is already in the packet. It can also move forecasts without improving them, which is
influence without value.

The later study would:
- add an `institutional_forecasts` cluster to packet v2;
- run paired arms: full packet, without the cluster, publisher masked;
- use a noise floor from repeated controls;
- score with log score, bootstrapped over meetings, with fixed analysis points.

It needs many resolved questions, so it is a late backlog item.

## Architectural changes this requires

1. **`docs/RESEARCH_ARCHITECTURE.md`.**
   - "Probabilistic inference or correlation estimation" moves from *Deliberately not built* to
     *Allowed with guardrails* (decided).
   - "Election or central-bank adapters" becomes *planned*, now that such markets are followed.
   - This PR makes both edits.
2. **The first automated official-data adapter (Valet).** It is GET-only through
   `polyberg.http`, shows attribution, and stays within rate limits. Unlike PortWatch, the
   BoC's terms permit it.
3. **A new pinned interface contract** (`institutional_forecasts_export.json`), documented in
   `docs/INTERFACE_CONTRACT.md` in the milestone that ships it.
4. **polyberg-prophet** (its own PR):
   - an official-series ground-truth tier, never mixed with market-resolution scores;
   - an `institution` source type (and `survey` / `consensus`);
   - numeric (bp) scoring;
   - target-kind separation;
   - elections brought into scope.
5. **polyberg-core.** The family enum and any forecast-target enums are promoted only once
   prophet consumes them.
6. **Schema migrations 8 and up** add tables only. Packet v2 gains an opt-in `rate_benchmarks`
   section with a schema bump, in the same opt-in pattern as M05.

There are no changes to: the scenario engine, existing edge kinds, the payoff logic, legacy
paths, account isolation or `execution_allowed`.

## Phased backlog

Each milestone has its own brief, branch and PR, built through the milestone-review loop.

| ID | Scope | Depends on |
| --- | --- | --- |
| **M09: Families** | `event_families`; title-rule proposals with user confirmation; discovery presets (BoC/Fed/ECB/BoE/BoJ decisions; Canadian federal and provincial, US and international elections; chokepoints); GUI family filter; family grouping in `affected` and packet `related_markets`; back-fill proposals for the existing `chokepoint-transits` and `rate-decisions` projects | none |
| **M10: Official decisions and decision specs** | Valet adapter; curated BoC meeting calendar; `cb_meetings` and `policy_decisions` with vintages; `decision_specs` and the five-bucket parser (BoC first; invented-text fixtures for the Fed, ECB, BoE and BoJ shapes); automatic met / not met / open readouts in the GUI and packets | M09 (family subject) |
| **M11: Forecast vintages** | `forecast_sources`, `forecast_documents`, `forecasts`; CSV import in the Phase 0 format; MPS 2.1/2.2 parser for a user-supplied URL; GUI entry form (the user lives in the GUI); `usable_at`; export contract v1 in INTERFACE_CONTRACT.md | M10 (meetings) |
| **M12: Benchmarks view** | Per-meeting comparison panel (raw buckets + sum, MPS, banks, naive); opt-in packet v2 `rate_benchmarks` section with a schema bump | M10, M11 |
| **M13: Conditional model** | Pre-registration file; `rate_studies`; transition counts with Dirichlet smoothing and regime shrinkage; rolling-origin validation; adoption of a study into hedge-study probabilities, labelled statistical | M10 |
| **M14: Repricing studies** | Curated release calendar; fixed-window event studies from stored price history | M10, M12 |
| **M15 (prophet repo)** | Official-series tier, institution source type, numeric scoring from the export | M11 |
| Later | Fed/ECB/BoE/BoJ official adapters; election specs (seat thresholds) and SUM / `decision_path` derivations; SOURCE-ALPHA ablation of the institutional cluster; a licensed OIS / CORRA-futures source; Metaculus | — |

**Operational, now:**
- Refresh `rate-decisions` before the 09:45 ET announcement on 2026-12-09, and again after it
  so the resolution is recorded.
- Before each later BoC meeting, repeat the Phase 0 capture until M11 can import it. The next
  meeting is on 2027-01-27, according to the Polymarket end date; the official schedule is to
  be confirmed in M10.

## Methodological risks

- **Small n.**
  - About 8 meetings a year and 7 banks.
  - Accuracy rankings stay statistically weak for years, and regime cells are thin.
  - Mitigation: shrinkage, n on every number, "insufficient evidence" as an outcome, and
    pre-registration.
- **Backfill bias.** Archive snapshots are incomplete and possibly selected. They are reported
  separately and never mixed silently.
- **Timestamp precision.** Most publications are date-only. The conservative end-of-day
  `usable_at` gives up some eligible same-day calls in exchange for no leakage.
- **Misread quantities.**
  - MPS quartiles are dispersion, not probability.
  - Poll shares are not probabilities.
  - A "lean" is not a point forecast.
  - The schema separates all of these by `statistic`.
- **Level vs change.**
  - Polymarket resolves on changes.
  - Most banks forecast levels.
  - The conversion uses the official level at the time, never the forecaster's assumed
    starting level, and records which was used.
- **Open-ended buckets.** The 50+ buckets bound path sums only from one side. An expected-value
  view needs a stated representative value.
- **Market microstructure.**
  - Neg-risk overround; thin books in distant meetings.
  - Midpoints on illiquid markets are weak signals.
  - Executable comparisons use the hedge explorer's book walk.
- **Structural breaks.** Fixed announcement dates began in Dec 2000. Policy frameworks change,
  including the renewed 2027–2031 framework. The conditional model shows its window and
  supports sub-period checks.
- **Terms and privacy.** The repository is public. Forecast numbers and one-sentence quotes are
  committed with their source on every row; the bank documents themselves are not. Bank of
  Canada data carries its required attribution. Nothing personal (wallet, portfolio,
  positions) goes into the evidence folder, and a test checks for wallet addresses.
- **Cross-repo dependency.** Capability 1 scoring waits for prophet's amendment. Capture and
  export (M11) do not.
- **Independence trap.** Multiplying per-meeting market marginals (as fedarbscanner does)
  understates path dependence. Any such product is labelled "independence assumption" and shown
  only next to the conditional model.
