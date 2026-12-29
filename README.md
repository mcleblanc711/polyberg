<h1 align="center">Polyberg</h1>

<p align="center">
  <strong>A local-first research and decision-support workbench for Polymarket.</strong>
</p>

<p align="center">
  Polyberg turns versioned market context into reproducible model briefs, validates
  structured responses, and keeps a human in control of every exchange action.
</p>

<p align="center">
  <a href="LICENSE"><img alt="MIT License" src="https://img.shields.io/badge/license-MIT-f2c94c"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white">
  <img alt="Electron and React" src="https://img.shields.io/badge/Desktop-Electron%20%2B%20React-47848F?logo=electron&logoColor=white">
  <img alt="Research only" src="https://img.shields.io/badge/mode-research--only-ff35d3">
</p>

> [!IMPORTANT]
> Polyberg is research software, not financial advice or an autonomous trading
> system. It never submits orders. Its only exchange-side mutation is an
> isolated single-order cancellation path; the interactive and GUI workflows
> gate it per action.

## Private account review

[Morning review and optional phone notices](docs/PRIVATE_ACCOUNT.md) use an isolated local database, public wallet reads and manual imports. Confirmed fill delivery is available in offline replay only. The account workspace never loads the legacy trading client.

## Rates research

[Bank of Canada · January → March 2027](data/evidence/rates/2026-12-18/README.md)
covers the two decisions, which CPI releases can inform each one, the historical
quotes and the next checks. The brief links to the frozen packet and offline tests.

[December 18 Polymarket refresh](data/evidence/rates/2026-12-18-market-refresh/README.md)
provides Fed and Bank of Canada Yes/No quotes and Fed price histories.

[December 21 RBA, BoC and BoJ capture](data/evidence/rates/2026-12-21-central-bank-decisions/README.md)
includes Yes and No book depth and recent price history for all 30 contracts across six meetings.

## Account-free market research

The CLI and desktop now open a market-centric research workspace. Follow public contracts,
keep verbatim versioned rules and sourced notes in local SQLite, and export reproducible
canonical JSON, shared Markdown, GPT Markdown and Claude Markdown. No wallet, `.env`,
account connection, model API key or existing registry is required. Your initial workspace
is empty; legacy files are never imported.

```bash
python -m pip install -e '.[dev]'
python -m polyberg.cli research init
python -m polyberg.cli research search "your subject"
python -m polyberg.cli research follow https://polymarket.com/event/EVENT-SLUG
python -m polyberg.cli research list
python -m polyberg.cli research price-history MARKET_ID --span 1w
python -m polyberg.cli research book MARKET_ID
python -m polyberg.cli research note MARKET_ID "Question to investigate" --category question
python -m polyberg.cli packet build --market MARKET_ID
```

Use `POLYBERG_RESEARCH_DB` or `--db PATH` for another local database. Exports appear under
`reports/research/<packet_id>/`, with a manifest marking complete, checksum-verified output.
Both model packets share the same evidence and snapshot hash. Use `packet render PACKET_ID`
to reproduce the frozen output exactly. Freshness defaults to 36 hours.

The desktop retains the existing Electron/React styling and starts with followed markets.
From `gui/`, run `npm ci` then `npm run dev`. Detail tabs expose all outcome prices,
rules/history, research entries, related contracts/comparison and clipboard/file exports.
Choose **Legacy portfolio** explicitly to open the former account workspace.

### Market viewer

The research screen covers what you would otherwise open polymarket.com to check, so the
site is only needed to place an order:

- **Price history**: 1D/1W/1M/MAX chart per outcome from Data API v2 (CLOB fallback),
  with a hover readout. Each span is cached locally and refetched only after it expires.
- **Market activity**: volume, liquidity, open interest, 24h/1w change and spread. These
  come from the Gamma payload a refresh already fetches, plus one batched open-interest read.
- **Event context**: the event's title, verbatim description and page link, kept separate
  from contract rules.
- **Book depth**: top 10 levels per side, fetched only when the **Book** tab opens.
  Read-only, with no order controls.
- **Rules**: public resolution status, plus a text diff and changed fields whenever the
  rules version changes.
- **Sidebar and toolbar**: each sidebar row shows the current price and 24h change;
  **Refresh followed** updates every followed market.
