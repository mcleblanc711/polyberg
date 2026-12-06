import { useEffect, useState } from 'react'
import type { ObservationFileResult, ObservationImport, ObservationImportResult, ObservedCardData, ObservedReadout } from '../../../shared/research'
import { when } from './common'
import { linePath, plotArea, scale, ticks } from './chart'
import { countDomain, dayNumber, points } from './observed'
import { useResearch } from './ResearchProvider'

const STATUS: Record<ObservedReadout['status'], string> = {met: 'Met', not_met: 'Not met', open: 'Open: the stored data does not settle it yet'}
const W = 960, H = 260

const condition = (r: ObservedReadout): string =>
  r.operator === 'between' ? `between ${r.band_low} and ${r.band_high}` : `${r.operator} ${r.threshold}`
const number = (x: number | null): string => x === null ? 'unavailable' : Number.isInteger(x) ? String(x) : x.toFixed(2)

// The compared series (a running total, a rolling mean or daily values) against the threshold,
// with the spec window shaded. Hand-written SVG; no projection is drawn.
export function ObservedChart({card}: {card: ObservedCardData}): JSX.Element | null {
  const r = card.readout
  if (!r) return null
  const compared = points(card.compared)
  const daily = r.aggregation === 'SUM' ? [] : points(card.series)
  const start = Math.min(dayNumber(r.window_start), ...daily.map(p => p.t))
  const levels = [r.threshold, r.band_low, r.band_high].filter((x): x is number => x !== null)
  // Each date owns a whole day, so the window is shaded from half a day before its first date
  // to half a day after its last: a one-day window (ROLLING_MEAN_ON) still has a visible band.
  const d = countDomain([compared, daily], levels, start - 0.5, dayNumber(r.window_end) + 0.5)
  if (!d) return null
  const area = plotArea(W, H), s = scale(d, area)
  const x0 = s.x(dayNumber(r.window_start) - 0.5), x1 = s.x(dayNumber(r.window_end) + 0.5)
  return <svg className="observed-chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${r.observable_key} against the spec threshold`}>
    <rect className="observed-window" x={x0} y={area.y} width={Math.max(0, x1 - x0)} height={area.height} />
    {ticks(d.p0, d.p1, 4).map(v => <g key={v}><line className="grid" x1={area.x} x2={area.x + area.width} y1={s.y(v)} y2={s.y(v)} /><text x={area.x - 6} y={s.y(v) + 4} textAnchor="end">{Math.round(v)}</text></g>)}
    {levels.map(v => <line key={v} className="observed-threshold" x1={area.x} x2={area.x + area.width} y1={s.y(v)} y2={s.y(v)} />)}
    {daily.length > 1 && <path className="observed-daily" d={linePath(daily, s)} />}
    {compared.length > 1 ? <path className="observed-line" d={linePath(compared, s)} /> : compared.map(p => <circle key={p.t} className="observed-dot" cx={s.x(p.t)} cy={s.y(p.p)} r={3} />)}
    <text x={x0 + 4} y={area.y + 12}>{r.window_start}</text><text x={x1 - 4} y={area.y + 12} textAnchor="end">{r.window_end}</text>
  </svg>
}

export function ObservedCard({card, busy, onImport, imported = [], failed = []}: {card: ObservedCardData; busy?: boolean; onImport?: () => void; imported?: string[]; failed?: string[]}): JSX.Element | null {
  if (!card.spec) return null
  const r = card.readout
  const last = card.imports[0]
  return <section className="research-card observed-card" aria-label="Observed data">
    <div className="research-row"><h3>Observed data</h3>
      {r && r.revised_dates.length > 0 && <span className="badge observed-revised" title={r.revised_dates.join(', ')}>{r.revised_dates.length} revised {r.revised_dates.length === 1 ? 'date' : 'dates'}</span>}
      {onImport && <button disabled={busy} onClick={onImport}>Import PortWatch files…</button>}</div>
    <small className="muted">IMF PortWatch daily transit calls from a CSV you downloaded at portwatch.imf.org. Polyberg does not fetch PortWatch.</small>
    <small className="muted observed-download-hint">{DOWNLOAD_HINT}</small>
    {imported.map((line, i) => <p key={`ok-${i}`} className="success">{line}</p>)}
    {failed.map((line, i) => <p key={`no-${i}`} className="warning">{line}</p>)}
    {!r ? <p className="muted">No read-out: {card.reason}.</p> : <>
      <p><strong>{r.aggregation}{r.rolling_days ? ` (${r.rolling_days}-day mean)` : ''} of {r.observable_key} [{r.categories.join(', ')}] {condition(r)}</strong></p>
      <ObservedChart card={card} />
      <dl>
        <dt>Observed so far</dt><dd>{number(r.value)}{r.compared_value !== r.value && ` (compared as ${number(r.compared_value)})`}</dd>
        <dt>Status</dt><dd className={`observed-${r.status}`}>{STATUS[r.status]}{r.met_in_any_vintage !== null && (r.met_in_any_vintage ? ` · an earlier vintage met it (first seen ${when(r.first_met_at)}); latest values: ${STATUS[r.latest_status]}` : ' · no vintage has met it')}</dd>
        <dt>Window</dt><dd>{r.window_start} → {r.window_end} · {r.days_elapsed} of {r.days_total} days elapsed, {r.days_remaining} remaining</dd>
        <dt>Data through</dt><dd>{r.data_through || 'none'}</dd>
        <dt>Missing dates</dt><dd>{r.missing_dates.join(', ') || 'none'}</dd>
        <dt>Revision policy</dt><dd>{r.revision_policy}{r.revised_dates.length > 0 && ` · revised: ${r.revised_dates.join(', ')}`}</dd>
      </dl>
      <small className="muted">{r.note}</small>
    </>}
    {last && <small className="muted">Last import: {last.file_name} · {when(last.imported_at)} · {last.values_new} new, {last.values_unchanged} unchanged values</small>}
  </section>
}

