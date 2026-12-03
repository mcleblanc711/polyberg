import { useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { ORIENTATIONS, VENUE_RELATIONS, VENUES, type ResearchMarket, type VenueCandidate, type VenueCompareResult, type VenueComparison, type VenueMoneyKind, type VenueName, type VenueObservation, type VenueOrientation, type VenuePriceKind, type VenueRelation, type VenueRules, type VenueSearchResult, type VenueSummary } from '../../../shared/research'
import { SourceLink, attempt, pct, pp, when } from './common'
import { useResearch } from './ResearchProvider'

// Other venues are information only: context beside Polymarket, never resolution evidence.
const VENUE_LABEL: Record<VenueName, string> = {kalshi: 'Kalshi', manifold: 'Manifold'}
const MONEY_LABEL: Record<VenueMoneyKind, string> = {real: 'Real money', play: 'Play money', forecast: 'Forecast'}
const PRICE_LABEL: Record<VenuePriceKind, string> = {last_trade: 'last trade', midpoint: 'midpoint', play_money_probability: 'market probability', community_forecast: 'community forecast'}
const PM_PRICE_LABEL = {midpoint: 'midpoint', displayed_price: 'displayed', last_trade: 'last trade'} as const
export const RELATION_HELP: Record<VenueRelation, string> = {
  same: 'Same proposition with compatible rules — the difference is shown.',
  near: 'Same subject but a different date, threshold, window or source — no difference shown.',
  related: 'Correlated context only — no difference shown.',
  mirror: 'Copies or tracks this Polymarket market — not independent information.'
}
const venueLabel = (venue: string): string => VENUE_LABEL[venue as VenueName] || venue

function KindBadge({money, price}: {money: VenueMoneyKind | null | undefined; price?: VenuePriceKind | null}): JSX.Element | null {
  if (!money) return null
  return <span className={`venue-badge kind-${money}`}>{MONEY_LABEL[money]}{price ? ` · ${PRICE_LABEL[price]}` : ''}</span>
}
function RelationBadge({relation}: {relation: VenueRelation}): JSX.Element {
  return <span className={`venue-badge relation-${relation}`} title={RELATION_HELP[relation]}>{relation}</span>
}
const whole = (value: number): string => Math.round(value).toLocaleString('en-US')
function depth(c: VenueComparison): string {
  const q = c.quote
  if (!q) return '—'
  const parts = [
    q.open_interest != null && `OI ${whole(q.open_interest)}${q.open_interest_unit ? ` ${q.open_interest_unit}` : ''}`,
    q.traders != null && `${q.traders} traders`,
    q.forecasters != null && `${q.forecasters} forecasters`,
    q.volume_24h != null && `24h ${whole(q.volume_24h)}${q.volume_unit ? ` ${q.volume_unit}` : ''}`
  ].filter(Boolean)
  return parts.join(' · ') || '—'
}

function RulesSideBySide({market, rules, venue}: {market: ResearchMarket; rules: VenueRules | null; venue: VenueName}): JSX.Element {
  return <div className="research-comparison venue-rules">
    <div><h3>Polymarket rules</h3>{market.rules ? <pre className="verbatim">{market.rules.text}</pre> : <p className="warning">Polymarket rules unavailable. Refresh public data.</p>}</div>
    <div><h3>{VENUE_LABEL[venue]} rules</h3>{rules ? <>
      <pre className="verbatim">{rules.primary}{rules.secondary ? `\n\n${rules.secondary}` : ''}</pre>
      {rules.sources.map(s => <SourceLink key={s.url} url={s.url}>Resolution source: {s.name} ↗</SourceLink>)}
      {rules.terms_url && <SourceLink url={rules.terms_url}>Contract terms ↗</SourceLink>}
    </> : <p className="warning">Venue rules unavailable.</p>}</div>
  </div>
}

function ComparisonRow({market, c, busy, onUnlink}: {market: ResearchMarket; c: VenueComparison; busy: boolean; onUnlink: () => void}): JSX.Element {
  const [open, setOpen] = useState(false)
  const outcome = market.identification.outcomes.find(o => o.outcome_id === c.link.outcome_id)
  const venueOutcome = c.market && c.market.outcomes.length > 1 ? c.market.outcomes.find(o => o.key === c.link.external_outcome) : undefined
  const same = c.link.relation === 'same'
  return <article className="research-card venue-row">
    <div className="research-row"><strong>{VENUE_LABEL[c.link.venue]}</strong><RelationBadge relation={c.link.relation} /><KindBadge money={c.market?.money_kind} price={c.quote?.price_kind} />
      {c.market?.mirror_hint && c.link.relation !== 'mirror' && <span className="venue-badge relation-mirror">Title names Polymarket</span>}
      {c.rules_changed_since_link && <span className="warning">Venue rules changed since linking — review</span>}</div>
    {c.market?.url ? <SourceLink url={c.market.url}>{c.market.title} ↗</SourceLink> : <p>{c.market?.title || c.link.external_id}</p>}
    <div className="research-stats">
      <div><span>{VENUE_LABEL[c.link.venue]}{venueOutcome ? ` · ${venueOutcome.label}` : ''}{c.derivation === 'inverted' ? ' · inverted (1 − p)' : ''}</span><strong>{pct(c.effective_probability)}</strong></div>
      <div><span>Polymarket · {outcome?.label || c.link.outcome_id}{c.polymarket_price_kind ? ` · ${PM_PRICE_LABEL[c.polymarket_price_kind]}` : ''}</span><strong>{pct(c.polymarket_probability)}</strong></div>
      <div><span>Difference (venue − Polymarket)</span><strong title={same ? '' : 'Shown only when the relation is "same"'}>{same ? pp(c.gap_pp) : 'n/a'}</strong></div>
      <div><span>Depth</span><strong className="venue-depth">{depth(c)}</strong></div>
    </div>
    <small>Venue data retrieved {when(c.retrieved_at)}{c.quote?.upstream_as_of ? ` · last venue trade ${when(c.quote.upstream_as_of)}` : ''}{c.market?.delay_note ? ` · ${c.market.delay_note}` : ''} · Polymarket as of {when(c.polymarket_as_of)}{c.market?.close_time ? ` · venue trading closes ${when(c.market.close_time)}` : ''}</small>
    {c.link.note && <p className="preserve">{c.link.note}</p>}
    {[...c.warnings, ...(c.market?.warnings || []), ...(c.quote?.warnings || [])].map((w, i) => <p className="warning" key={`${i}:${w}`}>{w}</p>)}
    <div className="research-row"><button aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Hide rules' : 'Compare rules'}</button><button disabled={busy} onClick={onUnlink}>Unlink</button></div>
    {open && <RulesSideBySide market={market} rules={c.rules} venue={c.link.venue} />}
  </article>
}

function LinkForm({market, candidate, onDone, onCancel}: {market: ResearchMarket; candidate: VenueCandidate; onDone: () => void; onCancel: () => void}): JSX.Element {
  const {request, loading} = useResearch()
  const outcomes = market.identification.outcomes
  const [preview, setPreview] = useState<VenueObservation | null>(null)
  const [error, setError] = useState('')
  const [outcome, setOutcome] = useState(outcomes[0]?.outcome_id || '')
  const [externalOutcome, setExternalOutcome] = useState('')
  const [relation, setRelation] = useState<VenueRelation | ''>(candidate.mirror_hint ? 'mirror' : '')
  const [orientation, setOrientation] = useState<VenueOrientation>('same')
  const [note, setNote] = useState('')
  useEffect(() => {
    let alive = true
    setPreview(null); setError('')
    window.research.request<VenueObservation>({operation: 'venue_preview', venue: candidate.venue, external_id: candidate.external_id})
      .then(result => { if (alive) { setPreview(result); setExternalOutcome(result.market.outcomes.length === 1 ? result.market.outcomes[0].key : '') } })
      .catch(e => { if (alive) setError(String(e)) })
    return () => { alive = false }
  }, [candidate.venue, candidate.external_id])
  const quotes = new Map(preview?.quotes.map(q => [q.outcome_key, q]))
  const submit = (e: FormEvent): void => {
    e.preventDefault()
    if (!relation) return
    attempt(async () => {
      await request({operation: 'venue_link', market: market.identification.market_id, venue: candidate.venue, external_id: candidate.external_id,
        outcome_id: outcome, relation, orientation, ...(externalOutcome ? {external_outcome: externalOutcome} : {}), ...(note.trim() ? {text: note.trim()} : {})})
      onDone()
    })
  }
  return <form className="research-form venue-link-form" onSubmit={submit}>
    {error && <p className="warning">{error}</p>}
    {!preview && !error && <small role="status">Reading the venue's rules…</small>}
    {preview && <><RulesSideBySide market={market} rules={preview.rules} venue={candidate.venue} />
      {[...(preview.market.delay_note ? [preview.market.delay_note] : []), ...preview.market.warnings].map(w => <small key={w}>{w}</small>)}</>}
    <div className="research-row">
      <label>Polymarket outcome<select value={outcome} onChange={e => setOutcome(e.target.value)}>{outcomes.map(o => <option key={o.outcome_id} value={o.outcome_id}>{o.label}</option>)}</select></label>
      <label>Venue outcome<select required disabled={!preview} value={externalOutcome} onChange={e => setExternalOutcome(e.target.value)}><option value="" disabled>Choose…</option>
        {preview?.market.outcomes.map(o => { const p = quotes.get(o.key)?.probability; return <option key={o.key} value={o.key}>{o.label}{p != null ? ` · ${pct(p)}` : ''}</option> })}</select></label>
      <label>Relation<select required value={relation} onChange={e => setRelation(e.target.value as VenueRelation)}><option value="" disabled>Choose…</option>{VENUE_RELATIONS.map(r => <option key={r} value={r}>{r}</option>)}</select></label>
      <label>Orientation<select value={orientation} onChange={e => setOrientation(e.target.value as VenueOrientation)}>{ORIENTATIONS.map(o => <option key={o} value={o}>{o === 'same' ? 'same wording' : 'inverted (1 − p)'}</option>)}</select></label>
    </div>
    {relation && <small>{RELATION_HELP[relation]}</small>}
    <small>Use inverted when the venue's Yes is this outcome's No; its probability is then shown as 1 − p.</small>
    <label>Note · why these match or differ<textarea value={note} onChange={e => setNote(e.target.value)} placeholder="e.g. Polymarket counts 40 or more; Kalshi counts more than 40. Both use IMF PortWatch." /></label>
    <div className="research-row"><button className="primary" disabled={loading || !preview || !relation || !externalOutcome}>Confirm link</button><button type="button" onClick={onCancel}>Cancel</button></div>
  </form>
}

function CandidateRow({c, linked, selected, onReview, children}: {c: VenueCandidate; linked: boolean; selected: boolean; onReview: () => void; children?: ReactNode}): JSX.Element {
  return <div className={`venue-candidate ${selected ? 'selected' : ''}`}>
    <div className="research-row"><strong>{c.title}</strong>{linked && <span className="venue-badge relation-same">Already linked</span>}{c.mirror_hint && <span className="venue-badge relation-mirror">Possible Polymarket mirror</span>}<KindBadge money={c.money_kind} price={c.price_kind} /></div>
    <small>{c.external_id} · {c.status} · trading closes {c.close_time ? when(c.close_time) : 'unknown'} · {c.probability != null ? pct(c.probability) : 'no single price'}{c.traders != null ? ` · ${c.traders} traders` : ''}{c.open_interest != null ? ` · OI ${whole(c.open_interest)}` : ''} · overlap {Math.round(c.score * 100)}%</small>
    <div className="research-row">{c.url && <SourceLink url={c.url}>Open on venue ↗</SourceLink>}{!selected && <button onClick={onReview}>Review & link</button>}</div>
    {selected && children}
  </div>
}

function VenueFinder({market, linked, onLinked}: {market: ResearchMarket; linked: Set<string>; onLinked: () => void}): JSX.Element {
  const id = market.identification.market_id
  const [venue, setVenue] = useState<VenueName>('kalshi')
  const [query, setQuery] = useState('')
  const [closed, setClosed] = useState(false)
  const [result, setResult] = useState<VenueSearchResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [chosen, setChosen] = useState<string | null>(null)
  const search = (e: FormEvent): void => {
    e.preventDefault()
    setBusy(true); setError(''); setChosen(null)
    window.research.request<VenueSearchResult>({operation: 'venue_search', market: id, venue, ...(query.trim() ? {reference: query.trim()} : {}), ...(closed ? {include_closed: true} : {})})
      .then(setResult).catch(err => setError(String(err))).finally(() => setBusy(false))
  }
  // Group by venue event (Kalshi ladders share a parent) while keeping rank order.
  const groups = useMemo(() => {
    const map = new Map<string, VenueCandidate[]>()
    for (const c of result?.candidates || []) {
      const key = c.parent_id || c.url || c.external_id
      map.set(key, [...(map.get(key) || []), c])
    }
    return [...map.entries()]
  }, [result])
  return <section className="research-card"><h3>Find on other venues</h3>
    <form className="research-row" onSubmit={search}>
      <select aria-label="Venue" value={venue} onChange={e => { setVenue(e.target.value as VenueName); setResult(null); setChosen(null) }}>{VENUES.map(v => <option key={v} value={v}>{VENUE_LABEL[v]}</option>)}</select>
      <input aria-label="Venue search terms" className="venue-query" value={query} onChange={e => setQuery(e.target.value)} placeholder="Leave empty to search with terms from the question" />
      <label className="research-toggle"><input type="checkbox" checked={closed} onChange={e => setClosed(e.target.checked)} />Include closed</label>
      <button disabled={busy}>{busy ? 'Searching…' : 'Search'}</button>
    </form>
    {error && <p className="warning">{error}</p>}
    {result?.venue === venue && <>
      <small>Searched {VENUE_LABEL[result.venue]} for “{result.query}” · {result.candidates.length} candidates ranked by overlapping words and numbers. Nothing is linked until you confirm.</small>
      {!result.configured && <p className="warning">{VENUE_LABEL[result.venue]} is not configured.</p>}
      {result.configured && result.candidates.length === 0 && <p className="muted">No candidates. Try different search terms or include closed markets.</p>}
      {groups.map(([key, candidates]) => <div className="venue-group" key={key}>{candidates.map(c => <CandidateRow key={c.external_id} c={c} linked={linked.has(`${c.venue}:${c.external_id}`)} selected={chosen === c.external_id} onReview={() => setChosen(c.external_id)}>
        <LinkForm market={market} candidate={c} onCancel={() => setChosen(null)} onDone={() => { setChosen(null); onLinked() }} />
      </CandidateRow>)}</div>)}
    </>}
  </section>
}

export function VenuesPanel({market}: {market: ResearchMarket}): JSX.Element {
  const {request, loading} = useResearch()
  const id = market.identification.market_id
  const [result, setResult] = useState<VenueCompareResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [nonce, setNonce] = useState(0)
  const force = useRef(false)  // One-shot: only the Refresh click bypasses each venue's cache TTL.
  useEffect(() => {
    let alive = true
    const refetch = force.current
    force.current = false
    setBusy(true); setError('')
    window.research.request<VenueCompareResult>({operation: 'venues', market: id, ...(refetch ? {refetch: true} : {})})
      .then(r => { if (alive) setResult(r) })
      .catch(e => { if (alive) setError(String(e)) })
      .finally(() => { if (alive) setBusy(false) })
    return () => { alive = false }
  }, [id, nonce])
  const unlink = (linkId: number): void => attempt(async () => { await request({operation: 'venue_unlink', market: id, link_id: linkId}); setNonce(n => n + 1) })
  const comparisons = result?.market_id === id ? result.comparisons : []
  return <section className="research-stack">
    <div className="research-row"><h2>Other venues</h2><button disabled={busy} onClick={() => { force.current = true; setNonce(n => n + 1) }}>{busy ? 'Loading…' : 'Refresh venue data'}</button></div>
    <p className="venue-banner">Information only. Other venues are context, not resolution evidence: their rules, dates and money can differ. Polymarket remains the only trading venue, and orders are placed manually.</p>
    {result && <small>{Object.entries(result.configured).map(([v, ok]) => `${venueLabel(v)}: ${ok ? 'available' : 'not configured'}`).join(' · ')}</small>}
    {error && <p className="warning">{error}</p>}
    {!busy && !error && comparisons.length === 0 && <p className="muted">No venue markets linked yet. Search below, read the venue's rules, then confirm a link.</p>}
    {comparisons.map(c => <ComparisonRow key={c.link.link_id} market={market} c={c} busy={loading} onUnlink={() => unlink(c.link.link_id)} />)}
    <VenueFinder market={market} linked={new Set(comparisons.map(c => `${c.link.venue}:${c.link.external_id}`))} onLinked={() => setNonce(n => n + 1)} />
  </section>
}

export function VenueSummaryCard({summaries, onOpen}: {summaries: VenueSummary[] | undefined; onOpen: () => void}): JSX.Element {
  return <div className="research-card"><h3>Other venues</h3>
    {summaries?.length ? <table className="venue-summary"><tbody>{summaries.map(s => <tr key={s.link_id}>
      <th>{venueLabel(s.venue)}</th><td><RelationBadge relation={s.relation} /></td><td>{pct(s.effective_probability)}</td>
      <td><KindBadge money={s.money_kind} /></td><td>{s.relation === 'same' ? pp(s.gap_pp) : ''}</td></tr>)}</tbody></table>
      : <p className="muted">No other venues linked.</p>}
    <small>Information only · cached venue data{summaries?.length ? `, latest ${when(summaries.map(s => s.retrieved_at || '').sort().slice(-1)[0] || null)}` : ''}. Differences appear only for links marked “same”.</small>
    <button onClick={onOpen}>{summaries?.length ? 'Open Venues tab' : 'Find on Kalshi or Manifold'}</button>
  </div>
}
