# RBA, BoC and BoJ rate-decision contracts

Captured December 21, 2026. Includes five contracts per meeting and independent Yes and No data for each contract.

| Central bank | Meetings |
| --- | --- |
| Reserve Bank of Australia | [February 2027](https://polymarket.com/event/reserve-bank-of-australia-decision-in-february-2027), [March 2027](https://polymarket.com/event/reserve-bank-of-australia-decision-in-march-2027) |
| Bank of Canada | [January 2027](https://polymarket.com/event/bank-of-canada-decision-in-january-2027), [March 2027](https://polymarket.com/event/bank-of-canada-decision-in-march-2027) |
| Bank of Japan | [January 2027](https://polymarket.com/event/bank-of-japan-decision-in-january-2027), [March 2027](https://polymarket.com/event/bank-of-japan-decision-in-march-2027) |

- [Contracts and rules](contracts.json) contains 30 market identities, their 60 outcome token IDs, the Polymarket resolution wording and source, and the Gamma fee schedules. IDs are strings.
- [Order books](order-books.json) contains 60 outcome snapshots retrieved between 11:36:44 and 11:36:49 UTC. Each captures up to 10 levels per side in best-price order. Prices are in USDC per share, and level sizes are in shares. `total_bid_levels` and `total_ask_levels` count the levels returned before truncation. `depth.book_timestamp` is the CLOB's Unix timestamp in milliseconds. Use `depth.retrieved_at` for the collection time. The export omits minimum order sizes.
- [Price history](price-history.json) contains 60 Polymarket Data API v2 series with 13,660 points across the requested one-month window. `t` is Unix time in seconds, `p` is a price on a 0–1 scale, and `r` is the provider-reported resolution in seconds. Most points use 10,800-second buckets. Every series also has one point with `r=0`; use the actual point timestamps when measuring coverage. Series contain 202–239 points each.
- [GPT Web prompt](gpt-web-prompt.md) specifies the contract coverage, sources and entry calculations. Attach the three JSON files if GPT Web cannot see this capture in the GitHub revision.

Join the files by `market_id` and `outcome_id`, or by `asset_id`. See the `rate-decisions` project for the followed contracts in Polyberg.
