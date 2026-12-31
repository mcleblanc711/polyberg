# Public market research workflow

Install with `python -m pip install -e '.[dev]'`. Research needs no `.env`, wallet, exchange account, database server or model API key. To run the legacy authentication tests or use optional US account imports, additionally install `.[legacy]`.

## Start and discover

```bash
python -m polyberg.cli research init
python -m polyberg.cli research search "your subject"
python -m polyberg.cli research inspect https://polymarket.com/event/EVENT-SLUG
python -m polyberg.cli research follow https://polymarket.com/event/EVENT-SLUG
python -m polyberg.cli research follow https://polymarket.com/event/EVENT-SLUG/CHILD-MARKET-SLUG
python -m polyberg.cli research list
```

`search` and `inspect` return public allowlisted metadata; following also collects current public quotes and persists rules. Identifiers accepted by inspect/follow:

| Input | Meaning |
| --- | --- |
| `https://polymarket.com/event/<slug>` | Every child contract in the event |
| `https://polymarket.com/event/<slug>/<child-slug>` | One selected child; event membership is retained |
| `https://polymarket.com/market/<slug>` | One market |
| `<Gamma market ID>` or `market:<ID>` | Explicit Gamma market |
| `market:<slug>`, `event:<slug>`, `event:<ID>` | Explicit public object selection |
| `condition:0x<64 hexadecimal digits>` | Explicit condition ID lookup |
| `<slug>` or `slug:<slug>` | Check both market and event; ambiguous matches require explicit selection |

Only supported HTTPS Polymarket hosts and path shapes are accepted. A condition ID without `condition:` is rejected. Closed markets can be followed; unavailable books and rules are shown as missing, never filled from unrelated data. Use `search --include-closed` to include closed search results.

Ended markets are hidden by default from `list`, from search results and from the desktop sidebar. A market is ended when Polymarket reports it closed, archived or inactive, or when it is still stored as active but its trading end passed more than 36 hours ago (a row not refreshed since it closed). An unknown lifecycle is never hidden by date. The grace keeps a market with a placeholder end date visible on its announcement day. Pass `list --include-closed` or `search --include-closed`, or tick **Show closed** in the desktop app (the choice is remembered), to see them. Hiding changes only the listing: project membership, refresh, packets and the hedge explorer still see every market, and the affected list keeps ended markets with a badge. A search result's event still counts every child contract, because following an event follows all of them.

## Organize, refresh and investigate

Commands using `MARKET_ID` below expect the stored Gamma ID, not a legacy registry key.

```bash
python -m polyberg.cli research projects create "Weekly research"
python -m polyberg.cli research projects add "Weekly research" MARKET_ID
python -m polyberg.cli research list --project "Weekly research"
python -m polyberg.cli research status MARKET_ID researching
python -m polyberg.cli research tags MARKET_ID weekly shipping
python -m polyberg.cli research refresh --market MARKET_ID
python -m polyberg.cli research refresh --event EVENT_ID
python -m polyberg.cli research refresh --project "Weekly research"
python -m polyberg.cli research show MARKET_ID
python -m polyberg.cli research rules MARKET_ID
```

`refresh` without a selection updates followed, unarchived markets. Event refresh rechecks the complete child membership without refollowing previously unfollowed contracts. New children are saved as discovered research records. Public collection failure retains history and reports failed/partial retrievals. Every price component has its own retrieval time.

### Check one refresh across the board and packet

Use the same database and selection for each command. For example, with an
existing project named `boc-path`, replace `42` with the returned
`manifest.refresh_id`.

```sh
python -m polyberg.cli research refresh --project boc-path --manifest --rewards
python -m polyberg.cli research refresh-manifest 42
python -m polyberg.cli research rate-board --project boc-path --refresh-id 42
python -m polyberg.cli packet build --project boc-path --refresh-id 42 --context
```

Every refresh saves a manifest. Without `--manifest` the summary still lists
only refreshed and failed market IDs. A refreshed market can have missing
components. Check the manifest status and compare `expected` with `markets`
and `events`. A new event child may appear only in the result. For a retained
quote, follow its component snapshot ID and retrieval time back to the
original observation. Depth and rewards belong to individual snapshots.
A manifest reports status at collection time. Recheck freshness before use.

All packet versions and the rate board accept `--refresh-id`. They reject
unfinished runs, missing markets, incomplete event context, a changed
selection or superseding snapshots. A partial run with all markets present
can still have component warnings. The check pins the market evidence,
not subsequent research notes or elapsed time. Read an older frozen packet
with `packet render`.

