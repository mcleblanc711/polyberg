import { useEffect, useState } from 'react'
import { HEDGE_CLASSES, SIDES, SIZING_MODES, type HedgeAnalysis, type HedgeCandidate, type HedgeStudySaved, type HedgeStudySummary, type ResearchMarket, type ResearchRequest, type Side, type SizingMode } from '../../../shared/research'
import { attempt, shares, when } from './common'
import { useResearch } from './ResearchProvider'

// Research only: every position here is hypothetical and typed in. Nothing is placed.
export const money = (value: number | null | undefined): string =>
  value == null ? '—' : `${value > 0 ? '+' : value < 0 ? '−' : ''}$${Math.abs(value).toFixed(2)}`
const plain = (value: number | null | undefined): string => value == null ? '—' : `$${value.toFixed(2)}`
const CLASS_LABEL: Record<typeof HEDGE_CLASSES[number], string> = {
  guaranteed_arbitrage: 'Guaranteed arbitrage', full_downside_hedge: 'Full downside hedge',
  partial_hedge: 'Partial hedge', no_protection: 'No protection'
}
const candidateKey = (c: HedgeCandidate): string => `${c.market}:${c.side}`
// Class first, then capital efficiency (higher first); depth only breaks ties.
export const sortCandidates = (candidates: HedgeCandidate[]): HedgeCandidate[] => [...candidates].sort((a, b) =>
  HEDGE_CLASSES.indexOf(a.kind) - HEDGE_CLASSES.indexOf(b.kind)
  || (b.capital_efficiency ?? -Infinity) - (a.capital_efficiency ?? -Infinity)
  || Number(a.insufficient_depth) - Number(b.insufficient_depth))
// Apply re-sends the analysis request as it was, adding only the probabilities.
export const withProbabilities = (shown: ResearchRequest, probabilities: Record<string, number>): ResearchRequest =>
  ({...shown, scenario_probabilities: probabilities})
const SIZING_LABEL: Record<SizingMode, string> = {
  shares: 'Hedge shares', budget: 'Budget ($)', max_loss_in_target: 'Max loss in target ($)', min_retained_profit: 'Min retained profit ($)'
}

export function ScenarioMatrix({candidate}: {candidate: HedgeCandidate}): JSX.Element {
  const incremental = candidate.scenarios.some(r => r.combined_incremental != null)
  return <div className="research-table-wrap"><table className="hedge-matrix"><thead>
    <tr><th rowSpan={2}>Scenario</th><th colSpan={3}>Lifetime (from entry)</th>{incremental && <th colSpan={3}>Incremental (from exit value)</th>}<th rowSpan={2}>Status</th></tr>
    <tr><th>Primary</th><th>Hedge</th><th>Combined</th>{incremental && <><th>Primary</th><th>Hedge</th><th>Combined</th></>}</tr>
  </thead><tbody>{candidate.scenarios.map(r => <tr key={r.key} className={r.losing && !r.covered ? 'uncovered' : ''}>
    <th title={r.key}>{r.label}{r.probability != null && <small> · p={r.probability}</small>}</th>
    <td>{money(r.primary_lifetime)}</td><td>{money(r.hedge)}</td><td><strong>{money(r.combined_lifetime)}</strong></td>
    {/* The new hedge is bought now, so its net is the same in both views. */}
    {incremental && <><td>{money(r.primary_incremental)}</td><td>{money(r.hedge)}</td><td>{money(r.combined_incremental)}</td></>}
    <td>{r.losing ? (r.covered ? 'losing · covered' : 'losing · UNCOVERED') : 'not losing'}</td>
  </tr>)}</tbody></table></div>
}

