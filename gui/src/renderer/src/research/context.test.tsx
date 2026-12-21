import React from 'react'
import { renderToString } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { validateResearchRequest, type AffectedResult, type HedgeStudySummary, type ResearchMarket, type ResearchRequest } from '../../../shared/research'
import { AffectedList } from './AffectedPanel'
import { HedgePanel, SavedStudies, studyRequest } from './HedgePanel'
import { ResearchProvider } from './ResearchProvider'
import { Exports, packetLabels } from './ResearchScreen'

const text = (element: React.ReactElement): string => renderToString(element).replace(/<!-- -->/g, '')
const market = {
  identification: {market_id: '970001', event_id: null, slug: null, question: 'Suez Canal transits normal by March?', condition_id: null,
    question_id: null, protocol: 'v1', lifecycle: 'active', trading_start: null, trading_end: null, page_url: null,
    api_url: 'https://example.invalid/markets/970001', outcomes: []},
  status: 'researching', followed: true, tags: [], projects: [], snapshot: null, rules: null, entries: [], relationships: [],
  last_attempt_at: null, last_success_at: null, warnings: []
} as ResearchMarket

describe('M05 request contract', () => {
  it('accepts packet context, affected depth and saved-study operations', () => {
    expect(validateResearchRequest({operation: 'packet', market: '970001', context: true}).context).toBe(true)
    for (const depth of [1, 2, 3]) expect(validateResearchRequest({operation: 'affected', market: '970001', depth}).depth).toBe(depth)
    expect(validateResearchRequest({operation: 'hedge_studies', market: '910003'}).operation).toBe('hedge_studies')
    const save = validateResearchRequest({operation: 'hedge_save', primary: {market: '910003', side: 'YES', shares: 100, entry_price: 0.6},
      sizing: {mode: 'shares', value: 100}, candidates: ['910002'], text: 'baseline'})
    expect(save.operation).toBe('hedge_save')
  })
  it('rejects depths outside 1–3, a non-boolean context and account-shaped study fields', () => {
    for (const depth of [0, 4, 1.5, '2']) expect(() => validateResearchRequest({operation: 'affected', market: '970001', depth})).toThrow()
    expect(() => validateResearchRequest({operation: 'packet', context: 'yes'})).toThrow()
    expect(() => validateResearchRequest({operation: 'hedge_save', positions: []})).toThrow()
    expect(() => validateResearchRequest({operation: 'hedge_save', primary: {market: '910003', side: 'YES', shares: 1, entry_price: 0.5, balance: 1}})).toThrow()
  })
})

describe('affected contracts', () => {
  const result: AffectedResult = {market_id: '990004', depth: 2, affected: [
    {market_id: '990003', question: 'Chain market 990003?', distance: 1, path: [
      {from: '990004', to: '990003', direction: 'reverse', kind: 'same_topic', relationship_class: 'context', relationship_id: 3, verified: false, observable_key: null}]},
    {market_id: '990002', question: 'Chain market 990002?', distance: 2, path: [
      {from: '990004', to: '990003', direction: 'reverse', kind: 'same_topic', relationship_class: 'context', relationship_id: 3, verified: false, observable_key: null},
      {from: '990003', to: '990002', direction: 'shared', kind: 'shared_observable', relationship_class: 'observable', relationship_id: null, verified: false, observable_key: 'fed:target_range:upper_bound'}]}
  ]}
  it('lists each market with its distance and path', () => {
    const html = text(React.createElement(AffectedList, {result}))
    expect(html).toContain('Chain market 990003?')
    expect(html).toContain('990003 · 1 hop')
    expect(html).toContain('990002 · 2 hops')
    expect(html).toContain('←same_topic—')
    expect(html).toContain('≈ shared fed:target_range:upper_bound ≈')
  })
  it('says when nothing is reached', () => {
    expect(text(React.createElement(AffectedList, {result: {market_id: '1', depth: 1, affected: []}}))).toContain('No stored market is reached within 1 hop.')
  })
})

describe('saved hedge studies', () => {
  const shown: ResearchRequest = {operation: 'hedge', primary: {market: '910003', side: 'YES', shares: 100, entry_price: 0.6},
    sizing: {mode: 'shares', value: 100}, candidates: ['910002'], scenario_probabilities: {a: 0.5}}
  it('saves the analysis shown, as it was asked for, with the note', () => {
    expect(studyRequest(shown, '  why  ')).toEqual({...shown, operation: 'hedge_save', text: 'why'})
    expect(studyRequest(shown, ' ')).toEqual({...shown, operation: 'hedge_save'})
    expect(() => validateResearchRequest(studyRequest(shown, 'note'))).not.toThrow()
  })
  it('lists studies with their uncovered scenarios', () => {
    const studies: HedgeStudySummary[] = [{study_id: 1, market_id: '910003', computed_at: '2026-12-04T12:00:00+00:00', note: 'baseline',
      result_sha256: 'ab', primary_side: 'YES', primary_shares: 100, primary_entry_price: 0.6, sizing_mode: 'shares', sizing_value: 100,
      candidates: [{market: '910002', side: 'YES', kind: 'partial_hedge', min_pnl: -63, max_pnl: 37, uncovered: ['none'], uncovered_labels: ['none of these']}]}]
    const html = text(React.createElement(SavedStudies, {studies}))
    expect(html).toContain('Study 1')
    expect(html).toContain('baseline')
    expect(html).toContain('uncovered: none of these [none]')
    expect(text(React.createElement(SavedStudies, {studies: []}))).toContain('No saved studies yet')
  })
  it('shows the saved-studies card on the Hedge sub-tab', () => {
    const html = text(React.createElement(ResearchProvider, null, React.createElement(HedgePanel, {market})))
    expect(html).toContain('Saved hedge studies')
  })
})

describe('exports', () => {
  it('labels a rendered v3 snapshot separately from legacy exports', () => {
    expect(packetLabels.polyberg_research_packet_v3).toBe('packet v3 (depth and rewards)')
  })
  it('offers packet v2 behind a checkbox that is off by default', () => {
    const html = text(React.createElement(ResearchProvider, null, React.createElement(Exports, {market})))
    expect(html).toContain('Include context (packet v2)')
    expect(html).toMatch(/<input type="checkbox"\/>/)
  })
})