// Electron prefixes errors thrown in the main process; show only Polyberg's fixed message.
export const importError = (e: unknown): string =>
  String(e instanceof Error ? e.message : e).replace(/^Error invoking remote method '[^']+': (Error: )?/, '')

// A chart download from a chokepoint page names no chokepoint inside it: the file name does (M08).
export const TRACKED_CHOKEPOINTS = ['Strait of Hormuz', 'Bab el-Mandeb Strait', 'Suez Canal', 'Panama Canal', 'Malacca Strait']
export const CHART_FILE_NAMES = ['hormuz', 'bab_el_mandeb', 'suez', 'panama', 'malacca']
export const DOWNLOAD_HINT = `Import the chart CSV from a chokepoint's page, named after its chokepoint (${CHART_FILE_NAMES.map(n => `${n}.csv`).join(', ')}), or the "Daily Chokepoints Data" CSV, which labels every row in a portname column. Several files can be picked at once. Rows are read for ${TRACKED_CHOKEPOINTS.join(', ')}; other chokepoints are skipped.`

export const importSummary = (i: ObservationImport, chokepoint: string | null = null): string => {
  const values = `${i.values_new} new and ${i.values_unchanged} unchanged values (${i.window_start} → ${i.window_end}).`
  if (chokepoint) return `Imported ${i.file_name} as ${chokepoint} (chart file; cargo and total summed from the vessel types): ${values}`
  const skipped = `${i.rows_untracked} ${i.rows_untracked === 1 ? 'row' : 'rows'} for untracked chokepoints skipped.`
  return `Imported ${i.file_name}: ${values} ${skipped}`
}

// One line per picked file: its summary, or its refusal prefixed with the file name.
export const importLines = (result: ObservationImportResult): {imported: string[]; failed: string[]} => {
  if (result.canceled) return {imported: [], failed: []}
  const ok = result.files.filter((f): f is Extract<ObservationFileResult, {import: ObservationImport}> => 'import' in f)
  const no = result.files.filter((f): f is Extract<ObservationFileResult, {error: string}> => 'error' in f)
  return {imported: ok.map(f => importSummary(f.import, f.chokepoint)), failed: no.map(f => `${f.file_name}: ${importError(f.error)}`)}
}

export function ObservedPanel({marketId}: {marketId: string}): JSX.Element | null {
  // Refetch whenever the provider reloads (an import, a spec change), as the Affected list does.
  const {data} = useResearch()
  const [card, setCard] = useState<ObservedCardData | null>(null)
  const [busy, setBusy] = useState(false)
  const [imported, setImported] = useState<string[]>([])
  const [failed, setFailed] = useState<string[]>([])
  useEffect(() => {
    let alive = true
    void window.research.request<ObservedCardData>({operation: 'observations', market: marketId})
      .then(c => { if (alive) setCard(c) }).catch(() => { if (alive) setCard(null) })
    return () => { alive = false }
  }, [marketId, data])
  if (!card) return null
  const onImport = async (): Promise<void> => {
    setBusy(true); setFailed([]); setImported([])
    try { const lines = importLines(await window.research.importObservations()); setImported(lines.imported); setFailed(lines.failed) }
    catch (e) { setFailed([importError(e)]) }
    finally { setBusy(false) }
  }
  return <ObservedCard card={card} busy={busy} onImport={() => void onImport()} imported={imported} failed={failed} />
}