- **Other venues** (information only): search Kalshi (via Adjacent's free public API, ~15-min
  delayed last trade) and Manifold (play money). Read the venue's rules beside Polymarket's,
  then confirm a link as same, near, related or mirror. Each number keeps its kind
  (real-money last trade, play-money probability). A difference in percentage points appears
  only for `same` links. Polymarket stays the only trading venue.
- **Hedge explorer** (hypothetical positions only): verify deterministic relationships
  (mutually exclusive, exhaustive, implication) so they constrain scenarios, then enter a
  primary position and see which related contracts pay where it loses. Each candidate shows
  the cost at the visible book with Polymarket's taker fee, P&L per scenario, the change in
  worst case, a class (arbitrage, full or partial hedge, no protection), baselines, and a
  Limitations block as prominent as the benefits. Expected values appear only from
  probabilities you enter. Nothing is placed.
- **Measurement specs** (M04): propose a machine-readable reading of a market's rules (IMF
  PortWatch transit-call families are parsed deterministically; anything else is entered by
  hand), check it against the quoted text and verify it. Verified specs on the same series
  derive implications automatically, for example a weekly total of at least 22 transits
  implies some day had at least 4, and the hedge explorer uses them. A rules change makes a
  spec stale and withdraws what it derived.
- **Context packets** (M05, opt-in): `packet build --context` (or **Include context** in
  Exports) adds the relationship context to the model handoff: verified constraints apart
  from hypotheses, specs and shared observables, related markets and their prices,
  catalysts, saved hedge studies with their uncovered scenarios, and other venues. The
  instructions ask how the thesis fails and which related contracts pay when it does.
  **Affected** (Relationships tab) lists every market a contract reaches within 1–3 hops.
- **Observed data** (M06, M08): import IMF PortWatch CSVs you downloaded: a chokepoint's
  chart export named after it (`hormuz.csv`), or the Daily Chokepoints table
  (Polyberg never fetches PortWatch) and every revision is kept with when it was first seen.
  For a verified spec, the Overview shows the series against the threshold, the aggregate so
  far, days remaining, missing and revised dates, and whether the data already settles it.
  Arithmetic only, never a forecast.

![Research Overview: price history, outcome quotes and activity](design/screenshots/06-research-overview.png)

![Research Book tab: read-only bid/ask depth ladders](design/screenshots/07-research-book.png)

![Research Venues tab: Kalshi and Manifold beside Polymarket with kind badges and differences](design/screenshots/08-research-venues.png)

![Linking a Kalshi candidate after reading both rule sets side by side](design/screenshots/09-research-venues-link.png)

![Research Hedge tab: scenario matrix, baselines and limitations for a hypothetical position](design/screenshots/10-research-hedge.png)

![Research Rules tab: a verified measurement spec with its rule quote and a derived implication](design/screenshots/11-research-specs.png)