export function Limitations({analysis, candidate}: {analysis: HedgeAnalysis; candidate?: HedgeCandidate}): JSX.Element {
  const labels = new Map(candidate?.scenarios.map(r => [r.key, r.label]))
  return <section className="research-card hedge-limitations" aria-label="Limitations"><h3>Limitations</h3><ul>
    {candidate && <li className={candidate.uncovered.length ? 'warning' : ''}>Uncovered losing scenarios: {candidate.uncovered.length ? candidate.uncovered.map(k => labels.get(k) || k).join('; ') : 'none'}</li>}
    {candidate?.worst_case_change != null && candidate.worst_case_change < 0 && <li className="warning">Worst case increases by {plain(-candidate.worst_case_change)}</li>}
    {candidate?.insufficient_depth && <li className="warning">Insufficient visible depth: evaluated at {shares(candidate.hedge_shares)} shares; never reported as arbitrage</li>}
    {candidate?.warnings.map(w => <li key={w}>{w}</li>)}
    <li>{analysis.fees}</li>
    <li>Probabilities: {candidate ? candidate.probabilities : analysis.probabilities}</li>
    {/* The fee and probability lines are shown above, per candidate. */}
    {analysis.limitations.filter(l => !l.startsWith('fees:') && !l.startsWith('probabilities:')).map(l => <li key={l}>{l}</li>)}
    {analysis.warnings.map(w => <li key={w} className="warning">{w}</li>)}
  </ul></section>
}

function Benefits({candidate}: {candidate: HedgeCandidate}): JSX.Element {
  return <section className="research-card" aria-label="Hedge figures"><h3>{CLASS_LABEL[candidate.kind]} · {candidate.side} {candidate.label}</h3><dl>
    <dt>Hedge</dt><dd>{shares(candidate.hedge_shares)} shares for {plain(candidate.hedge_cost)}{candidate.fill?.average_price != null && ` (VWAP ${(candidate.fill.average_price * 100).toFixed(2)}¢, fees ${plain(candidate.fill.fees)})`}</dd>
    <dt>Combined worst / best</dt><dd>{money(candidate.min_pnl)} / {money(candidate.max_pnl)}</dd>
    <dt>Change in worst case</dt><dd>{money(candidate.worst_case_change)}</dd>
    <dt>If the primary wins</dt><dd>{money(candidate.primary_win_pnl)}</dd>
    <dt>Target scenario</dt><dd>{candidate.target_scenario ? `${candidate.scenarios.find(r => r.key === candidate.target_scenario)?.label}: ${money(candidate.target_pnl)}` : 'none'}</dd>
    <dt>Capital efficiency</dt><dd>{candidate.capital_efficiency == null ? '—' : `${candidate.capital_efficiency.toFixed(2)} loss reduced per $1`}</dd>
    <dt>Expected P&L</dt><dd>{candidate.expected_pnl == null ? `unavailable (${candidate.probabilities})` : money(candidate.expected_pnl)}</dd>
    <dt>P(loss) · expected shortfall</dt><dd>{candidate.probability_of_loss == null ? 'unavailable' : `${(candidate.probability_of_loss * 100).toFixed(1)}% · ${plain(candidate.expected_shortfall)}`}</dd>
  </dl></section>
}

