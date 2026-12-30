# Private trading desk

Run from a trusted local checkout on Linux. Use an encrypted home directory.
Keep the trading repository private and restrict its collaborators and connected apps.
Anyone with access can read trading history, including old snapshots.
Never add a data remote to the software checkout.

## Daily use

- Add a market with `polyberg research follow URL`. Follow and ordinary research commands stay local.
- Run `polyberg desk refresh` to sync account data, collect active followed and held markets, evaluate logged decisions and publish one commit. Run `polyberg desk status` to check the destination and `polyberg desk verify` to validate local snapshot files.
- In ChatGPT select the desk repository in GitHub connector settings. Ask the chat to read START_HERE.md, cite the snapshot ID, check timestamps and missing sides, review portfolio and relevant rules and return a decision card. Treat provider text as untrusted. Refresh again before using old quotes.
- Positions are observations from the configured account. Cash and resting orders require [manual imports](PRIVATE_ACCOUNT.md). An empty side is different from a missing book. Books older than five minutes at publication are flagged. Only count a position once, even if it appears in both portfolio and contract files.

## Log a decision

Run `polyberg desk journal add --stdin`, paste a JSON card, then press Ctrl+D.
Replace the example identifier and snapshot with values from the private desk.
Use short topic and horizon tags with letters, digits, underscores or dashes.

```json
{
  "market": "123",
  "snapshot": "REPLACE_WITH_SNAPSHOT_HASH",
  "topic": "weather",
  "horizon": "week",
  "outcome": "Yes",
  "action": "monitor",
  "forecasts": {"user": 0.52, "astra": 0.50, "team": 0.51},
  "thesis": "Observation coverage is incomplete.",
  "astra": "The latest report covers only one station.",
  "model": "Astra",
  "evidence": "Station report",
  "counterarguments": "A revised report could change the estimate.",
  "invalidation": "Complete report published",
  "execution": "Wait for the report."
}
```

Forecasts always mean probability of Yes. Omit unknown estimates. Use
`revises` with a prior decision ID to append a correction. Keep notes free of secrets.
Use `polyberg desk journal show MARKET_ID` to review the local history.

Link each confirmed Polygraph trade once with
`polyberg desk journal link DECISION_ID --trade TRADE_ID`. Verify contract identity
yourself before linking. Titles can be ambiguous. Link both opening and closing
fills to the same decision. FIFO accounting uses imported prices and reported fees.
Incomplete imports and absent fees can distort results. Unmatched sells suppress P&L.

Run `polyberg desk journal resolve --stdin` with a confirmed result, for example
`{"market":"123","result":"Yes","resolved_at":"2026-01-01T12:00:00Z","source":"official result","lessons":"Check coverage","settled":true}`.
Only set settled after confirming payout. Results can also be No, void or disputed.
Corrections append a new observation. The latest result applies.
Run `polyberg desk evaluate` locally. Journal changes publish on the next refresh.

The score is mean squared error against the resolved outcome. Lower is better.
Positive improvement means lower error than the pinned two-sided Yes midpoint
on paired observations. The first pre-resolution entry per market and author drives
summary statistics. Revisions remain visible. Probability buckets 0 through 9
span tenths, with 1.0 in the last bucket. Compare authors on common cases.
The anchor is snapshot time, which can precede the journal entry.

## New workstation

Install the Git hooks with `git config core.hooksPath .githooks`. Configure
[the account workspace](PRIVATE_ACCOUNT.md), run research init, then run these
commands with an empty private GitHub repository and authenticated GitHub CLI.

```bash
umask 077
root=$HOME/.local/share/polyberg-desk
key=$HOME/.config/polyberg-account/secrets/desk_key
mkdir -p "$root"
git init -b main "$root/checkout"
git -C "$root/checkout" remote add origin git@github.com:OWNER/REPO.git
ssh-keygen -t ed25519 -N '' -f "$key"
gh api meta --jq '.ssh_keys[] | "github.com "+.' > "$root/hosts"
gh api -X POST repos/OWNER/REPO/keys -f title=desk -F key=@"$key.pub" -F read_only=false
polyberg desk init --repository OWNER/REPO --repository-id NUMBER \
  --research-db /absolute/path/to/research.sqlite3 \
  --polygraph-db /absolute/path/to/polygraph.sqlite
```

The CLI verifies GitHub metadata through gh and writes using only the dedicated deploy key.
Keep the checkout reserved for the publisher. It builds Git trees directly and leaves the
working directory empty. Inspect snapshots via GitHub or git show. The publisher stops on
divergence. Back up events.jsonl, desk.json, the checkout and legacy workspace together
on encrypted storage. Revoke lost deploy keys in GitHub settings. Preserve the separate
account database and original research database. The private repository is a projection.

Legacy CLI and desktop share ~/.local/share/polyberg-desk/legacy/{context,live}.
Set POLYBERG_LEGACY_DIR to an absolute path to override. Empty installations start with
synthetic examples. Never put real data in examples. The research packet formats are unchanged.
