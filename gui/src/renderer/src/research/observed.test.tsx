import React from 'react'
import { renderToString } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { validateResearchRequest, type ObservedCardData, type ObservedReadout } from '../../../shared/research'
import { countDomain, dayNumber, points } from './observed'
import { CHART_FILE_NAMES, DOWNLOAD_HINT, ObservedCard, TRACKED_CHOKEPOINTS, importError, importLines, importSummary } from './ObservedPanel'

const text = (element: React.ReactElement): string => renderToString(element).replace(/<!-- -->/g, '')
const spec = {spec_id: 7, market_id: '960011', observable_key: 'portwatch:bab_el_mandeb:transit_calls', aggregation: 'SUM',
  window_start: '2026-11-30', window_end: '2026-12-06', rolling_days: null, operator: '>=', threshold: 22, band_low: null,
  band_high: null, rounding: null, revision_policy: 'final_published', vessel_scope: 'container, dry bulk, roll-on/roll-off, general cargo, tanker',
  rule_quote: 'Synthetic.', note: null, rules_version_id: 1, rules_sha256: 'x', identity_sha256: 'y', status: 'verified',
  source: 'parser:portwatch', created_at: '2026-12-04T00:00:00Z', stale: false, stale_reason: null, identity_stale: false, effective: 'verified'} as const
const readout: ObservedReadout = {spec_id: 7, market_id: '960011', observable_key: spec.observable_key, aggregation: 'SUM', operator: '>=',
  threshold: 22, band_low: null, band_high: null, rolling_days: null, rounding: null, revision_policy: 'final_published',
  categories: ['total'], window_start: '2026-11-30', window_end: '2026-12-06', data_through: '2026-12-03', days_total: 7,
  days_elapsed: 4, days_remaining: 3, missing_dates: ['2026-12-02'], value: 12, compared_value: 12, latest_status: 'open',
  met_in_any_vintage: null, first_met_at: null, status: 'open', revised_dates: ['2026-12-01'], note: 'Plain arithmetic on stored rows; not a forecast.'}
const card: ObservedCardData = {market_id: '960011', spec: spec as never, readout, reason: null,
  compared: [{date: '2026-11-30', value: 4}, {date: '2026-12-01', value: 7}, {date: '2026-12-02', value: 7}, {date: '2026-12-03', value: 12}],
  series: [{date: '2026-12-01', value: 3, first_seen_at: '2026-12-04T09:00:00Z', vintages: 2}],
  imports: [{import_id: 2, source: 'portwatch_daily_chokepoints', source_url: 'https://portwatch.imf.org', file_name: 'b.csv', file_sha256: 'z',
    window_start: '2025-10-30', window_end: '2026-12-03', imported_at: '2026-12-05T09:00:00Z', rows_read: 19, rows_untracked: 2,
    rows_outside_window: 0, values_new: 9, values_unchanged: 110}]}

