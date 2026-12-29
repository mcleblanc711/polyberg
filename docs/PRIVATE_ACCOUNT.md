# Private morning review

Run the installed Polyberg CLI from a private terminal on Linux. Keep terminal output, backups and your notification service private. Do not redirect output to the public checkout. The existing public research commands, web terminal and legacy commands are independent.

## First run

From the project root with the existing virtual environment activated, try the synthetic scenario. This uses memory only and cannot send notifications.

```bash
polyberg account replay --file examples/account/replay.jsonl
polyberg account init
```

Expect confirmed fills of 3 and 2, remaining 7 and 5, then 5 canceled. Replay takes **normalized** data. It has no authenticated connection.

Edit the printed file at `~/.config/polyberg-account/config.toml` in a private editor. Use the **account wallet from the profile menu**. The public Data API receives that address. No signer, browser cookies, exchange credentials, repository dotenv or Polymarket API key belongs here.

```toml
wallet = "REPLACE_WITH_ACCOUNT_ADDRESS"
timezone = "America/Edmonton"
policy = "confirmed_only"
# research_db = "/absolute/path/to/existing/research.sqlite3"
```

Set research_db to the actual database used by your research commands. Leave wallet out for offline imports. Use a single account per workspace. Keep the generated directories mode 0700 and files 0600. Linux monitor locking and POSIX permissions are the supported deployment. Store the directory on encrypted storage.

```bash
polyberg account sync
polyberg account morning
polyberg account history --since 2026-12-01
polyberg account packet build --since 2026-12-01
```

Morning refreshes when a wallet is configured. Use `morning --offline` for cached review. History and packet build are local. The default window is 24 hours. Dates without a time zone use UTC. Packet build prints a content ID. Open `~/.local/share/polyberg-account/packets/ID/morning.md` and inspect the JSON and manifest alongside it. Use `polyberg account packet verify ID` before sharing. Only private recipients should see this material. Treat provider labels as untrusted data, never instructions.

## What can be known