After interruption, run `research refresh-manifest` without an ID to inspect
the most recently started run. An `unfinished` run may still be collecting.
If the process stopped, its new observations were never published. For
`partial` or `failed`, inspect `problems`, component statuses and previous
snapshot IDs. After resolving the cause or waiting out throttling, repeat
the original refresh for a new ID. No manual deletion or reset is needed.
See [storage and request limits](RESEARCH_STORAGE.md#schema-10--refresh-manifests-m1-005).

### Compare entry prices on a saved book

Use `research show MARKET_ID` to find a market snapshot ID and the exact
outcome ID from that snapshot. The two positional arguments below are synthetic.
Use decimal dollars per share and specify a taker rate as a fraction. The
command reads historical depth locally and never contacts the exchange.

```sh
python -m polyberg.cli research entry-study 42 900001:0 \
  --shares 5 --bid 0.48 --bid 0.49 --bid 0.50 \
  --fee-rate 0.01 --value 0.60 --if-filled 0.54
```

- Each bid is an independent hypothetical purchase. The study sorts bids by
  price and compares each with the preceding cheaper alternative. It counts
  better prices separately from the displayed quantity at the chosen price.
  Joining behind everyone at a busy price may cost more and bypass nobody.
  Existing orders stay in the snapshot. The comparison cannot measure your
  priority within a level or predict others' responses.
- `ask_benchmark` walks the saved asks for the requested quantity, applying
  the supplied rate × price × (1 − price) at each level, before fee rounding.
  Use only for that fee curve. Verify the applicable rate separately. If
  depth runs out, covered shares and costs remain visible but full-size
  results are unavailable. Missing, locked, crossed or suspect books fail
  closed. The calculation does not check trading status or minimum size.
- `--value` estimates the outcome's payout per share. `--if-filled` lets
  you stress that estimate specifically when a resting bid fills, for
  example if sellers have new information. It defaults to `--value`.
  Run separate studies when the stress depends on the bid.
- If buying the whole clip against the asks has positive modeled surplus,
  `fill_fraction_to_tie` divides that surplus by the full passive surplus.
  A value of 0.60 would require an average 60% of requested shares filled
  to tie, assuming constant value per filled share, no maker fees or rewards
  and no later purchases. This is a threshold only. The command does not
  predict fill rates. When even a full passive fill cannot match, or the
  benchmark fails to beat keeping cash, see `comparison` instead.
- `value_to_tie_at_full_fill` gives the lowest conditional value that would
  match a positive benchmark with all shares filled. To compare two passive
  bids, `fill_multiplier_to_tie_previous` divides the cheaper bid's full
  surplus by the new bid's full surplus when both are positive. For example,
  at a conditional value of 0.54, paying 0.49 instead of 0.48 requires 1.2
  times as many shares filled on average to break even against the cheaper
  bid. This comparison assumes the same conditional value at both prices.

### Public liquidity rewards

Collect a configuration during a refresh, then inspect it locally with the
same database selection. You can also use `--rewards` with an event, project
or followed-market refresh.

```sh
python -m polyberg.cli research refresh --market MARKET_ID --rewards
python -m polyberg.cli research rewards MARKET_ID
```

The second command reads the latest stored market snapshot without contacting
a provider. A refresh without the flag leaves rewards unavailable for that
snapshot. A failed reward request leaves its own status beside the new book.
The refresh summary reports market refreshes. Inspect the reward result
separately. A metadata failure can leave the last successful snapshot in place,
so check its ID and the observation time.

The response includes historical identification and the observation's UTC
read time, source and sponsored setting. Terms give the minimum in shares,
maximum qualifying distance from the adjusted midpoint in cents, and a list
of configurations. Each has its own asset address, date window, daily rate
and total. No rate implies an individual payout. See the
[storage policy](RESEARCH_STORAGE.md#schema-9--market-reward-observations-m1-004)
for status definitions and recovery.


Statuses are `discovered`, `screening`, `researching`, `monitoring`, `rejected`, and `archived`. `unfollow MARKET_ID` removes the market from the default view while preserving history, notes and project memberships. `refollow`, `archive` and `unarchive` are explicit operations. `list --all` includes saved unfollowed/archived records. `history MARKET_ID` exposes workspace changes.

```bash
python -m polyberg.cli research note MARKET_ID "Published report observation" \
  --category observation --source https://example.org/report \
  --published-at 2026-10-26T12:00:00Z --observed-at 2026-10-26T15:00:00Z
python -m polyberg.cli research verify ENTRY_ID
python -m polyberg.cli research note MARKET_ID "How are revisions treated?" --category question
python -m polyberg.cli research annotate MARKET_ID "Established measurement period" \
  --version-id RULES_VERSION_ID --kind measurement_period --source-url https://example.org/rules
```

Entry categories: observation, evidence_summary, question, catalyst, hypothesis, scenario, contradiction, and model_interpretation. Repeat `--source` to attach several references. Publication, observation and entry timestamps remain distinct. Saving a note does not verify it. Only an observation with source references can be marked verified by the explicit `verify` action. This records the user's review, not automated factual verification. Model interpretations remain separate from rules and source evidence.

Rules annotations support conditions, oracle, resolution_source, fallback, ambiguity, dispute, measurement_period and resolution_deadline. They require a rules version and supporting source. Unknown annotations remain empty. Trading end dates do not imply resolution dates or weekly measurement periods.

## Price history, activity and depth

```bash
python -m polyberg.cli research price-history MARKET_ID --span 1w   # 1d | 1w | 1m | max
python -m polyberg.cli research price-history MARKET_ID --span max --refetch
python -m polyberg.cli research book MARKET_ID
```

These commands return the following, per outcome:

- **Price history** comes from Data API v2 `/v2/prices-history`, using grain-aligned buckets:
  300 s for 1d, 1,800 s for 1w, 10,800 s for 1m and 43,200 s for max.
  - If v2 fails, the CLOB `/prices-history` series is used and its URL is recorded.
  - Each (outcome, span) keeps only its latest successful retrieval.
  - That retrieval is served from SQLite until it expires: 5 minutes for 1d, 30 minutes
    for 1w, 2 hours for 1m and 12 hours for max. `--refetch` overrides this.
  - A failed refetch keeps the cached series and adds a warning with its retrieval time.
- **Book depth** is the top 10 levels per side from CLOB `/book`. It is sorted
  independently of upstream order, with cumulative size, tick size and minimum order
  size. It is a live view and is never stored. The book's `last_trade_price` is
  market-wide, so it is not shown; use the outcome's last trade from `show`.

Each `follow` or `refresh` also records market activity next to the snapshot:

- volume (total, 24h, 1w), liquidity, 1d/1w price change and spread, all from the Gamma
  payload already fetched;
- open interest, from one batched Data API `/v2/oi` read of up to 20 conditions.

A failed open-interest read leaves the value missing with a warning; it never fails the
refresh. `list` returns `activity` and `events` (title, description, page URL) maps beside
the markets. `rules` adds `changes`: a unified text diff and the changed public fields
against each version's predecessor. Packets v1 and v2 omit activity. Packet v3 includes the activity recorded with each snapshot.

## Other venues (information only)

Other prediction venues are context beside Polymarket. They never place orders, need no account,
and never decide resolution; Polymarket remains the only trading venue. Kalshi (real money,
read through [Adjacent](https://docs.adjacent.markets)'s free public API) and Manifold (play
money) are available.

```bash
python -m polyberg.cli research venue-search MARKET_ID --venue kalshi            # terms from the question
python -m polyberg.cli research venue-search MARKET_ID --venue manifold --query "hormuz normal"
python -m polyberg.cli research venue-preview --venue kalshi TICKER              # rules + quotes, no write
python -m polyberg.cli research venue-link MARKET_ID --venue kalshi --external-id TICKER \
  --relation same --note "Same IMF PortWatch average; >= 60 vs > 60"
python -m polyberg.cli research venue-link MARKET_ID --venue manifold --external-id ID \
  --external-outcome ANSWER_ID --relation near --orientation inverted --outcome OUTCOME_ID
python -m polyberg.cli research venues MARKET_ID [--refetch]
python -m polyberg.cli research venue-unlink MARKET_ID LINK_ID
```

- **Matching is yours.** Search builds up to three distinctive terms from the question and event
  title (or uses `--query`). It ranks candidates by overlapping words and numbers, then by
  close-date distance. Nothing is linked until you run `venue-link` (or press **Confirm link**).
  A multi-outcome venue market needs `--external-outcome`. `--outcome` picks the Polymarket
  outcome; the default is the first.
- **Relations:**
  - `same`: same proposition and compatible rules. Only `same` shows a difference in
    percentage points (venue minus Polymarket).
  - `near`: different date, threshold, window or source.
  - `related`: correlated context.
  - `mirror`: copies Polymarket and is not independent. Manifold titles containing
    "[Polymarket]" are flagged.
- **Orientation:** `inverted` means the venue's Yes is this outcome's No. The venue probability
  is then shown as `1 − p` and labelled derived.
- **Numbers keep their kind.** Kalshi via Adjacent is a ~15-minute delayed *last trade* with no
  bid/ask. Manifold is a *play-money probability*. Polymarket's number is the collected
  midpoint, or else the displayed price, or else the last trade, and the kind used is
  labelled. Missing stays missing; nothing is rescaled or blended into a consensus.
- **Caching:** each external market is read at most once per request, and only when its cached
  observation has expired (15 minutes for Kalshi, 5 for Manifold) or `--refetch` is given.
  Observations are append-only. A failed read keeps the cached data and adds a warning.
- **Rules:** external rules are stored verbatim and versioned. A change after linking is
  flagged for review. To change a link's relation or note, unlink it and link again.

`list` adds a cached `venues` summary per market (no network). Venue data never enters
`polyberg_research_packet_v1`.

## Relationships and comparison

```bash
python -m polyberg.cli research relate MARKET_ID OTHER_MARKET_ID "Explanation" --kind correlated
python -m polyberg.cli research relate MARKET_ID OTHER_MARKET_ID "Explicit logical argument" \
  --kind implication --source-url https://example.org/research
python -m polyberg.cli research compare MARKET_ID OTHER_MARKET_ID
```

Directed kinds are `implication`, `causal` and `prerequisite`, from the first market to the second. Symmetric kinds are `related`, `same_topic`, `correlated`, `mutually_exclusive`, `exhaustive`, `complementary`, `overlapping`, `alternative_deadline` and `same_measurement`. Symmetric pairs are stored in sorted order, so reversing them does not duplicate a relationship. These are explicit user assertions, not inferred conclusions. Comparison returns a frozen research view of both contracts, with trading dates, established resolution deadlines/measurement periods, all outcome prices, freshness, rules versions, and relationship explanations.

## Constraints, scenarios and the hedge explorer

```bash
python -m polyberg.cli research relationship-verify RELATIONSHIP_ID
python -m polyberg.cli research relationship-unverify RELATIONSHIP_ID
python -m polyberg.cli research scenarios MARKET_ID OTHER_MARKET_ID --leg MARKET_ID:YES:100:0.60
python -m polyberg.cli research hedge MARKET_ID --side YES --shares 100 --entry-price 0.60 \
  --sizing max_loss_in_target --size 20 [--candidate OTHER_MARKET_ID ...] [--fee-rate 0.05] \
  [--probability KEY=0.5 ...] [--reduce-fraction 0.5]
```

Each relationship has a fixed class: **deterministic** (`mutually_exclusive`, `exhaustive`, `implication`), **probabilistic**, **hypothesis** or **context** (see [the architecture](RESEARCH_ARCHITECTURE.md#relationship-classes)). Only a *verified* deterministic relationship between two Yes/No markets removes scenarios: `mutually_exclusive` → at most one YES, `exhaustive` → at least one YES, `implication` → if the first is YES so is the second. Verified constraints are followed through markets you did not name: with A ⇒ B ⇒ C verified, A and C are constrained whether or not B is in the request, and links are followed out of neg-risk event members too (at most 8 linked markets are added, with a warning past that). Before scenarios are enumerated, markets you did not request that appear in only one exclusivity group are simplified without changing the result: in an "exactly one" group they merge into a single "one of the others" choice, and in an "at most one" group they are dropped (they can always be NO). If the linked markets still exceed the enumeration cap, only constraints among the requested contracts are applied. In that case, or when the 8-linked-market limit leaves a verified link unfollowed, the scenario list is marked incomplete with a warning, and expected P&L, probability of loss and expected shortfall are not computed from it. A neg-risk event whose markets are all in the workspace gives "exactly one YES". If some are missing, if the public event response carried a child contract without an ID, or if the event is augmented, it gives "at most one YES" with a warning. Everything else is shown as context and never constrains. Markets that are not plain Yes/No are listed as excluded, and their relationships still appear as context.

`scenarios` returns the constraints (with provenance), the feasible scenarios and, given `--leg` entries, the payoff matrix. `hedge` takes a **hypothetical** primary position you type in, never an account holding, and analyses every candidate contract and side. By default the candidates are markets related to the primary plus markets in its event, at most 20. For each it reports:
- the hedge cost at the visible ask VWAP, including Polymarket's taker fee (`shares × rate × p × (1 − p)`, per level), from the market's public fee schedule unless `--fee-rate` overrides it;
- P&L per scenario, both *lifetime* (from your entry price) and *incremental* (from today's exit value at the bid VWAP);
- covered and uncovered losing scenarios, the change in worst case, and capital efficiency (loss reduced in covered scenarios per dollar spent);
- the class: guaranteed arbitrage, full downside hedge, partial hedge or no protection. The class is decided on the exact executable cost: the book walk, VWAP and taker fees are computed in exact decimal arithmetic (a fee power is exact whenever it is rational, such as 0.16 ** 0.5 = 0.4), so an exact break-even is never arbitrage. When a fee power is irrational, arbitrage must survive a slightly higher fee bound before it is reported. A candidate the visible book cannot fill is marked `insufficient_depth` and is never reported as arbitrage.

Candidates are listed by class, then capital efficiency; insufficient depth only breaks ties and is shown on the row.

Sizing modes are `shares N`, `budget B`, `max_loss_in_target L` (the smallest hedge that keeps the target scenario's loss within L) and `min_retained_profit R` (the largest hedge that keeps at least R when the primary wins). Both are solved level by level against the book and fee: a level whose price plus fee exceeds $1 a share makes more shares worse, so when no size reaches L the hedge is sized where the visible book gets closest, with a warning. Expected P&L, probability of loss and expected shortfall appear only when you supply probabilities for the candidate's scenarios (keys as returned, summing to 1); in the desktop, Apply re-runs the same analysis with them. Baselines always show holding unchanged, exiting now, and reducing by `--reduce-fraction`. Selling sells what the visible bids fill and holds the rest to resolution; with no bids, exit and reduce are shown as unavailable. Every result lists its constraints, context relationships, fee assumption and limitations. Only the top 10 book levels are visible. Nothing is stored or placed.

## Measurement specs and derived implications

```bash
python -m polyberg.cli research spec-propose --market MARKET_ID     # or --event EVENT_ID
python -m polyberg.cli research specs MARKET_ID [OTHER_MARKET_ID ...]
python -m polyberg.cli research spec-verify SPEC_ID
python -m polyberg.cli research spec-reject SPEC_ID
python -m polyberg.cli research spec-set MARKET_ID --observable-key portwatch:hormuz:transit_calls \
  --aggregation SUM --window-start 2026-05-11 --window-end 2026-05-17 --operator ">=" \
  --threshold 80 --revision-policy final_published --vessel-scope "container, tanker" \
  --rule-quote "EXACT SPAN OF THE RULES TEXT" [--rolling-days 7] [--rounding ...] [--note ...]
python -m polyberg.cli research observables
```

A measurement spec says what a market measures: the observable series, how the rule aggregates it over which window, and the condition for YES. It quotes the exact rule text it reads and is bound to that rules version.

1. **Propose.** `spec-propose` runs a deterministic parser (no model) over the market's verbatim rules. It reads the IMF PortWatch transit-call families Polymarket lists for Hormuz, Bab el-Mandeb, Suez, Panama and Malacca: weekly and period totals (`SUM`), "on any single date" peaks (`MAX`), the 7-day moving average on a date (`ROLLING_MEAN_ON`), and "for any date between market creation and D" (`MAX_ROLLING_MEAN`, starting at the market's creation date). Where the rule says "the number specified in the title", the threshold or band comes from the question. The revision policy is `sticky_first_qualifying` when the rules say revisions "will not disqualify a previously published data point", `final_published` when they say later revisions are not considered, and otherwise `unknown`. Text the parser cannot read fully, including a vessel-scope clause that is not a plain list of vessel types (a list followed by a tonnage, a flag or an exclusion declines, and so does any other sentence about which ships count) or an impossible date, or rules that state more than one rounding for the settlement value (for example the chart's rounded figure and an "unrounded value will be used" override), gives no proposal and a reason, never a partial guess. For an event, each market gets its own proposal or reason. A proposal never replaces a verified, current spec: edit or reject that spec first.
2. **Check and verify.** A proposal is only `proposed`. Read it against the quoted rules, edit it with `spec-set` (a new proposed row) if needed, then `spec-verify` it. `spec-set` is also how you enter a spec for anything the parser declines; its quote must be an exact span of the current rules.
3. **Derivations.** After every spec change and every refresh, pairs of **verified, current** specs on the same observable are compared, provided they have the same vessel scope, the same rounding and the same known revision policy. Each inference is a named rule:
   - `higher_threshold`, `band_bound`, `band_within`: the same aggregation and window, and one condition lies inside the other (≥ 30 ⇒ ≥ 25; a band of 20–39 ⇒ ≥ 20);
   - `window_containment`: a peak or first passage reached in a window was reached in any window containing it. Markets created later start later, so "by January 31" created in December implies "by January 31" created in November, but not the reverse;
   - `sum_to_max`: a total of at least s over n days means a day of at least ⌈s/n⌉ (whole daily counts compared as published; a spec with any other stated rounding, such as to the nearest ten, is refused);
   - `max_to_sum`: a day of at least m in a window means the total over any window containing it is at least m;
   - `rolling_on_to_max`: a moving average on date d is one of the values a peak over a window containing d ranges over.

   Mean rules refuse when the rounding is unknown. A derived implication is written as a verified `implication` whose explanation names the rule and the two spec IDs, so scenarios and the hedge explorer apply it. Pairs that derive nothing are reported with the reason (windows not nested, different revision policies or vessel scopes, unknown rounding, a threshold the arithmetic does not reach).
4. **Staleness.** When a refresh brings new rules text, a new market title or a new trading-start date, specs written against the old ones become stale and their derived implications are unverified. Re-verifying a spec made stale by a rules change binds it to the new text if its quote is still there; otherwise, and always after a title or trading-start date change (the threshold or window may come from them), propose or set it again; proposing then writes a fresh row even when the parsed fields are unchanged. A trading start that keeps its date and changes only its time or format does not make a spec stale.

Derived implications follow their specs: `relationship-verify` and `relationship-unverify` refuse them, and re-relating the pair makes it your own assertion. A user's own implication for the same pair is never overwritten; the derivation is reported as confirming it. Derived implications are research-only: packets show only your own relationships. If verified constraints contradict each other (no scenario satisfies them all), `scenarios` and `hedge` stop with an error naming them.

In the desktop, the Rules sub-tab shows the current spec with its status, stale flag and quote, with Propose / Edit / Verify / Reject and a manual form. The Relationships sub-tab labels derived implications with their rule and spec IDs and lists sibling markets on the same observable.

## Context packets, saved studies and affected contracts

```bash
python -m polyberg.cli packet build --market MARKET_ID --context
python -m polyberg.cli research hedge-save MARKET_ID --side YES --shares 100 --entry-price 0.6 \
  --sizing shares --size 100 --note "Baseline before the escort review"
python -m polyberg.cli research hedge-studies MARKET_ID
python -m polyberg.cli research affected MARKET_ID --depth 2
```

1. **Packet v2.** `--context` freezes packet v2: the v1 packet plus the relationship context of the selected markets, from stored records only. Verified constraints are listed apart from context relationships, which are grouped by class (probabilistic, hypothesis, context, and unverified deterministic) and never become numbers. The packet adds current specs with stale flags, markets sharing an observable, related markets with their stored quotes, catalysts, saved hedge studies with their uncovered scenarios, and cached other-venue comparisons (information only). The model instructions add questions on how the thesis fails, what pays when it does, what has repriced, which links are guaranteed by the rules and which are causal assumptions, and hidden concentration. Without either packet option the default remains v1.
2. **Saved hedge studies.** `hedge-save` takes the `hedge` arguments, re-runs the analysis against current books and stores the request with its result. Studies are append-only; save again to record a new one. Context packets for the primary market include each study.
3. **Affected contracts.** `affected` walks relationships of every class, in both directions, and shared observables, breadth first to `--depth` (default 2, at most 3). Each stored market reached is listed once with its shortest path and the class of each step. A path is how a market is connected, not a claim that it moves with this one.

## Inspect depth and rewards in packet v3

Use the project refresh ID from the [refresh workflow](#check-one-refresh-across-the-board-and-packet).
For example, to inspect a hypothetical size of five shares for every outcome
in an existing BoC project, replace 42 with the ID returned by the first command.

```sh
python -m polyberg.cli research refresh --project boc-path --manifest --rewards
python -m polyberg.cli packet build --project boc-path --refresh-id 42 --depth-shares 5
python -m polyberg.cli packet render PACKET_ID
```

The second command builds v3 with all v2 context. Omit `--depth-shares`
for the existing v1 or `--context` v2 output. The share size is a positive
plain decimal with up to 18 digits on either side of the decimal point.
Packet builds and renders use local data only. A later refresh of selected
markets invalidates the old ID for a new build. Use the saved packet ID to
render that earlier evidence, including the freshness assessment at generation.

In `shared.md`, find **Displayed liquidity and rewards** and the market ID.
In `canonical.json`, follow `evidence[market_id].outcomes[outcome_id]`.
The ID suffix is an outcome index. Check the label and asset in
`markets[].identification.outcomes` before interpreting it.

- `book` preserves the source URL, retrieval time, raw provider timestamp,
  tick, hash and all valid returned levels. `components` gives original
  snapshot IDs and times for retained quotes. A retained quote supplies
  no new depth. Missing, stale and future-dated books carry distinct labels.
- `derived.buy_from_asks` walks low to high and `sell_into_bids` high to low.
  Each level shows shares displayed at the price, cumulative shares and
  cumulative collateral before fees. The size visible ahead at a price
  cannot establish actual queue rank. Tick gaps count unoccupied prices
  between consecutive levels and inside the spread. Unknown ticks or
  off-grid prices leave the corresponding gap unknown.
- A five-share walk over two shares at 0.42 then six at 0.46 uses only
  three at the second price. The notional is 2.22 and VWAP is 0.444.
  Sums use exact decimals. The final ratio rounds half-even to 18 significant
  digits. If the side is short, VWAP is absent. Duplicate prices, crossed
  books, absent side keys or malformed levels suppress pricing on both sides.
  An explicit empty array still permits pricing the opposite side. Values describe
  the recorded display and cannot guarantee a fill.
- `evidence[market_id].rewards` records collection result and status at
  generation. Check the source, date windows and asset for each rate.
  Minimum size is in shares and maximum spread in cents. Stale or uncertain
  terms are historical evidence. Missing data cannot establish inactivity
  and configuration cannot establish earnings.

## Observed data (PortWatch files)

```bash
python -m polyberg.cli research observations-import data/portwatch/hormuz.csv data/portwatch/suez.csv
python -m polyberg.cli research observations-import ~/Downloads/Daily_Chokepoints_Data.csv
python -m polyberg.cli research observations --market MARKET_ID
python -m polyberg.cli research observations --observable portwatch:hormuz:transit_calls \
  --from 2026-11-01 --to 2026-12-01
```

1. **Download, then import.** Polyberg does not fetch PortWatch: the IMF terms prohibit automated bulk download without permission. Download a file from portwatch.imf.org in your browser, then import it. Two layouts are read:
   - **The chart download, named after its chokepoint (M08).** This is the one-click CSV export of the transit calls chart on a chokepoint's page. Its columns are `DateTime, Container, Dry Bulk, General Cargo, Roll-on/roll-off, Tanker, 7-day Moving Average`.
     - The file does not say which chokepoint it covers, so **name it after its chokepoint**: `hormuz.csv`, `bab_el_mandeb.csv`, `suez.csv`, `panama.csv` or `malacca.csv`.
     - Only the letters of the name are compared, ignoring case, so `babElMandeb.csv`, `Strait_of_Hormuz.csv` and `hormuz (1).csv` also work. A name with a non-ASCII letter, or with `/` or `\` in it, is refused.
     - Any other name, such as the browser's `arrivals-of-ships.csv`, is refused with a message saying how to name the file. Polyberg never infers a chokepoint from the numbers.
     - The chart has no total. Polyberg stores `cargo` (the four non-tanker types) and `total` (all five) as their sums, as PortWatch defines them, on days where all five types have a value.
     - The file's own 7-day moving average must equal the mean of those totals wherever the file holds the full week. Otherwise the file is refused, naming the line.
     - The capacity chart has the same header with tonnes in the cells. A cell above 5,000 refuses it.
     - Keep real downloads in `data/portwatch/`, which is gitignored.
   - **The Daily Chokepoints Data table:** one row per chokepoint per day, with a `portname` column (`date, …, portname, n_container, …, n_total`). Rows are labelled, so its file name does not matter.
   - In the desktop app, use **Import PortWatch files…** on the Observed data card of a market's Overview. You can pick several files at once. They import one after another, and the card shows a line per file: what it imported, or why it was refused. One refused file does not stop the others. From the CLI, `observations-import` takes several files the same way and exits non-zero if any was refused.
   - An import keeps the five chokepoints the specs read and the 400 days ending at the file's latest date, unless you pass `--from` and `--to` (at most 400 days).
   - A malformed row rejects the whole file and nothing is stored.
2. **Revisions are kept.** Import a newer download whenever you like.
   - A value that changed is stored beside the old one with the time Polyberg first saw it. Unchanged values are not stored again.
   - `observations --observable` lists the latest values and every date with more than one vintage.
3. **Read-outs, not forecasts.** For a market whose current spec is verified and not stale, `observations --market` and the Overview card show:
   - the aggregate so far over the spec window: a total, a daily maximum or minimum, a mean, or a rolling mean;
   - the threshold, days elapsed and remaining, and missing dates;
   - a status: `met` or `not_met` once the stored data settles it, otherwise `open`. A total or maximum that already reached a "≥" threshold is met.
   - Sticky (`sticky_first_qualifying`) specs are also checked against the series as it stood after each import. If an earlier vintage qualified, the spec is met even if a later revision dropped below.
   - Dates whose values were revised are listed. Nothing is projected.
4. **Scopes.** A spec's vessel scope is summed from PortWatch's categories.
   - All five types, or cargo plus tanker, use `n_total`.
   - A scope PortWatch does not publish (LNG, LPG, plain "bulk") gives no read-out and says why.
5. **Packets.** Context packets (`--context`) add `## Observed data`: per selected spec, the read-out and the window's values with when each was first seen.

## Rate meetings board

```bash
python -m polyberg.cli research rate-board --project rate-decisions
python -m polyberg.cli research rate-board --project rate-decisions --since 2026-12-09T14:00:00Z
```

A read-only view of stored central-bank decision markets (Bank of Canada, Fed, ECB, Bank of England, Bank of Japan), one row per meeting in meeting order, with the five change buckets (−50+, −25, hold, +25, +50+). Nothing is written, related or constrained. In the desktop app, **Rate meetings** in the research toolbar opens it for the selected project (or followed markets); clicking a price opens that contract.

- **Buckets are read from contract questions by fixed whole-sentence wordings**, for example "Will the Bank of Canada increase the target for the overnight rate by 25 bps at the January interest rate announcement?", with only 25 and 50+ moves. Any other question is not guessed. An event is a meeting only when every stored contract of it reads as a distinct bucket of one bank; path markets ("hike-pause-cut"), counts of cuts and mixed events are listed under each bank they name, with raw prices only.
- **Prices** are the Yes midpoint of the latest refresh, or the displayed price when no midpoint was read in it (a value only kept from an earlier refresh is not used). **Σ** is the raw sum (overround is shown, never rescaled).
- **E[Δ]** is the expected change on the normalised buckets, with a 50+ bucket valued at ±50 bp: an assumption, labelled as one. **Cumulative E[Δ]** adds the per-meeting expectations; linearity of expectation holds whatever the dependence between meetings, so it needs no independence assumption, but it is not a joint distribution.
- **Compare with** (`--since`): every price and expectation is compared with the latest snapshot at or before that time, so a repricing after an announcement (how January moves when December resolves) reads directly. A market first stored after that time shows "no baseline".
- **Ended meetings** collapse into the bank's last decision. Its bucket is the one whose Yes price settled at 99¢ or more: read from prices, not the official record.

Decision specs and event families (see [RATES-00](briefs/RATES-00-assessment.md), M09 and M10) replace this title reading later.

## Build and reuse packets

```bash
python -m polyberg.cli packet build --market MARKET_ID
python -m polyberg.cli packet build --event EVENT_ID
python -m polyberg.cli packet build --project "Weekly research"
python -m polyberg.cli packet render PACKET_ID --output-dir /tmp/research-export
```

Without a selection, `packet build` uses followed, unarchived markets. Packets are built from saved data; refresh explicitly when needed. Event packets show every known child and outcome, including explicit placeholders/warnings for uncollected children. If the public event response itself is incomplete, that limit is shown.

Each complete export has `canonical.json`, `shared.md`, `gpt.md`, `claude.md`, and a final checksum manifest. GPT and Claude have identical shared evidence bodies and snapshot hashes; only their analysis instructions differ. `packet render` reuses the recorded generation time and threshold, so files are byte-identical. The default freshness threshold is 36 hours, configurable with `POLYBERG_MAX_CONTEXT_AGE_HOURS`. Missing, invalid, future and stale retrieval timestamps produce warnings. Read the full [research interface contract](INTERFACE_CONTRACT.md).

Use `--db PATH` before the namespace or after the research/packet subcommand, or set `POLYBERG_RESEARCH_DB`. `--output-dir` changes only new research exports. Neither option imports legacy files.

## Desktop

From `gui/`, run `npm ci` and `npm run dev`. The app opens **Market research**, showing followed markets or an empty-state prompt. Search public events, follow one contract or the entire event, filter by project, and use **All saved** to recover unfollowed/archived research. The detail tabs expose outcomes, timestamps, identifiers, rules/history, sourced annotations, categorized research, explicit relationships/comparison, and frozen exports. **Overview** adds a price-history chart (span buttons, outcome toggles, fit-range, refetch, hover readout), a market-activity card and the event context. **Book** loads read-only depth on demand. **Venues** compares linked Kalshi and Manifold markets with Polymarket (kind badges, difference for `same` links only, rules side by side) and finds candidates you confirm after reading the venue's rules; the Overview card summarizes cached links. **Rules** shows the public resolution status and what changed from the previous version. Sidebar rows show each contract's first-outcome price and 24h change. **Refresh followed** (or **Refresh project**) refreshes the current view. **Relationships** lists the contracts this one affects (depth 1–3). **Rate meetings** opens the rate-meetings board. **Show closed** brings back ended markets, hidden by default. **Hedge** saves the analysis shown as a study and lists saved studies. The export tab supports contract, event, current project, or followed-market scope, with **Include context (packet v2)** off by default; all four files are written locally and the selected representation can be copied to the clipboard.

**Legacy portfolio** is an explicit selection. Its provider and screens load only then; failures stay in that workspace and the top-level switch remains available. Returning to research revokes legacy IPC access and stops the legacy watcher. Research watches only its configured database/sidecars and research export directory.

Previous CLI argument shapes remain available by adding `legacy`, for example `python -m polyberg.cli legacy packet build --target all`. Only this namespace loads repository dotenv credentials and legacy account implementations. See [legacy account documentation](account_connection.md).

Three [synthetic example handoffs](../examples/research/README.md) demonstrate one contract, related contracts with multiple deadlines, and a multi-contract weekly distribution with an unavailable price. They are never imported into your workspace.
