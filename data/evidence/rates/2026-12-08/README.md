# Bank of Canada capture, 2026-12-08 (before the 2026-12-09 decision)

Real data captured on 2026-12-08, the day before the Bank of Canada decision at 09:45 ET on
2026-12-09. It is the starting evidence for the rates vertical in
[`docs/briefs/RATES-00-assessment.md`](../../../../docs/briefs/RATES-00-assessment.md), and it
is the format that milestone M11 will import.

It is committed so the research can be checked: every forecast row carries its source URL,
publication date, a hash of the page it was read from, and the sentence it came from.
Test fixtures stay invented. This folder is evidence, not test input (apart from the
structural checks in `tests/test_rates_evidence.py`).

## Files

| File | What it holds | Source |
| --- | --- | --- |
| `forecast_vintages.csv` | 30 rows, one per forecast number, from 11 documents: banks, a newswire poll and a consensus table | Bank and news publications (URL on every row) |
| `mps_2026q3_table_2_1.csv` | Market Participants Survey Q3 2026, table 2.1: policy-rate **level** path, 25th percentile / median / 75th percentile **across respondents**, with n | Bank of Canada |
| `mps_2026q3_table_2_2.csv` | Same survey, table 2.2: average respondent probability (%) of a deviation from their own forecast | Bank of Canada |
| `valet_B114039.json` | Every change in the target for the overnight rate since 2009-04-21 | Bank of Canada Valet API |
| `polymarket_quotes.csv` | Every quote snapshot of the 30 `rate-decisions` markets taken on 2026-12-08 (both outcomes) | Polymarket Gamma / CLOB |
| `polymarket_price_history.csv` | Full 12-hour price history of the Yes outcome of the 20 BoC markets | Polymarket data API |
| `packet/canonical.json`, `packet/manifest.json` | The immutable research packet frozen before the decision (sha256 `fff2330c…`) | polyberg |
| `RETRIEVAL.txt` | Retrieval time, survey notes, and hashes of the original downloads | polyberg |
| `SHA256SUMS` | Hashes of every file in this folder | polyberg |

Two downloads are not copied here; their hashes are in `RETRIEVAL.txt`: the full daily Valet
series V39079 (540 KB, which can be fetched again) and the survey's HTML page (its two rate
tables are above). The bank documents themselves are not stored; only numbers, URLs, hashes
and the one-sentence quotes are.

## How to read `forecast_vintages.csv`

- Rates are **integer basis points**. `quantity` says whether `value_bps` is a level
  (`level_bps`, 275 = 2.75%) or a change at a meeting (`change_bps`, 25 = +25 bp).
- `target_kind` keeps meeting calls apart from quarter-end, year-end and cycle-peak paths.
- `statistic`: `point`, `median`, `lower_bound` (a peak "at or above"), `lean` (a hedged
  call), `probability` (with `bucket_low_bps` / `bucket_high_bps`), `respondent_share` (a
  share of poll respondents, with `n_respondents`).
- `capture_mode`: `live` (read from the publisher), `secondary` (read from a news write-up of
  the note) or `missing` (not found; the row keeps the reason and no number).
- `published_precision` is `day` when only the date is known and `minute` when the time is
  (two news items). M11 treats a date-only forecast as usable only after the end of that day,
  so it can never be scored against a decision it came after.

Known caveats, also noted on the rows: National Bank's monthly monitor at its usual URL was
still the September issue, from before the October hike; the survey was taken
2026-09-23 to 2026-10-01, also before that hike; two Scotiabank notes of the same day give
different peaks, and both are kept.

## Attribution

- Bank of Canada data is used under the Bank's terms, which allow reuse with attribution:
  Source: Bank of Canada, <https://www.bankofcanada.ca/terms/>.
- Forecast figures and the quoted sentences belong to their publishers (RBC, Scotiabank,
  TD, CIBC, National Bank, Desjardins, Reuters); each row cites its source.
- Polymarket prices are public market data from Polymarket's APIs.