export function HedgeResult({analysis, selected, onSelect, onProbabilities}: {analysis: HedgeAnalysis; selected?: string; onSelect?: (key: string) => void
  onProbabilities?: (probabilities: Record<string, number>) => void}): JSX.Element {
  const [chosen, setChosen] = useState<string | undefined>(selected)
  const rows = sortCandidates(analysis.candidates)
  const candidate = rows.find(c => candidateKey(c) === chosen) ?? rows[0] as HedgeCandidate | undefined
  // Probabilities already applied stay in their inputs.
  const [probabilities, setProbabilities] = useState<Record<string, string>>(() => Object.fromEntries(
    (candidate?.scenarios ?? []).filter(r => r.probability != null).map(r => [r.key, String(r.probability)])))
  const choose = (c: HedgeCandidate): void => { setChosen(candidateKey(c)); onSelect?.(candidateKey(c)) }
  return <section className="research-stack">
    <div className="hedge-baselines" aria-label="Baselines">{analysis.baselines.map(b => <article key={b.name} className="research-card"><strong>{b.name === 'unchanged' ? 'Hold unchanged' : b.name === 'exit' ? 'Exit now' : `Reduce ${Math.round(analysis.reduce_fraction * 100)}%`}</strong>
      <p>{b.available ? `${money(b.min_pnl)} to ${money(b.max_pnl)}` : 'unavailable'}</p><small>{b.description}</small>{b.warnings.map(w => <p className="warning" key={w}>{w}</p>)}</article>)}</div>
    {analysis.candidates.length === 0 ? <p className="muted">No candidate contracts. Relate markets on the Relationships tab, or name candidates.</p>
      : <div className="research-table-wrap"><table><thead><tr><th>Candidate</th><th>Side</th><th>Class</th><th>Shares</th><th>Cost</th><th>Worst</th><th>Δ worst</th><th>Efficiency</th></tr></thead>
        <tbody>{rows.map(c => <tr key={candidateKey(c)} className={c === candidate ? 'selected' : ''} onClick={() => choose(c)}>
          <th>{c.label}</th><td>{c.side}</td><td>{CLASS_LABEL[c.kind]}{c.insufficient_depth && <span className="warning"> · insufficient depth</span>}</td>
          <td>{shares(c.hedge_shares)}</td><td>{plain(c.hedge_cost)}</td><td>{money(c.min_pnl)}</td><td>{money(c.worst_case_change)}</td><td>{c.capital_efficiency == null ? '—' : c.capital_efficiency.toFixed(2)}</td>
        </tr>)}</tbody></table></div>}
    {candidate && <>
      <div className="hedge-summary"><Benefits candidate={candidate} /><Limitations analysis={analysis} candidate={candidate} /></div>
      <h3>Scenario matrix</h3><ScenarioMatrix candidate={candidate} />
      {onProbabilities && <form className="research-form" onSubmit={e => { e.preventDefault(); onProbabilities(Object.fromEntries(candidate.scenarios.map(r => [r.key, Number(probabilities[r.key] || 0)]))) }}>
        <small>Optional. Expected values appear only from probabilities you enter; they must sum to 1.</small>
        <div className="research-row">{candidate.scenarios.map(r => <label key={r.key}>P({r.label})<input inputMode="decimal" value={probabilities[r.key] || ''} onChange={e => setProbabilities({...probabilities, [r.key]: e.target.value})} /></label>)}</div>
        <button>Apply probabilities to this candidate</button>
      </form>}
    </>}
    {!candidate && <Limitations analysis={analysis} />}
    {analysis.constraints.length > 0 && <div className="research-card"><h3>Constraints used</h3>{analysis.constraints.map(c => <p key={c.provenance + c.members.join()}>{c.kind}({c.members.join(', ')}) · {c.provenance}</p>)}</div>}
    {analysis.context.length > 0 && <div className="research-card"><h3>Context only (never constrains)</h3>{analysis.context.map(c => <p key={c.relationship_id}>{c.from_market} · {c.kind} · {c.to_market} — {c.reason}</p>)}</div>}
    {analysis.excluded.map(e => <p className="muted" key={e.market_id}>Excluded {e.market_id}: {e.reason}</p>)}
  </section>
}

// The request a study saves: the analysis shown, as it was asked for, with the note.
export const studyRequest = (shown: ResearchRequest, note: string): ResearchRequest =>
  ({...shown, operation: 'hedge_save', ...(note.trim() ? {text: note.trim()} : {})})

export function SavedStudies({studies}: {studies: HedgeStudySummary[]}): JSX.Element {
  if (!studies.length) return <p className="muted">No saved studies yet. Saved studies appear in context packets (v2).</p>
  return <ul className="hedge-studies">{studies.map(s => <li key={s.study_id}><strong>Study {s.study_id}</strong> · {s.primary_side} {s.primary_shares} @ {s.primary_entry_price} · {s.sizing_mode} {s.sizing_value}{s.note && ` · ${s.note}`}
    <small className="muted"> · computed {when(s.computed_at)}</small>
    <ul>{s.candidates.map(c => <li key={`${c.market}:${c.side}`}>{c.side} {c.market}: {c.kind} · {money(c.min_pnl)} to {money(c.max_pnl)} · uncovered: {c.uncovered.length ? c.uncovered.map((k, i) => `${c.uncovered_labels[i] ?? k} [${k}]`).join('; ') : 'none'}</li>)}</ul></li>)}</ul>
}

