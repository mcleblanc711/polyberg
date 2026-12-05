import { useEffect, useState, type FormEvent } from 'react'
import { AGGREGATIONS, REVISION_POLICIES, SPEC_OPERATORS, validateSpecFields, type MeasurementSpec, type ResearchMarket, type SpecEntry, type SpecFields, type SpecProposal } from '../../../shared/research'
import { attempt, when } from './common'
import { useResearch } from './ResearchProvider'

const STATUS_TEXT: Record<MeasurementSpec['effective'], string> = {
  proposed: 'Proposed: not used until you verify it',
  verified: 'Verified: derives implications with matching specs',
  rejected: 'Rejected',
  stale: 'Stale: the rules, title or trading start changed since this spec was written; it does not count as verified'
}

const MEANS: string[] = ['MEAN', 'ROLLING_MEAN_ON', 'MAX_ROLLING_MEAN']

export function condition(spec: SpecFields): string {
  return spec.operator === 'between' ? `between ${spec.band_low} and ${spec.band_high}` : `${spec.operator} ${spec.threshold}`
}

export function describeSpec(spec: SpecFields): string {
  const rolling = spec.rolling_days ? `${spec.rolling_days}-day ` : ''
  const window = spec.aggregation === 'ROLLING_MEAN_ON' ? `on ${spec.window_end}` : `${spec.window_start || 'unknown start'} → ${spec.window_end}`
  return `${rolling}${spec.aggregation} of ${spec.observable_key} ${window} ${condition(spec)}`
}

// The current spec as the Rules sub-tab shows it. Pure, so tests can render it.
export function SpecCard({entry, busy, onReview}: {entry: SpecEntry; busy?: boolean; onReview?: (specId: number, verify: boolean) => void}): JSX.Element {
  const spec = entry.current
  if (!spec) return <div className="research-card"><h3>Measurement spec</h3><p className="muted">No measurement spec. Propose one from the rules, or enter it by hand.</p></div>
  return <div className="research-card spec-card">
    <div className="research-row"><h3>Measurement spec #{spec.spec_id}</h3><span className={`badge spec-${spec.effective}`}>{spec.effective}</span></div>
    <p>{STATUS_TEXT[spec.effective]}</p>{spec.stale_reason && <p className="warning">Stale because {spec.stale_reason}.</p>}
    <p><strong>{describeSpec(spec)}</strong></p>
    <dl>
      <dt>Rounding</dt><dd>{spec.rounding || (MEANS.includes(spec.aggregation) ? 'Unknown (mean derivations refuse)' : 'None stated')}</dd>
      <dt>Revision policy</dt><dd>{spec.revision_policy}</dd>
      <dt>Vessel scope</dt><dd>{spec.vessel_scope}</dd>
      <dt>Source</dt><dd>{spec.source} · {when(spec.created_at)} · rules v{spec.rules_version_id}</dd>
    </dl>
    <blockquote className="verbatim spec-quote">{spec.rule_quote}</blockquote>
    {spec.note && <small>{spec.note}</small>}
    {onReview && spec.effective !== 'rejected' && <div className="research-row">
      {spec.identity_stale && <p className="hint">Propose the spec again or edit it: re-verifying cannot carry it over.</p>}
      {spec.effective !== 'verified' && !spec.identity_stale && <button disabled={busy} onClick={() => onReview(spec.spec_id, true)}>{spec.stale ? 'Re-verify against current rules' : 'Verify spec'}</button>}
      <button disabled={busy} onClick={() => onReview(spec.spec_id, false)}>Reject spec</button>
    </div>}
    {entry.derivations.length > 0 && <><h4>Derivations</h4><ul className="spec-derivations">{entry.derivations.map(d => <li key={`${d.from_spec}:${d.to_spec}`}>
      {d.rule ? <><strong>{d.from_market} ⇒ {d.to_market}</strong> · {d.rule} (specs {d.from_spec}, {d.to_spec}): {d.reason}</> : <span className="muted">{d.from_market} / {d.to_market}: nothing derived ({d.reason})</span>}
    </li>)}</ul></>}
  </div>
}

// Sibling markets whose current spec reads the same observable series.
export function SharedObservables({entry}: {entry: SpecEntry | null}): JSX.Element | null {
  if (!entry?.current) return null
  return <div className="research-card"><h3>Shared observable · {entry.current.observable_key}</h3>
    {entry.siblings.length === 0 ? <p className="muted">No other market's spec reads this series.</p>
      : <ul>{entry.siblings.map(s => <li key={s.market_id}>{s.market_id} · {s.question} <span className={`badge spec-${s.effective}`}>{s.effective}</span></li>)}</ul>}
  </div>
}

export function useSpec(marketId: string): [SpecEntry | null, () => void] {
  const {loading} = useResearch()
  const [entry, setEntry] = useState<SpecEntry | null>(null)
  const [tick, setTick] = useState(0)
  useEffect(() => {
    let alive = true
    void window.research.request<{specs: SpecEntry[]}>({operation: 'specs', market_ids: [marketId]}).then(r => { if (alive) setEntry(r.specs[0] || null) }).catch(() => undefined)
    return () => { alive = false }
  }, [marketId, loading, tick])
  return [entry, () => setTick(t => t + 1)]
}