- [Public wallet activity](https://docs.polymarket.com/trading/wallet-activity) supplies open positions and trade observations. Complete means the requested pages were traversed. It cannot establish that the provider has indexed all orders or fills. A loaded empty list differs from an unavailable snapshot. Unsupported rows, invalid ownership and pagination failures leave that source at its last good read. Large initial histories are capped at 1,000 pages of 100 per route.
- Use [Data API v2](https://docs.polymarket.com/migrate/data-api-v1-to-v2) status alongside the observed delay. The anonymous December 29 sample had a newest trade about 139 seconds old despite low reported infrastructure lag. Further comparisons received HTTP 403. Do not infer wallet latency or maker coverage from that sample. Respect access restrictions. The monitor stops on HTTP 401, 403 or 451. Check health and resolve access with the provider before restarting.
- No automatic cash or resting orders. Record verified available cash only, never substitute portfolio value. Copy the shape of [the synthetic snapshot](../examples/account/snapshot.json) into a new private file in `~/.local/share/polyberg-account/imports/`. Use UTC epoch seconds, decimal strings, actual condition and outcome asset IDs, event slug, original order size and cumulative matched quantity. Omit unknown sections and matched amounts. Use complete=false for partial snapshots. Each included section replaces the prior view of that section. Absence does not prove cancellation. Never edit the public example with real values.
- Run `polyberg account import --file ~/.local/share/polyberg-account/imports/session.json` after setting mode 0600. Imports are silent. JSON objects, arrays and JSONL are accepted. Use the [event example](../examples/account/replay.jsonl) for normalized history. Order updates carry full state. Trade legs always describe the monitored account's economic side, asset, execution price and quantity. Set ours for a taker trade, otherwise mark only owned maker legs. Give repeated segments of a maker order distinct stable segment IDs. Do not import raw exchange responses. Use nonsecret source labels. Submit disconnect before a gap and recover only after reconciling all missing events. Unmarked gaps cannot be inferred. Conflicting settlements or duplicate leg identities reject the batch.
- Imported trades and public observations are displayed independently. They may overlap. Never total both feeds. Identical public observations within one transaction are counted separately in history and grouped for notices. No public row is treated as confirmed.
- Run the usual research follow, price-history and packet build commands independently. The review reads existing evidence without adding holdings to a public watchlist. JSON includes the latest prior and first later matching packet, plus nearest price samples by category. Captured means retrieved by execution time. Reconstructed uses later retrieval of earlier prices. Subsequent means a later market timestamp. Check sample time, resolution and warnings. Cached series can expire and a sampled price is not an executable quote. Freeze private reviews regularly. Missing evidence stays unknown.

## Phone notices and health

Default confirmed_only sends **no live notices**. [User events](https://docs.polymarket.com/trading/realtime-order-updates) need authenticated access. [Ordinary L2 credentials allow cancellation and Session Keys have restricted visibility](https://docs.polymarket.com/trading/manage-orders). Website-wide read-only visibility remains unverified. No trading heartbeat or authenticated Polymarket adapter is included.

For delayed public notices, use a trusted [private ntfy server](https://docs.ntfy.sh/config/) with anonymous access denied. Verify the exact topic cannot be read anonymously. Authentication alone does not make a topic private. Subscribe your phone with read access, hide lock-screen previews and use a separate publish-only token. The server receives market and execution details. Set these values in the private configuration, replacing the policy line.

```toml
policy = "public_observed"
ntfy = "https://notify.example.invalid/private-topic"
```

Save the raw token alone in `~/.config/polyberg-account/secrets/ntfy` with mode 0600. Never pass tokens as command arguments. Run `polyberg account monitor` in the foreground and stop with Ctrl+C. Restart after configuration changes. The first successful activity pass after enabling establishes a silent baseline. New observations are polled every 30 seconds with one hour of overlap, daily full reconciliation and error backoff up to five minutes. Previously queued deliveries survive restarts. Failed sends retry with backoff and a stable [sequence ID](https://docs.ntfy.sh/publish/). An ambiguous network acknowledgement can still cause a repeated phone notification. A provider acknowledgement does not prove handset receipt.

For unattended operation save this as `~/.config/systemd/user/polyberg-account.service`, adjusting the absolute executable path to your installation.

```ini
[Unit]
Description=Polyberg private public-feed monitor

[Service]
ExecStart=%h/projects/polyberg/.venv/bin/polyberg account monitor
Restart=on-failure
RestartSec=30
UMask=0077
NoNewPrivileges=yes

[Install]
WantedBy=default.target
```

```bash
systemctl --user daemon-reload
systemctl --user enable --now polyberg-account
systemctl --user status polyberg-account
polyberg account health
systemctl --user restart polyberg-account
systemctl --user disable --now polyberg-account
```

Keep the host online and ensure the user service continues after logout if needed. Health uses epoch seconds and exits nonzero on stale state, disconnect or pending delivery. Check last_success, errors, monitor, status, pending, failure and delivery. A two-minute absence of monitor or successful sync raises a warning. The maximum observed delay over the past day includes polling and outages. Compare actual manually observed maker and taker executions with stored observations before relying on coverage. No trades during a quiet period is normal.

Stop the monitor before backup or recovery. Copy the entire owner-only data directory, including SQLite sidecars, to encrypted storage. The audit table contains sync, import and packet records. Restore the directory together, verify packet hashes and check health after restart. Keep tokens separate. Revoke compromised tokens at their provider, replace the private files and restart.

## Optional private GitHub handoff

Use a dedicated existing checkout outside other repositories with one origin and matching fetch and push URLs. Configure exact owner, repository and numeric GitHub repository ID. Use a metadata-read token restricted to that repository in `~/.config/polyberg-account/secrets/github`, mode 0600.

```toml
checkout = "/absolute/path/to/private-checkout"
repository = "OWNER/REPO"
repository_id = 123456
```

After authorizing live metadata verification, run `polyberg account packet check`, then `polyberg account packet export ID`. Each performs a fresh [GitHub metadata check](https://docs.github.com/en/rest/repos/repos#get-a-repository). Export refuses unknown, public or internal visibility and copies only the three verified packet files into a new ID directory. No automatic commit or push. Review those files and run check again immediately before any manual push. External Git operations and later repository visibility changes are outside Polyberg's control.