![Research Relationships tab: the contracts this one affects within two hops, with each step's class](design/screenshots/12-research-affected.png)

![Research Hedge tab: a saved hedge study with its uncovered scenarios](design/screenshots/13-research-hedge-studies.png)

![Research Overview: PortWatch transit calls against a verified weekly spec, with the read-out and a revised date](design/screenshots/14-research-observed.png)

- [Research workflow and CLI reference](docs/RESEARCH_WORKFLOW.md)
- [Architecture audit and dependency inventory](docs/RESEARCH_ARCHITECTURE.md)
- [SQLite schema, migrations and backups](docs/RESEARCH_STORAGE.md)
- [Pinned research and legacy interface contracts](docs/INTERFACE_CONTRACT.md)
- [Three guaranteed synthetic example packets](examples/research/README.md)

Evidence verification, public refresh and model handoffs are manual. Rules depend on public
availability; storage is local and single-user. Future priorities are richer source capture,
scheduled refresh and optional quantitative inputs.

## Legacy portfolio reference

The sections and screenshots below describe the prior portfolio workflow. All previous
CLI argument shapes are available under `python -m polyberg.cli legacy …`. Only that
namespace loads dotenv credentials and account code. Optional account cryptography is
installed with `python -m pip install -e '.[legacy]'`. The legacy session contract remains
unchanged; its artifacts are separate from research exports.

### Legacy overview

Prediction-market research gets difficult to audit when rules, headlines,
portfolio state, and model conversations live in one long prompt. Polyberg keeps
those inputs in small, versioned files and builds a validated
`canonical_session.json` before rendering any model-specific packet.

That design provides:

- **Reproducible research** — GPT, Claude, and legacy packet views are rendered
  from the same validated session state.
- **Traceable model hand-offs** — model responses, adjudication, and trade
  tickets have explicit JSON schemas and validation steps.
- **Local-first privacy** — the repository carries sample data while real
  portfolio and order state lives in gitignored local overlays.
- **Freshness and completeness checks** — stale context, missing pricing, and
  incomplete market metadata are surfaced before review.
- **Two working surfaces** — a Python CLI for automation and an Electron/React
  desktop application for day-to-day use.
- **A narrow action boundary** — order placements remain manual; interactive and
  GUI cancellation workflows present a separate confirmation for every order.

The project is intentionally model-provider agnostic. Polyberg prepares and
validates the artifacts; the user chooses how and where to run the external
models.

## Legacy product tour

### Research dashboard

Positions, exposure, account state, context freshness, and the current research
stage are visible in one workspace.

![Polyberg research dashboard with private portfolio details redacted](design/screenshots/01-dashboard-redacted.png)

### Catalyst intake

Tweets, articles, and notes enter through a review queue. Tweet-shaped pastes
are parsed into a source and body, then tagged to a registered market before any
context file is updated.

![Polyberg catalyst intake screen with private catalyst details redacted](design/screenshots/02-intake-redacted.png)

### Packet review

The packet screen exposes prerequisites, freshness warnings, generated model
context, and the next adjudication step without hiding the on-disk artifacts.

![Polyberg packet review screen](design/screenshots/05-packet.png)

<sub>Private account, position, thesis, and catalyst details are blurred in the
portfolio-facing captures. The original UI composition and resolution are
preserved.</sub>

## How the legacy workflow works

```mermaid
flowchart LR
    A[Rules, registry, catalysts] --> D[Validated canonical session]
    B[Portfolio and open orders] --> D
    C[Public market and account reads] --> D
    D --> E[Claude packet]
    D --> F[GPT packet]
    E --> G[External model responses]
    F --> G
    G --> H[Schema validation and adjudication]
    H --> I[Human-reviewed trade ticket]
    I -. manual placement .-> J[Polymarket UI]
    I -. per-order confirmation .-> K[Cancel-only CLOB client]
```

Every packet-producing run writes a self-contained session:

```text
reports/sessions/<session_id>/
├── canonical_session.json
├── packet artifacts
└── manifest.json
```

The canonical payload is validated before anything is written. Packet artifacts
are then rendered from that payload, and `manifest.json` is written last to mark
the session complete. See the
[interface contract](docs/INTERFACE_CONTRACT.md) for the schema and failure
semantics.

## Quick start

### Requirements

- Python 3.11 or newer
- Node.js and npm for the desktop application
- Linux or Windows

### Install the Python workspace

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev,legacy]"
```

On Windows PowerShell, activate the environment with:

```powershell
.\.venv\Scripts\Activate.ps1
```

No credentials are required to work with the tracked sample data. To enable
optional live reads, copy the environment template and add only the credentials
you need:

```bash
cp .env.example .env
```

Build model-specific research packets from the local context:

```bash
python -m polyberg.cli legacy packet build --target all
```

The command writes GPT and Claude packet views plus a validated canonical
session. Generated sessions and packet outputs are gitignored.

### Run the desktop application

```bash
cd gui
npm ci
npm run dev
```

Build a desktop distribution with `npm run dist`.

## Typical legacy research loop

1. **Curate context.** Add or update resolution rules, market metadata, thesis
   notes, and catalysts.
2. **Refresh state.** Optionally import public positions, CLOB balances, open
   orders, price history, and order books through the read-only collectors.
3. **Build a session.** Polyberg validates local inputs, records one canonical
   state artifact, and renders model-specific packets.
4. **Run external reviews.** Give the same factual session to a trader prompt
   and a risk prompt, then save their structured responses.
5. **Validate and adjudicate.** Reject malformed output before it reaches the
   adjudicator or trade-ticket builder.
6. **Decide manually.** Review the final ticket and place any order yourself.
   The ladder tool can prepare a reconciliation plan; its interactive and GUI
   workflows confirm cancellations one at a time.

## Selected legacy CLI commands

Run `python -m polyberg.cli legacy --help` for the complete command surface.

| Task | Command |
|---|---|
| Build GPT and Claude packets | `python -m polyberg.cli legacy packet build --target all` |
| Build the legacy combined packet | `python -m polyberg.cli legacy build-packet` |
| Fetch read-only order books | `python -m polyberg.cli legacy fetch-books` |
| Snapshot registered markets | `python -m polyberg.cli legacy snapshot-markets` |
| Discover markets | `python -m polyberg.cli legacy search-markets --query "..."` |
| Register a market | `python -m polyberg.cli legacy registry-add --url <polymarket-url>` |
| Import read-only account state | `python -m polyberg.cli legacy import-account-snapshot` |
| Validate a model response | `python -m polyberg.cli legacy validate-response <response.json>` |
| Build adjudicator context | `python -m polyberg.cli legacy build-adjudicator-input ...` |
| Render a trade ticket | `python -m polyberg.cli legacy build-trade-ticket ...` |
| Preview ladder reconciliation | `python -m polyberg.cli legacy ladder plan` |
| Evaluate event-level payoff | `python -m polyberg.cli legacy hedge` |

## Safety model

| Capability | Support |
|---|---|
| Read public market data | Yes |
| Read positions, balances, and open orders | Yes, with optional credentials |
| Generate and validate research artifacts | Yes |
| Submit or amend orders | **No** |
| Cancel an open order | Isolated path; interactive and GUI workflows confirm per order |
| Store or use wallet private keys | **No** |
| Auto-execute model output | **No** |
| Browser automation | **No** |

The canonical session pins `mode: "research_only"` and
`execution_allowed: false` through Pydantic literals, JSON Schema constants, and
construction-time invariants. The cancel-only client is separate from the
GET-only account client and cannot place an order. The detailed credential and
request model is documented in
[Read-Only Account Connection](docs/account_connection.md).

## Local data and privacy

Tracked context files contain sample data so a fresh clone is usable. Promotion
commands write real positions and orders to gitignored siblings:

| Tracked sample | Private local overlay |
|---|---|
| `context/portfolio_current.yaml` | `context/portfolio_current.local.yaml` |
| `context/open_orders.yaml` | `context/open_orders.local.yaml` |
| `live/target_ladders.yaml` | `live/target_ladders.local.yaml` |

Credentials belong in `.env`, which is also gitignored. Canonical sessions,
generated reports, live order books, and the append-only order log are excluded
from version control because they can reveal account activity.

Use the import and promotion commands instead of copying real account data into
the tracked sample files. See
[Read-Only Account Connection](docs/account_connection.md) for setup details.

## Project structure

```text
src/polyberg/
├── packet_builder/   # canonical session collection and packet renderers
├── collectors/       # public and authenticated read-only data clients
├── ladder/           # reconciliation, validation, and cancel-only execution
├── cli.py            # Python command surface
└── validators.py     # JSON Schema and cross-field validation