const blank = (quote: string): Record<string, string> => ({
  observable_key: '', aggregation: 'SUM', window_start: '', window_end: '', rolling_days: '', operator: '>=', threshold: '',
  band_low: '', band_high: '', rounding: '', revision_policy: 'unknown', vessel_scope: '', rule_quote: quote, note: ''
})
const fromSpec = (spec: MeasurementSpec): Record<string, string> => Object.fromEntries(Object.entries(blank('')).map(([k]) => [k, spec[k as keyof SpecFields] == null ? '' : String(spec[k as keyof SpecFields])]))

// Form strings to a spec: empty optional fields are left out, numbers parsed, and only the
// condition fields the chosen operator uses are sent (the hidden ones keep their old values).
export function specFromForm(form: Record<string, string>): SpecFields {
  const spec: Record<string, unknown> = {}
  const unused = form.operator === 'between' ? ['threshold'] : ['band_low', 'band_high']
  for (const [key, raw] of Object.entries(form)) {
    const value = raw.trim()
    if (value === '' || unused.includes(key)) continue
    spec[key] = ['rolling_days', 'threshold', 'band_low', 'band_high'].includes(key) ? Number(value) : value
  }
  return validateSpecFields(spec)
}

export function SpecPanel({market}: {market: ResearchMarket}): JSX.Element {
  const {request, loading} = useResearch()
  const id = market.identification.market_id
  const [entry, reload] = useSpec(id)
  const [proposal, setProposal] = useState<SpecProposal | null>(null)
  const [form, setForm] = useState<Record<string, string> | null>(null)
  const [error, setError] = useState('')
  const set = (key: string) => (e: {target: {value: string}}) => setForm(f => f && {...f, [key]: e.target.value})
  const save = (e: FormEvent) => {
    e.preventDefault()
    let spec: SpecFields
    try { spec = specFromForm(form || {}) } catch (err) { setError((err as Error).message); return }
    setError('')
    attempt(async () => { await request({operation: 'spec_set', market: id, spec}); setForm(null); reload() })
  }
  return <section className="research-stack">
    <h2>Measurement spec</h2>
    <SpecCard entry={entry || {market_id: id, current: null, history: [], siblings: [], derivations: []}} busy={loading}
      onReview={(specId, verify) => attempt(async () => { await request({operation: verify ? 'spec_verify' : 'spec_reject', spec_id: specId}); reload() })} />
    <div className="research-row">
      <button disabled={loading || !market.rules} onClick={() => attempt(async () => { const r = await request<{proposals: SpecProposal[]}>({operation: 'spec_propose', market: id}); setProposal(r.proposals[0]); reload() })}>Propose from rules</button>
      <button disabled={loading || !market.rules} onClick={() => setForm(entry?.current ? fromSpec(entry.current) : blank(''))}>{entry?.current ? 'Edit spec' : 'Enter spec by hand'}</button>
    </div>
    {proposal && (proposal.spec_id ? <p className="success">Proposed spec #{proposal.spec_id}. Check it against the rules, then verify it.</p> : <p className="warning">No proposal: {proposal.reason}</p>)}
    {proposal?.warnings.map(w => <p className="warning" key={w}>{w}</p>)}
    {form && <form className="research-form spec-form" onSubmit={save}>
      <label>Observable key<input required value={form.observable_key} placeholder="portwatch:hormuz:transit_calls" onChange={set('observable_key')} /></label>
      <label>Aggregation<select value={form.aggregation} onChange={set('aggregation')}>{AGGREGATIONS.map(a => <option key={a}>{a}</option>)}</select></label>
      <label>Window start · blank if unknown<input type="date" value={form.window_start} onChange={set('window_start')} /></label>
      <label>Window end<input type="date" required value={form.window_end} onChange={set('window_end')} /></label>
      <label>Rolling days · moving averages only<input type="number" min="1" value={form.rolling_days} onChange={set('rolling_days')} /></label>
      <label>Operator<select value={form.operator} onChange={set('operator')}>{SPEC_OPERATORS.map(o => <option key={o}>{o}</option>)}</select></label>
      {form.operator === 'between' ? <>
        <label>Band low<input type="number" step="any" value={form.band_low} onChange={set('band_low')} /></label>
        <label>Band high<input type="number" step="any" value={form.band_high} onChange={set('band_high')} /></label>
      </> : <label>Threshold<input type="number" step="any" value={form.threshold} onChange={set('threshold')} /></label>}
      <label>Rounding · blank if the rules do not say<input value={form.rounding} onChange={set('rounding')} /></label>
      <label>Revision policy<select value={form.revision_policy} onChange={set('revision_policy')}>{REVISION_POLICIES.map(r => <option key={r}>{r}</option>)}</select></label>
      <label>Vessel scope<input required value={form.vessel_scope} onChange={set('vessel_scope')} /></label>
      <label>Rule quote · an exact span of the current rules<textarea required value={form.rule_quote} onChange={set('rule_quote')} /></label>
      <label>Note<input value={form.note} onChange={set('note')} /></label>
      {error && <p className="warning">{error}</p>}
      <div className="research-row"><button disabled={loading}>Save as proposed spec</button><button type="button" onClick={() => setForm(null)}>Cancel</button></div>
    </form>}
    {entry && entry.history.length > 1 && <details><summary>Spec history ({entry.history.length})</summary><ul>{entry.history.map(h => <li key={h.spec_id}>#{h.spec_id} · {h.status} · {h.source} · {when(h.created_at)}{h.stale ? ' · stale' : ''}</li>)}</ul></details>}
  </section>
}
