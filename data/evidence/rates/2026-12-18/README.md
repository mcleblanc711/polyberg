# Bank of Canada · January → March 2027

**As of 2026-12-18 04:38:14.087503 UTC** · [Frozen packet](packet/canonical.json) · [Source log](RETRIEVAL.txt) · [Export manifest](packet/manifest.json) · [Checksums](SHA256SUMS)

**January 18 CPI can inform both meetings. February 16 CPI can inform March only.
March 15 CPI comes too late for either decision.** A January hold leaves a March
hike possible. The latest books here predate the November CPI release, so the
December 14 **reaction is unmeasured**.

## What the markets measure

[January](https://polymarket.com/event/bank-of-canada-decision-in-january-2027)
(event `1280517`) and [March](https://polymarket.com/event/bank-of-canada-decision-in-march-2027)
(event `1280528`) each measure the **change in the overnight target at that
announcement** relative to the level immediately beforehand. Hold means zero
change. March +25 measures a 25 bp rise at that meeting. For example,
assuming no intervening moves, a January hold followed by March +25 would take
2.75% to 3.00%. A January +25 followed by March hold would also end at 3.00%
but settle different buckets.

Use the [Bank's official announcement](https://www.bankofcanada.ca/core-functions/monetary-policy/key-interest-rate/#target-dates)
and the captured rules. If a range is specified, use its upper bound.
Round nonzero moves smaller than 25 bp to 25 bp in their direction and larger
ones to the nearest 25 bp, ties away from zero. A postponement before the next
scheduled announcement follows the delayed decision. Cancellation or no decision
by the next announcement falls into no change. Exclude unrelated emergency moves.
The board's 99¢ “last decision” heuristic cannot verify settlement. None of
the three selected markets has a verified settlement here.

## Source facts and release calendar

All dates and times below are UTC. “Informs” identifies evidence worth reading.
It supplies no probability update, causal conclusion or constraint on outcomes.

| Scheduled release | Reference period or event | Actual publication and result at cutoff | Informs or resolves |
| --- | --- | --- | --- |
| 2026-12-09 14:45 | [BoC decision](https://www.bankofcanada.ca/2026/12/fad-press-release-2026-12-09/) | Dec 9, minute unknown. **+25 bp to 2.75%** | Starting level for January and March |
| 2026-12-14 13:30 | [November 2026 CPI](https://www150.statcan.gc.ca/n1/daily-quotidien/261214/dq261214a-eng.htm) | [Dec 14, 13:30](https://www150.statcan.gc.ca/n1/daily-quotidien/261214/dq261214a-eng.pdf), **+2.4% year over year**, down from +3.1% | January and March |
| 2026-12-23 18:30 | [Dec 9 deliberations](https://www.bankofcanada.ca/2026/12/publication-summary-of-deliberations-december-23-2026/) | Scheduled only | January and March. The meeting predates the Dec 14 CPI release |
| 2027-01-18 13:30 | December 2026 CPI | Scheduled only | January and March |
| 2027-01-27 14:45 | BoC decision and Monetary Policy Report (MPR) | Scheduled only | Decision for January resolution. Both inform March |
| 2027-02-16 13:30 | January 2027 CPI | Scheduled only | March only, after January's decision |
| 2027-03-03 14:45 | BoC decision | Scheduled only | March resolution evidence |
| 2027-03-15 12:30 | February 2027 CPI | Scheduled only | Neither. Exclude from any pre–March 3 view |

Sources for scheduled times are the [BoC calendar](https://www.bankofcanada.ca/2026/07/bank-canada-publishes-2027-schedule-policy-interest-rate-announcements-other-major-publications/),
[Statistics Canada release dates, p. 4](https://www150.statcan.gc.ca/n1/release-diffusion/2027-eng.pdf) and
[The Daily release time](https://www.statcan.gc.ca/o1/en/about). At 08:30 Eastern, March 15
falls at 12:30 UTC after the daylight saving change. We observed the official
pages on Dec 18 between 04:36:53 and 04:37:04 UTC. See the [per-source times
and hashes](RETRIEVAL.txt). Observing a schedule establishes no future result.
The cutoff applies to publication, observation and note creation. The
Dec 18 capture cannot establish what our workspace knew on Dec 14.
No human verification flag was set.

## Historical market observations

These are **stale Dec 13, 2026** Polymarket CLOB Yes books, about 103 hours old
at cutoff. Each timestamp is the local UTC retrieval of that book. Venue trading
ends are separate from scheduled decisions. Bid and ask are top-of-book quotes in cents.

| Contract | Yes outcome | Rules version | Venue trading end UTC | Book observed UTC | Bid | Ask |
| --- | --- | --- | --- | --- | ---: | ---: |
| [January hold](https://polymarket.com/event/bank-of-canada-decision-in-january-2027/will-the-bank-of-canada-make-no-change-to-the-target-for-the-overnight-rate-at-the-january-2027-interest-rate-announcement) | `6404208:0` | 18 | 2027-01-27 23:59 | 21:37:42.645659 | 78 | 79 |
| [March hold](https://polymarket.com/event/bank-of-canada-decision-in-march-2027/will-the-bank-of-canada-make-no-change-to-the-target-for-the-overnight-rate-at-the-march-2027-interest-rate-announcement) | `6404259:0` | 23 | 2027-03-03 23:59 | 21:37:50.106796 | 52 | 55 |
| [March +25](https://polymarket.com/event/bank-of-canada-decision-in-march-2027/will-the-bank-of-canada-increase-the-target-for-the-overnight-rate-by-25-bps-at-the-march-2027-interest-rate-announcement) | `6404260:0` | 24 | 2027-03-03 23:59 | 21:37:51.565102 | 39 | 40 |

The outcome prefix is the Gamma market ID. Each market link identifies the exact
child of its event. Full Yes token IDs and the SHA-256 of each verbatim rule follow.

- **January hold** · token `97906700147471124076085445599233614785816758078687796548110188170215356642503`
  Rules `dbffff6cbbe474b11c2f28b7e72ac841c233393f3d0c2649da9a9468878b6219`
- **March hold** · token `40939840454548797068004900011476481987452869484963555686398472680219127974287`
  Rules `f927678d69e354a727f0be79ced2356b56d2cb88482ba96dc16b5d6425611484`
- **March +25** · token `101210403458319639399459640081921095937232967627076895647435906424799820875785`
  Rules `f927678d69e354a727f0be79ced2356b56d2cb88482ba96dc16b5d6425611484`

For both outcomes see `markets[].identification.outcomes`, `rules` and
`snapshot.quotes` in the [packet](packet/canonical.json). Match by outcome ID.
Use `book_retrieved_at` and the token-specific `/book` URL. A midpoint is no
evidence of a fill. A last-trade retrieval time does not date the trade.

### How to measure a reaction

For the Dec 14 or Jan 18 release, compare January hold, March hold and March +25
side by side. After the January decision, track only the March markets.
Use the closest qualifying books in the same stated observation window
strictly before and strictly after 13:30 UTC for the Dec 14, Jan 18 or Feb 16
CPI releases. For the Jan 27 decision, measure the two
March books around the verified publication time and check January against
the statement. Check for delays
and record the actual gap on each side. Never substitute a scheduled time for
a delayed publication. For each unchanged Yes token and rule compare bid with
bid and ask with ask, reporting after minus before in cents separately.
Use only comparable CLOB observations available by the research cutoff.
Keep missing values blank. No midpoint, last trade or historical price bucket
can supply a missing book.

| Dec 14 CPI, 13:30 UTC | Before, bid / ask (¢) | After, bid / ask (¢) | Result |
| --- | --- | --- | --- |
| January hold | 78 / 79 (prior day) | | reaction unmeasured |
| March hold | 52 / 55 (prior day) | | reaction unmeasured |
| March +25 | 39 / 40 (prior day) | | reaction unmeasured |

Even the available books are roughly 16 hours early. No immediate pre-release
or post-release observation was captured here. No January or February CPI
reaction can yet be measured.

## Interpretation and next checks

1. **Dec 23** — Check which indicators drove the December hike. Separate the
   Council's evidence at that meeting from the subsequent November CPI print.
2. **Jan 18** — Much of November's slowdown came from gasoline. Broader easing,
   including in underlying inflation, would strengthen the case for holding.
   Renewed pressure beyond energy would weaken it. Check the published reference
   month and time, and whether matching books actually bracket the release.
3. **Jan 27** — Verify the official change, recheck the rules and record the new
   starting level. Compare the MPR inflation outlook and guidance with the
   reasons for December's hike. A hold with persistent inflation concerns
   leaves March +25 in play.
4. **Feb 16 and Mar 3** — Compare January inflation with the MPR outlook.
   Broad persistence would strengthen the March hike case. Broad easing would
   weaken it. Verify March against its own announcement, excluding March 15 CPI.

## Check offline

From the repository root with the [development dependencies](../../../../docs/RESEARCH_WORKFLOW.md)
installed, run

```sh
(cd data/evidence/rates/2026-12-18 && sha256sum -c SHA256SUMS)
python -m pytest -q tests/test_rates_evidence.py
```

The [tests](../../../../tests/test_rates_evidence.py) reconstruct the export in a
temporary directory from the canonical packet and verify all four render hashes,
the evidence cutoff and the reaction comparison. No local database, web access
or model is needed. The packet ID is
`3bb8bb3304264bc5d8bf39fe04fcf1b2d5152a3e75343c87dba9ffbc671060c1`.
The [Dec 8 bundle](../2026-12-08/README.md) is an earlier historical capture.