describe('observed data card', () => {
  it('renders the read-out, the chart with threshold and window, revisions and the last import', () => {
    const html = text(<ObservedCard card={card} onImport={() => undefined} />)
    expect(html).toContain('Observed data')
    expect(html).toContain('SUM of portwatch:bab_el_mandeb:transit_calls [total] &gt;= 22')
    expect(html).toContain('4 of 7 days elapsed, 3 remaining')
    expect(html).toContain('Missing dates</dt><dd>2026-12-02')
    expect(html).toContain('Open: the stored data does not settle it yet')
    expect(html).toContain('1 revised date')
    expect(html).toContain('class="observed-threshold"')
    expect(html).toContain('class="observed-window"')
    expect(html).toContain('class="observed-line"')
    expect(html).toContain('Import PortWatch files…')
    expect(html).toContain('b.csv')
    expect(html).toContain('not a forecast')
    expect(html).toContain('Polyberg does not fetch PortWatch')
  })
  it('shows the sticky reading when an earlier vintage met the condition', () => {
    const sticky = {...card, readout: {...readout, revision_policy: 'sticky_first_qualifying', status: 'met' as const, latest_status: 'not_met' as const,
      met_in_any_vintage: true, first_met_at: '2026-12-04T09:00:00Z'}}
    const html = text(<ObservedCard card={sticky} />)
    expect(html).toContain('Met · an earlier vintage met it')
    expect(html).toContain('latest values: Not met')
  })
  it('shades a one-day window (ROLLING_MEAN_ON) with a visible band', () => {
    const one = {...card, readout: {...readout, aggregation: 'ROLLING_MEAN_ON', rolling_days: 7, window_start: '2026-12-02', window_end: '2026-12-02'},
      compared: [{date: '2026-12-02', value: 8}]}
    const width = Number(/class="observed-window"[^>]*width="([0-9.]+)"/.exec(text(<ObservedCard card={one} />))?.[1])
    expect(width).toBeGreaterThan(0)
  })
  it('says how to name a chart download and which table to download, with or without a read-out', () => {
    expect(DOWNLOAD_HINT).toContain('"Daily Chokepoints Data" CSV')
    expect(DOWNLOAD_HINT).toContain('hormuz.csv, bab_el_mandeb.csv, suez.csv, panama.csv, malacca.csv')
    expect(CHART_FILE_NAMES).toHaveLength(TRACKED_CHOKEPOINTS.length)
    for (const name of TRACKED_CHOKEPOINTS) expect(DOWNLOAD_HINT).toContain(name)
    for (const c of [card, {...card, readout: null, compared: [], reason: 'no stored data'}]) {
      const html = text(<ObservedCard card={c} onImport={() => undefined} />)
      expect(html).toContain('class="muted observed-download-hint"')
      expect(html).toContain('Daily Chokepoints Data')
    }
  })
  it('shows the unnamed-chart refusal as Polyberg wrote it', () => {
    // The parser's whole message (portwatch.CHART_DOWNLOAD), naming instruction included.
    const message = 'This is a PortWatch chart download, which does not say which strait, region or canal it covers. Name the file after its chokepoint before importing it: hormuz.csv, bab_el_mandeb.csv, suez.csv, panama.csv, malacca.csv. Or download the "Daily Chokepoints Data" CSV, which labels every row with its chokepoint in a portname column.'
    expect(importError(new Error(`Error invoking remote method 'research:observations:import': Error: ${message}`))).toBe(message)
    expect(text(<ObservedCard card={card} failed={[message]} />)).toContain(`<p class="warning">${message.replace(/"/g, '&quot;')}</p>`)
  })
  it('explains a missing read-out and renders nothing without a spec', () => {
    expect(text(<ObservedCard card={{...card, readout: null, compared: [], reason: 'the spec is proposed, not verified'}} />))
      .toContain('No read-out: the spec is proposed, not verified.')
    expect(text(<ObservedCard card={{...card, spec: null}} />)).toBe('')
  })
  it('summarises a table import and strips the Electron error prefix', () => {
    const i = card.imports[0]
    expect(importSummary(i)).toBe('Imported b.csv: 9 new and 110 unchanged values (2025-10-30 → 2026-12-03). 2 rows for untracked chokepoints skipped.')
    expect(importSummary({...i, rows_untracked: 1})).toContain(' 1 row for untracked chokepoints skipped.')
    expect(importSummary({...i, rows_untracked: 0})).toBe('Imported b.csv: 9 new and 110 unchanged values (2025-10-30 → 2026-12-03). 0 rows for untracked chokepoints skipped.')
    expect(importError(new Error("Error invoking remote method 'research:observations:import': Error: Line 3: the date is after today"))).toBe('Line 3: the date is after today')
  })
  it('gives one line per picked file: chart imports, table imports and refusals', () => {
    expect(importLines({canceled: true})).toEqual({imported: [], failed: []})
    const chart = {...card.imports[0], source: 'portwatch_chokepoint_chart', file_name: 'hormuz.csv', rows_untracked: 0}
    const lines = importLines({canceled: false, files: [
      {file_name: 'hormuz.csv', import: chart, observable_keys: ['portwatch:hormuz:transit_calls'], chokepoint: 'hormuz'},
      {file_name: 'arrivals-of-ships.csv', error: 'This is a PortWatch chart download'},
      {file_name: 'b.csv', import: card.imports[0], observable_keys: [], chokepoint: null},
    ]})
    expect(lines.imported).toEqual([
      'Imported hormuz.csv as hormuz (chart file; cargo and total summed from the vessel types): 9 new and 110 unchanged values (2025-10-30 → 2026-12-03).',
      'Imported b.csv: 9 new and 110 unchanged values (2025-10-30 → 2026-12-03). 2 rows for untracked chokepoints skipped.',
    ])
    expect(lines.failed).toEqual(['arrivals-of-ships.csv: This is a PortWatch chart download'])
    const html = text(<ObservedCard card={card} imported={lines.imported} failed={lines.failed} />)
    expect(html.match(/<p class="success">/g)).toHaveLength(2)
    expect(html).toContain('<p class="warning">arrivals-of-ships.csv: This is a PortWatch chart download</p>')
  })
})

describe('observed chart geometry', () => {
  it('maps dates to day numbers and scales counts from zero', () => {
    expect(dayNumber('1970-01-02')).toBe(1)
    const p = points([{date: '2026-12-01', value: 3}, {date: '2026-12-02', value: null}])
    expect(p).toHaveLength(1)
    expect(countDomain([p], [22], 10, 20)).toEqual({t0: 10, t1: 20, p0: 0, p1: 22 * 1.1})
    expect(countDomain([], [], 5, 5)).toBeNull()
  })
})

describe('M06 request contract', () => {
  it('accepts imports with a file and observation reads', () => {
    expect(validateResearchRequest({operation: 'observations_import', content: 'date,portname,n_total\n', file_name: 'a.csv'}).operation).toBe('observations_import')
    expect(validateResearchRequest({operation: 'observations', market: '960011'}).operation).toBe('observations')
    expect(validateResearchRequest({operation: 'observations', observable_key: 'portwatch:hormuz:transit_calls', date_from: '2026-11-01', date_to: '2026-12-01'}).date_to).toBe('2026-12-01')
  })
  it('rejects file content on other operations, malformed keys and dates, and oversize files', () => {
    expect(() => validateResearchRequest({operation: 'note', market: '1', content: 'x'})).toThrow()
    expect(() => validateResearchRequest({operation: 'observations_import', content: 'x'})).toThrow()
    expect(() => validateResearchRequest({operation: 'observations', observable_key: 'Hormuz'})).toThrow()
    expect(() => validateResearchRequest({operation: 'observations', observable_key: 'portwatch:hormuz:transit_calls', date_from: '01/12/2026'})).toThrow()
    expect(() => validateResearchRequest({operation: 'observations_import', content: 'x'.repeat(32000001), file_name: 'a.csv'})).toThrow('larger than 32 MB')
    expect(() => validateResearchRequest({operation: 'observations_import', content: 'x', file_name: 'a.csv', wallet: 'x'})).toThrow()
  })
})