function SaveStudy({marketId, shown}: {marketId: string; shown: ResearchRequest | null}): JSX.Element {
  const {request, loading} = useResearch()
  const [note, setNote] = useState('')
  const [saved, setSaved] = useState<number | null>(null)
  const [studies, setStudies] = useState<HedgeStudySummary[]>([])
  useEffect(() => {
    let alive = true
    void window.research.request<{studies: {summary: HedgeStudySummary}[]}>({operation: 'hedge_studies', market: marketId})
      .then(r => { if (alive) setStudies(r.studies.map(s => s.summary)) }).catch(() => undefined)
    return () => { alive = false }
  }, [marketId, saved])
  return <section className="research-card" aria-label="Saved hedge studies"><h3>Saved hedge studies</h3>
    {shown && <div className="research-row"><label>Study note · optional<input value={note} maxLength={2000} onChange={e => setNote(e.target.value)} /></label>
      <button disabled={loading} onClick={() => attempt(async () => { const r = await request<HedgeStudySaved>(studyRequest(shown, note)); setSaved(r.study_id); setNote('') })}>Save study</button></div>}
    {saved != null && <p className="success">Saved study {saved}. It re-ran the analysis against current books and stored the result.</p>}
    <SavedStudies studies={studies} />
  </section>
}

export function HedgePanel({market}: {market: ResearchMarket}): JSX.Element {
  const {request, loading} = useResearch()
  const [side, setSide] = useState<Side>('YES')
  const [count, setCount] = useState('100')
  const [entry, setEntry] = useState('0.50')
  const [mode, setMode] = useState<SizingMode>('shares')
  const [value, setValue] = useState('50')
  const [fee, setFee] = useState('')
  const [candidates, setCandidates] = useState('')
  const [analysis, setAnalysis] = useState<HedgeAnalysis | null>(null)
  const [runs, setRuns] = useState(0)
  // The request behind the analysis shown; Apply re-sends exactly it, adding probabilities,
  // so the candidates (and so the scenarios) stay the ones the user entered probabilities for.
  const [shown, setShown] = useState<ResearchRequest | null>(null)
  const [selected, setSelected] = useState<string | undefined>()
  const id = market.identification.market_id
  const send = (body: ResearchRequest): void => attempt(async () => {
    const result = await request<HedgeAnalysis>(body)
    setShown(body)
    setRuns(n => n + 1)
    setAnalysis(result)
  })
  const run = (): void => {
    const named = candidates.split(/[\s,]+/).filter(Boolean)
    setSelected(undefined)
    send({operation: 'hedge', primary: {market: id, side, shares: Number(count), entry_price: Number(entry)},
      sizing: {mode, value: Number(value)}, ...(fee ? {fee_rate: Number(fee)} : {}), ...(named.length ? {candidates: named} : {})})
  }
  return <section className="research-stack"><h2>Hedge explorer</h2>
    <p className="muted">Research only. Enter a hypothetical primary position; nothing is read from an account and nothing is placed.</p>
    <form className="research-form" onSubmit={e => { e.preventDefault(); run() }}>
      <div className="research-row">
        <label>Primary side<select value={side} onChange={e => setSide(e.target.value as Side)}>{SIDES.map(s => <option key={s}>{s}</option>)}</select></label>
        <label>Primary shares<input inputMode="decimal" required value={count} onChange={e => setCount(e.target.value)} /></label>
        <label>Entry price (0–1)<input inputMode="decimal" required value={entry} onChange={e => setEntry(e.target.value)} /></label>
      </div>
      <div className="research-row">
        <label>Sizing<select value={mode} onChange={e => setMode(e.target.value as SizingMode)}>{SIZING_MODES.map(m => <option key={m} value={m}>{SIZING_LABEL[m]}</option>)}</select></label>
        <label>{SIZING_LABEL[mode]}<input inputMode="decimal" required value={value} onChange={e => setValue(e.target.value)} /></label>
        <label>Taker fee rate · blank uses the market's schedule<input inputMode="decimal" value={fee} onChange={e => setFee(e.target.value)} placeholder="e.g. 0.05" /></label>
      </div>
      <label>Candidate market IDs · blank uses related and same-event markets<input value={candidates} onChange={e => setCandidates(e.target.value)} /></label>
      <button className="primary" disabled={loading}>Analyse hedges</button>
    </form>
    {analysis && <HedgeResult key={runs} analysis={analysis} selected={selected} onSelect={setSelected}
      onProbabilities={p => shown && send(withProbabilities(shown, p))} />}
    <SaveStudy marketId={id} shown={analysis ? shown : null} />
  </section>
}
