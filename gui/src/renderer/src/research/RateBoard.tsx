import { useEffect, useState } from 'react'
import { RATE_BUCKET_LABELS, type RateBank, type RateBoardResult, type RateBucketCell, type ResearchRequest } from '../../../shared/research'
import { useLocalState } from '../lib/useLocalState'
import { px, signedPx, when } from './common'
import { useResearch } from './ResearchProvider'

// Rate-meetings board: each bank's upcoming decisions side by side, so a repricing of one
// meeting can be read against the others. Read-only: nothing here relates or constrains markets.
export const BOARD_SINCE_KEY = 'polyberg:research.boardSince'
export const SINCE_PRESETS = [['', 'No comparison'], ['1h', '1 h ago'], ['6h', '6 h ago'], ['24h', '24 h ago']] as const

// '' = none, '1h'/'6h'/'24h' = that long before now, anything else = a time the user chose.
export function sinceIso(choice: string, now: Date): string | undefined {
  if (!choice) return undefined
  const hours = /^(\d+)h$/.exec(choice)
  if (hours) return new Date(now.getTime() - Number(hours[1]) * 3600000).toISOString()
  const at = new Date(choice)
  return Number.isNaN(at.getTime()) ? undefined : at.toISOString()
}

// The datetime-local value (local wall time, to the minute) for an instant.
export function localInput(at: Date): string {
  const pad = (n: number): string => String(n).padStart(2, '0')
  return `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())}T${pad(at.getHours())}:${pad(at.getMinutes())}`
}

// Σ is flagged when it is more than three points from 1, compared in millionths (the payload's
// precision) so that exactly three points is not flagged.
export const sumOff = (sum: number): boolean => Math.round(Math.abs(sum - 1) * 1e6) > 30000

export const boardRequest = (project: string | undefined, since: string | undefined): ResearchRequest =>
  ({operation: 'rate_board', ...(project ? {project} : {}), ...(since ? {since} : {})})

// The sign follows the rounded value, so a move too small to show reads 0.0, never −0.0.
export const bps = (value: number | null | undefined): string => {
  if (value == null) return '—'
  const shown = Math.round(value * 10) / 10
  return `${shown > 0 ? '+' : shown < 0 ? '−' : ''}${Math.abs(shown).toFixed(1)} bp`
}

// Colour only a move that shows: 0.05¢ for prices, 0.05 bp for expectations.
export const tone = (delta: number | null | undefined, shown = 0.0005): string =>
  delta == null || Math.abs(delta) < shown ? '' : delta > 0 ? 'up' : 'down'

function Cell({cell, compare, onOpen}: {cell: RateBucketCell | null; compare: boolean; onOpen: (id: string) => void}): JSX.Element {
  if (!cell) return <td className="muted">—</td>
  return <td><button className="rate-cell" title={`${cell.question}\n${cell.price_source || 'no price'} · ${when(cell.retrieved_at)}`} onClick={() => onOpen(cell.market_id)}>
    <span>{px(cell.price)}</span>
    {compare && <b className={tone(cell.delta)}>{cell.delta == null ? 'no baseline' : signedPx(cell.delta)}</b>}
  </button></td>
}

function Expected({value, baseline, compare}: {value: number | null; baseline: number | null; compare: boolean}): JSX.Element {
  const moved = value != null && baseline != null ? value - baseline : null
  return <td><span>{bps(value)}</span>{compare && <b className={tone(moved, 0.05)}>{moved == null ? 'no baseline' : `${bps(moved)} since`}</b>}</td>
}