gui/                  # Electron, React, and TypeScript desktop application
context/              # rules, catalysts, registry, and sample state
prompts/               # trader, risk, and adjudicator prompt contracts
schemas/              # versioned JSON Schema contracts
tests/                # Python unit and integration-style tests
docs/                 # interface and account-connection documentation
design/               # design notes and screenshots
```

## Development

```bash
# Python
make test
make lint

# Desktop application
cd gui
npm run typecheck
npm test
```

The Python tests use injected HTTP fakes for collectors and ladder actions; they
do not place real orders. GUI tests run with Vitest.

## Improvement blueprint

The highest-value next steps are deliberately weighted toward reliability and
portfolio readiness before adding more surface area:

1. **Establish a green CI quality gate.** Run the Python suite, Ruff, TypeScript
   checks, Vitest, and production builds on every pull request; add an opt-in
   smoke test for live market snapshots.
2. **Create a deterministic demo mode.** Ship a synthetic research session and
   automate privacy-safe screenshot capture so product documentation never
   depends on personal portfolio data.
3. **Unify private-overlay handling.** Route every private context type through
   one resolver and add a repository check that rejects accidental wallet,
   position, or generated-session data.
4. **Harden the external contracts.** Reconcile the documented cancel exception,
   add contract tests around CLOB request signing, and version any future schema
   changes with migrations.
5. **Improve research measurement.** Archive aged catalysts automatically,
   capture the market price at intake time, and backtest signal accuracy and
   source quality after resolution.
6. **Add release engineering.** Provide a first-class `polyberg` CLI entry point,
   versioned changelogs, and reproducible Electron installers for supported
   platforms.

The working backlog and implementation notes live in [TODO.md](TODO.md).

## License

Polyberg is available under the [MIT License](LICENSE).
