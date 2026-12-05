# Hedge Calculator

## CPI print
_cpi · neg-risk verified · capital at risk $54.85_
> you do not hold/track every band — the 'no tracked band' row is a real outcome (some untracked band wins).

Legs:
- [held] 2.5-2.9% · YES 77 @ 0.3330 (cost $25.64)
- [held] 3.0-3.4% · NO 41 @ 0.7123 (cost $29.20)

| if winner is | net P&L | return |
|---|---:|---:|
| 2.5-2.9% | $63.15 | +115.2% |
| 3.0-3.4% | -$54.85 | -100.0% |
| no tracked band resolves YES | -$13.85 | -25.2% |

**worst** -$54.85 (3.0-3.4%) · **best** $63.15 (2.5-2.9%)
worst-case drawdown -$54.85 (not fully hedged)

## Custom group
_custom · EXCLUSIVITY UNVERIFIED · capital at risk $63.00_
> custom group (markets not in a shared event) — payoffs assume exactly one leg's market resolves YES; confirm they are exclusive

Legs:
- [held] Party finishes 3rd · YES 100 @ 0.6000 (cost $60.00)
- [what-if] Party finishes 2nd · YES 60 @ 0.0500 (cost $3.00)

| if winner is | net P&L | return |
|---|---:|---:|
| Party finishes 2nd | -$3.00 | -4.8% |
| Party finishes 3rd | $37.00 | +58.7% |
| no tracked band resolves YES | -$63.00 | -100.0% |

**worst** -$63.00 (no tracked band resolves YES) · **best** $37.00 (Party finishes 3rd)
worst-case drawdown -$63.00 (not fully hedged)

## Peace deal
_peace · EXCLUSIVITY UNVERIFIED · capital at risk $52.10_
> ⚠ exclusivity unverified — this event was not recorded as neg-risk; payoffs assume exactly one band resolves YES. Confirm before trusting.

Legs:
- [held] by April · NO 50 @ 0.9100 (cost $45.50)
- [held] by June · YES 30 @ 0.2200 (cost $6.60)

| if winner is | net P&L | return |
|---|---:|---:|
| by April | -$52.10 | -100.0% |
| by June | $27.90 | +53.6% |
| no tracked band resolves YES | -$2.10 | -4.0% |

**worst** -$52.10 (by April) · **best** $27.90 (by June)
worst-case drawdown -$52.10 (not fully hedged)

## Ships this week
_ships · neg-risk verified · capital at risk $177.77_

Legs:
- [held] <25 · NO 103.5 @ 0.3700 (cost $38.30)
- [held] 25-49 · NO 97.25 @ 0.4100 (cost $39.87)
- [held] 50+ · NO 120 @ 0.8300 (cost $99.60)

| if winner is | net P&L | return |
|---|---:|---:|
| 25-49 | $45.73 | +25.7% |
| 50+ | $22.98 | +12.9% |
| <25 | $39.48 | +22.2% |

**worst** $22.98 (50+) · **best** $45.73 (25-49)
**✅ profit locked in: ≥ $22.98 whatever resolves**