export function BankBoard({bank, compare, onOpen}: {bank: RateBank; compare: boolean; onOpen: (id: string) => void}): JSX.Element {
  return <section className="research-card rate-bank" aria-label={bank.name}><h3>{bank.name}</h3>
    {bank.last_decision && <p className="muted">Last decision: <strong>{bank.last_decision.title}</strong> · {bank.last_decision.settled_bucket ? `settled ${bank.last_decision.settled_bucket} (Yes price ≥ 99¢; not the official record)` : 'ended, not settled in prices yet'}{bank.earlier_decisions > 0 && ` · ${bank.earlier_decisions} earlier hidden`}</p>}
    {bank.last_decision?.warnings.map(w => <p className="warning" key={w}>Last decision: {w}</p>)}
    {bank.meetings.length > 0 ? <table className="rate-board"><thead><tr><th>Meeting</th>{RATE_BUCKET_LABELS.map(l => <th key={l}>{l}</th>)}<th>Σ</th><th>E[Δ]</th><th>Cumulative E[Δ]</th></tr></thead>
      <tbody>{bank.meetings.map(m => <tr key={m.event_id}><th><span>{m.title}</span><small className="muted">ends {m.trading_end ? m.trading_end.slice(0, 10) : '—'}</small>{m.warnings.map(w => <small className="warning" key={w}>{w}</small>)}</th>
        {m.buckets.map((c, i) => <Cell key={i} cell={c} compare={compare} onOpen={onOpen} />)}
        <td className={sumOff(m.sum) ? 'warning' : ''}>{m.sum.toFixed(3)}</td>
        <Expected value={m.expected_change_bps} baseline={m.baseline_expected_change_bps} compare={compare} />
        <Expected value={m.cumulative_expected_bps} baseline={m.baseline_cumulative_expected_bps} compare={compare} />
      </tr>)}</tbody></table> : <p className="muted">No upcoming meeting stored for this bank.</p>}
    {bank.other_markets.map(o => <details key={o.event_id} className="rate-other"><summary>{o.title}{o.ended && <> <span className="badge ended">ended</span></>} · {o.markets.length} contracts · raw prices</summary>
      {o.warnings.map(w => <p className="warning" key={w}>{w}</p>)}
      <ul>{o.markets.map(m => <li key={m.market_id}><button className="research-link" onClick={() => onOpen(m.market_id)}>{m.question}</button>{m.ended && <> <span className="badge ended">ended</span></>} {px(m.price)}{compare && <b className={tone(m.delta)}> {m.delta == null ? 'no baseline' : signedPx(m.delta)}</b>}</li>)}</ul>
    </details>)}
  </section>
}

export function RateBoard({project, onOpen, onClose}: {project?: string; onOpen: (id: string) => void; onClose: () => void}): JSX.Element {
  // The provider reloads after every refresh and on database changes, so the board does too.
  const {data} = useResearch()
  const [choice, setChoice] = useLocalState(BOARD_SINCE_KEY, '')
  // Each answer is kept with the project and comparison it was asked for, and shown only while
  // they are still the ones selected: another project's rows are never shown under this heading.
  const key = JSON.stringify([project ?? null, choice])
  const [answer, setAnswer] = useState<{key: string; result?: RateBoardResult; failed?: string} | null>(null)
  const custom = choice !== '' && !SINCE_PRESETS.some(([value]) => value === choice)
  useEffect(() => {
    let alive = true
    void window.research.request<RateBoardResult>(boardRequest(project, sinceIso(choice, new Date())))
      .then(r => { if (alive) setAnswer({key, result: r}) }).catch((e: Error) => { if (alive) setAnswer({key, failed: e.message}) })
    return () => { alive = false }
  }, [project, choice, data, key])
  const current = answer && answer.key === key ? answer : null
  const result = current?.result ?? null
  const failed = current?.failed ?? null
  const compare = !!result?.since
  return <section className="research-stack" aria-label="Rate meetings"><div className="research-row"><h2>Rate meetings · {project || 'followed markets'}</h2><button onClick={onClose}>Close</button></div>
    <div className="research-row"><label>Compare with<select aria-label="Compare with" value={custom ? 'custom' : choice} onChange={e => setChoice(e.target.value === 'custom' ? localInput(new Date(Date.now() - 3600000)) : e.target.value)}>
      {SINCE_PRESETS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}<option value="custom">A chosen time…</option></select></label>
      {custom && <label>Time (local)<input type="datetime-local" aria-label="Comparison time" value={choice} onChange={e => setChoice(e.target.value)} /></label>}
      {compare && result && <small className="muted">Δ against the latest snapshot at or before {when(result.since)}</small>}</div>
    {failed ? <p className="warning">{failed}</p> : !result ? <p className="muted">Loading…</p> : <>
      {result.banks.length === 0 && <p className="muted">No central-bank decision markets are stored here. Follow a “Bank of Canada Decision in …” or “Fed Decision in …” event.</p>}
      {result.banks.map(b => <BankBoard key={b.bank} bank={b} compare={compare} onOpen={onOpen} />)}
      <small className="muted">Prices are Yes midpoints (or the displayed price) of the latest refresh. Σ is the raw sum, never rescaled. {result.assumption} {result.cumulative_note} Buckets are read from contract questions by fixed patterns; check the rules before relying on one.</small>
    </>}
  </section>
}
