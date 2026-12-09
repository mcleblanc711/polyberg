import { useEffect, useState } from 'react'
import { MAX_AFFECTED_DEPTH, type AffectedResult, type AffectedStep } from '../../../shared/research'
import { useResearch } from './ResearchProvider'

// Which stored markets this one reaches through relationships of every class and shared
// observables. A path is how it was reached, not a claim that the markets move together.
const arrow = (step: AffectedStep): string =>
  step.direction === 'shared' ? `≈ shared ${step.observable_key} ≈` : step.direction === 'forward' ? `—${step.kind}→` : `←${step.kind}—`

export function AffectedList({result}: {result: AffectedResult}): JSX.Element {
  if (!result.affected.length) return <p className="muted">No stored market is reached within {result.depth} {result.depth === 1 ? 'hop' : 'hops'}.</p>
  return <ol className="affected-list">{result.affected.map(a => <li key={a.market_id} className="research-card">
    <strong>{a.question || a.market_id}</strong>{a.ended && <> <span className="badge ended">{a.lifecycle === 'active' ? 'ended' : a.lifecycle || 'ended'}</span></>} <small className="muted">{a.market_id} · {a.distance} {a.distance === 1 ? 'hop' : 'hops'}</small>
    <p className="affected-path">{result.market_id} {a.path.map((s, i) => <span key={i}><span className={`badge ${s.relationship_class}`}>{arrow(s)}</span>{s.verified && <small className="success"> verified</small>} {s.to} </span>)}</p>
  </li>)}</ol>
}

export function AffectedPanel({marketId}: {marketId: string}): JSX.Element {
  // The provider reloads after every edit and on database changes; any of them may change the
  // graph (a relationship, a verification, a spec), so the list is asked for again each time.
  const {data} = useResearch()
  const [depth, setDepth] = useState(2)
  const [result, setResult] = useState<AffectedResult | null>(null)
  const [failed, setFailed] = useState<string | null>(null)
  useEffect(() => {
    let alive = true
    setFailed(null)
    void window.research.request<AffectedResult>({operation: 'affected', market: marketId, depth})
      .then(r => { if (alive) setResult(r) }).catch((e: Error) => { if (alive) setFailed(e.message) })
    return () => { alive = false }
  }, [marketId, depth, data])
  return <section className="research-card" aria-label="Affected contracts"><div className="research-row"><h3>Affected</h3>
    <label>Depth<select aria-label="Affected depth" value={depth} onChange={e => setDepth(Number(e.target.value))}>
      {Array.from({length: MAX_AFFECTED_DEPTH}, (_, i) => i + 1).map(d => <option key={d} value={d}>{d}</option>)}</select></label></div>
    <small className="muted">Every relationship class and shared observable, in both directions. Context links are not constraints.</small>
    {failed ? <p className="warning">{failed}</p> : result ? <AffectedList result={result} /> : <p className="muted">Loading…</p>}
  </section>
}
