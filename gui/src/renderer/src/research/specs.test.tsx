import React from 'react'
import { renderToString } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { MeasurementSpec, ResearchRelationship, SpecEntry } from '../../../shared/research'
import { RelationshipBadges } from './ResearchScreen'
import { SharedObservables, SpecCard, describeSpec, specFromForm } from './SpecsPanel'

const text = (element: React.ReactElement): string => renderToString(element).replace(/<!-- -->/g, '')
const spec = (overrides: Partial<MeasurementSpec> = {}): MeasurementSpec => ({
  spec_id: 7, market_id: '960011', observable_key: 'portwatch:bab_el_mandeb:transit_calls', aggregation: 'SUM',
  window_start: '2026-11-30', window_end: '2026-12-06', rolling_days: null, operator: '>=', threshold: 22,
  band_low: null, band_high: null, rounding: null, revision_policy: 'final_published',
  vessel_scope: 'container, dry bulk, roll-on/roll-off, general cargo, tanker',
  rule_quote: 'This market will resolve to “Yes” if the total number of transit calls through the Bab el-Mandeb Strait …',
  note: null, rules_version_id: 2, rules_sha256: 'abc', identity_sha256: 'def', status: 'proposed', source: 'parser:portwatch',
  created_at: '2026-12-04T12:00:00+00:00', stale: false, stale_reason: null, identity_stale: false, effective: 'proposed', ...overrides
})
const entry = (current: MeasurementSpec | null, extra: Partial<SpecEntry> = {}): SpecEntry => ({
  market_id: '960011', current, history: current ? [current] : [], siblings: [], derivations: [], ...extra
})

describe('measurement spec card', () => {
  it('renders a proposed spec with its quote and a verify action', () => {
    const html = text(React.createElement(SpecCard, {entry: entry(spec()), onReview: () => undefined}))
    expect(html).toContain('Measurement spec #7')
    expect(html).toContain('Proposed: not used until you verify it')
    expect(html).toContain('SUM of portwatch:bab_el_mandeb:transit_calls 2026-11-30 → 2026-12-06 &gt;= 22')
    expect(html).toContain('the Bab el-Mandeb Strait')
    expect(html).toContain('Verify spec')
    expect(html).toContain('Reject spec')
    expect(html).toContain('None stated')
    expect(html).not.toContain('mean derivations refuse')
  })
  it('flags a stale spec and offers re-verification against the current rules', () => {
    const html = text(React.createElement(SpecCard, {entry: entry(spec({status: 'verified', stale: true, stale_reason: 'the rules text changed', effective: 'stale'})), onReview: () => undefined}))
    expect(html).toContain('spec-stale')
    expect(html).toContain('Stale because the rules text changed.')
    expect(html).toContain('Re-verify against current rules')
    const moved = text(React.createElement(SpecCard, {entry: entry(spec({status: 'verified', stale: true, identity_stale: true, stale_reason: "the market's title changed", effective: 'stale'})), onReview: () => undefined}))
    expect(moved).not.toContain('Re-verify against current rules')
    expect(moved).toContain('Propose the spec again or edit it')
    expect(html).toContain('does not count as verified')
    expect(html).toContain('Re-verify against current rules')
  })
  it('shows verified derivations and the reason nothing was derived', () => {
    const html = text(React.createElement(SpecCard, {entry: entry(spec({status: 'verified', effective: 'verified'}), {derivations: [
      {from_market: '960011', to_market: '960012', from_spec: 7, to_spec: 8, observable_key: 'k', rule: 'sum_to_max', reason: 'a day of at least 4'},
      {from_market: '960011', to_market: '960013', from_spec: 7, to_spec: 9, observable_key: 'k', rule: null, reason: 'different vessel scopes'}
    ]}), onReview: () => undefined}))
    expect(html).toContain('960011 ⇒ 960012')
    expect(html).toContain('sum_to_max (specs 7, 8)')
    expect(html).toContain('nothing derived (different vessel scopes)')
    expect(html).not.toContain('Verify spec')
  })
  it('says when there is no spec, and shows unknown rounding plainly', () => {
    expect(text(React.createElement(SpecCard, {entry: entry(null)}))).toContain('No measurement spec')
    const rolling = spec({aggregation: 'ROLLING_MEAN_ON', rolling_days: 7, window_start: '2026-12-31', window_end: '2026-12-31'})
    expect(describeSpec(rolling)).toBe('7-day ROLLING_MEAN_ON of portwatch:bab_el_mandeb:transit_calls on 2026-12-31 >= 22')
    expect(text(React.createElement(SpecCard, {entry: entry(rolling)}))).toContain('Unknown (mean derivations refuse)')
  })
  it('lists sibling markets on the same observable', () => {
    const html = text(React.createElement(SharedObservables, {entry: entry(spec(), {siblings: [{market_id: '960012', question: 'Peak?', spec_id: 8, effective: 'verified'}]})}))
    expect(html).toContain('Shared observable · portwatch:bab_el_mandeb:transit_calls')
    expect(html).toContain('960012 · Peak?')
  })
  it('labels derived implications with their rule and spec IDs', () => {
    const relationship: ResearchRelationship = {relationship_id: 4, from_market: '960011', to_market: '960012', kind: 'implication',
      explanation: 'derived:sum_to_max:7,8', source_url: null, created_at: '2026-12-04T12:00:00+00:00', verified_at: '2026-12-04T12:00:00+00:00',
      relationship_class: 'deterministic', role: 'constraint', derived_rule: 'sum_to_max', derived_specs: [7, 8]}
    expect(text(React.createElement(RelationshipBadges, {relationship}))).toContain('derived · sum_to_max · specs 7, 8')
  })
})

describe('manual spec form', () => {
  const form = {observable_key: 'portwatch:hormuz:transit_calls', aggregation: 'SUM', window_start: '2026-05-11', window_end: '2026-05-17',
    rolling_days: '', operator: '>=', threshold: '20', band_low: '', band_high: '', rounding: '', revision_policy: 'final_published',
    vessel_scope: 'tanker', rule_quote: 'quote', note: ''}
  it('turns form strings into a spec, leaving blanks out', () => {
    expect(specFromForm(form)).toEqual({observable_key: 'portwatch:hormuz:transit_calls', aggregation: 'SUM', window_start: '2026-05-11',
      window_end: '2026-05-17', operator: '>=', threshold: 20, revision_policy: 'final_published', vessel_scope: 'tanker', rule_quote: 'quote'})
  })
  it('refuses an incomplete band before sending anything', () => {
    expect(() => specFromForm({...form, operator: 'between', threshold: ''})).toThrow('Invalid measurement condition')
  })
})

describe('round 1 review', () => {
  it('saves a band edited from a threshold, dropping the hidden threshold', () => {
    const edited = {observable_key: 'portwatch:hormuz:transit_calls', aggregation: 'SUM', window_start: '2026-05-11', window_end: '2026-05-17',
      rolling_days: '', operator: 'between', threshold: '22', band_low: '20', band_high: '39', rounding: '', revision_policy: 'final_published',
      vessel_scope: 'tanker', rule_quote: 'quote', note: ''}
    const spec = specFromForm(edited)
    expect(spec.operator).toBe('between')
    expect(spec).not.toHaveProperty('threshold')
    expect([spec.band_low, spec.band_high]).toEqual([20, 39])
    expect(specFromForm({...edited, operator: '>=', band_low: '20'})).not.toHaveProperty('band_low')
  })
})
