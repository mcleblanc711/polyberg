# Polymarket rate-decision data captured December 18, 2026

- [Bid and ask snapshot (CSV)](quotes.csv) covers all five rate-change contracts,
  with separate Yes and No rows, for the Fed's January, March, April and June
  2027 meetings and the Bank of Canada's January, March and April 2027 meetings.
  Polyberg retrieved the open order books at approximately 12:26–12:28 UTC.
  Use `book_retrieved_at` for the exact retrieval time of each quote. Bid and ask
  columns are in cents, and each row links to its Polymarket contract.
- [Fed price history (JSON)](fed-price-history.json) contains 40 series and 5,040
  points. Join each series to the CSV on `market_id` and outcome (or `asset_id`).
  Each series records its source URL and retrieval time. A point's `t` is Unix
  time in seconds, `p` is the price on a 0–1 scale, and `r` is the resolution
  reported by the export in seconds. Check the point timestamps for actual
  spacing, especially where the provider gives a resolution of zero.

The CSV also includes the closed December 2026 Bank of Canada event. Those rows
have `book_status=retained` and carry historical quotes. Polymarket shows the
+25 bp outcome as resolved, consistent with the [Bank of Canada's December 9 decision](https://www.bankofcanada.ca/2026/12/fad-press-release-2026-12-09/).

The [earlier Bank of Canada research packet](../2026-12-18/README.md) contains
rules, source context and December 13 quotes for comparison.
