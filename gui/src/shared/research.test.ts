import { describe, expect, it } from 'vitest'
import { validateResearchRequest } from './research'

describe('research operation boundary', () => {
  it('accepts structured public requests and source provenance', () => {
    expect(validateResearchRequest({operation: 'follow', reference: 'https://polymarket.com/event/synthetic'}).operation).toBe('follow')
    expect(validateResearchRequest({operation: 'note', market: '900001', category: 'observation', text: 'Synthetic observation', sources: [{url: 'https://example.invalid/source', published_at: '2026-10-26T12:00:00Z'}]}).sources).toHaveLength(1)
  })
  it('accepts market-viewer reads with an allowlisted span', () => {
    expect(validateResearchRequest({operation: 'price_history', market: '900001', span: 'max', refetch: true}).span).toBe('max')
    expect(validateResearchRequest({operation: 'book', market: '900001'}).operation).toBe('book')
  })
  it('accepts venue searches, previews, links and comparisons with allowlisted enums', () => {
    expect(validateResearchRequest({operation: 'venue_search', market: '900001', venue: 'kalshi', reference: 'strait hormuz', include_closed: true}).venue).toBe('kalshi')
    expect(validateResearchRequest({operation: 'venue_preview', venue: 'manifold', external_id: 'SynthBin01'}).external_id).toBe('SynthBin01')
    expect(validateResearchRequest({operation: 'venue_link', market: '900001', venue: 'kalshi', external_id: 'KXSYNTH-26NOV01-T25', outcome_id: '900001:0', external_outcome: 'yes', relation: 'near', orientation: 'inverted', text: 'Different threshold'}).relation).toBe('near')
    expect(validateResearchRequest({operation: 'venue_unlink', market: '900001', link_id: 3}).link_id).toBe(3)
    expect(validateResearchRequest({operation: 'venues', market: '900001', refetch: true}).operation).toBe('venues')
  })
  it.each([
    {operation: 'venue_search', market: '900001', venue: 'metaculus'},
    {operation: 'venue_search', market: '900001', venue: 'polymarket'},
    {operation: 'venue_link', market: '900001', relation: 'equal'},
    {operation: 'venue_link', market: '900001', orientation: 'flipped'},
    {operation: 'venue_preview', venue: 'kalshi', external_id: '../etc/passwd'},
    {operation: 'venue_preview', venue: 'kalshi', external_id: 'KX SYNTH'},
    {operation: 'venue_preview', venue: 'kalshi', external_id: 7},
    {operation: 'venue_unlink', market: '900001', link_id: 0},
    {operation: 'venue_unlink', market: '900001', link_id: '1'},
    {operation: 'venue_link', market: '900001', external_outcome: 'x'.repeat(201)},
    {operation: 'venues', market: '900001', token: 'SYNTHETIC_SECRET'}
  ])('rejects unsupported venue fields and values: %j', request => {
    expect(() => validateResearchRequest(request)).toThrow()
  })
  it('accepts relationship verification, scenarios and hedge requests', () => {
    expect(validateResearchRequest({operation: 'relationship_verify', relationship_id: 4}).relationship_id).toBe(4)
    expect(validateResearchRequest({operation: 'relationship_unverify', relationship_id: 4}).operation).toBe('relationship_unverify')
    expect(validateResearchRequest({operation: 'scenarios', market_ids: ['910003', '910002'], legs: [{market: '910003', side: 'YES', shares: 100, price: 0.6}]}).legs).toHaveLength(1)
    const hedge = validateResearchRequest({operation: 'hedge', primary: {market: '910003', side: 'YES', shares: 100, entry_price: 0.6},
      candidates: ['910002'], sizing: {mode: 'max_loss_in_target', value: 20}, fee_rate: 0.05,
      scenario_probabilities: {'910003': 0.5, '910002': 0.3, none: 0.2}, reduce_fraction: 0.25})
    expect(hedge.sizing?.mode).toBe('max_loss_in_target')
  })
  it.each([
    {operation: 'hedge', positions: []},
    {operation: 'hedge', open_orders: []},
    {operation: 'hedge', primary: {market: '910003', side: 'YES', shares: 1, entry_price: 0.5, wallet: 'SYNTHETIC_SECRET'}},
    {operation: 'hedge', primary: {market: '910003', side: 'YES', shares: 1}},
    {operation: 'hedge', primary: {market: '910003', side: 'MAYBE', shares: 1, entry_price: 0.5}},
    {operation: 'hedge', primary: {market: '910003', side: 'YES', shares: 0, entry_price: 0.5}},
    {operation: 'hedge', primary: {market: '910003', side: 'YES', shares: 1, entry_price: 1.5}},
    {operation: 'hedge', sizing: {mode: 'kelly', value: 1}},
    {operation: 'hedge', sizing: {mode: 'shares', value: -1}},
    {operation: 'hedge', fee_rate: 2},
    {operation: 'hedge', reduce_fraction: '0.5'},
    {operation: 'hedge', scenario_probabilities: {none: 'half'}},
    {operation: 'hedge', candidates: [7]},
    {operation: 'scenarios', legs: [{market: '910003', side: 'YES', shares: 1, price: 0.5, balance: 1}]},
    {operation: 'scenarios', legs: [{market: '910003', side: 'YES', shares: Number.POSITIVE_INFINITY, price: 0.5}]},
    {operation: 'relationship_verify', relationship_id: '4'},
    {operation: 'scenarios', market_ids: Array.from({length: 51}, (_, i) => String(900000 + i))},
    {operation: 'hedge', candidates: Array.from({length: 101}, (_, i) => String(900000 + i))},
    {operation: 'scenarios', market_ids: ['']}
  ])('rejects account-shaped or invalid hedge fields: %j', request => {
    expect(() => validateResearchRequest(request)).toThrow()
  })
  it.each([
    {operation: 'legacy'}, {operation: 'runStage', name: 'ladder'},
    {operation: 'list', wallet: 'SYNTHETIC_SECRET'}, {operation: 'list', db: '/legacy/account.json'},
    {operation: 'packet', output_dir: '/legacy'}, {operation: 'note', sources: [{url: 'file:///legacy'}]},
    {operation: 'note', sources: [{url: 'https://example.invalid', owner: 'SYNTHETIC_SECRET'}]},
    {operation: 'status', market: ['900001']}, {operation: 'verify', entry_id: '1'},
    {operation: 'list', all_markets: 1}, {operation: 'tags', tags: [42]},
    {operation: 'price_history', market: '900001', span: '2y'},
    {operation: 'price_history', market: '900001', span: 7},
    {operation: 'price_history', market: '900001', refetch: 'yes'},
    {operation: 'book', market: '900001', depth: 500}
  ])('rejects unsupported operations, fields, and types: %j', request => {
    expect(() => validateResearchRequest(request)).toThrow()
  })
})

describe('measurement spec operations', () => {
  const spec = {
    observable_key: 'portwatch:hormuz:transit_calls', aggregation: 'SUM', window_start: '2026-05-11', window_end: '2026-05-17',
    operator: '>=', threshold: 20, revision_policy: 'final_published', vessel_scope: 'tanker', rule_quote: 'quoted rule'
  }
  it('accepts every spec operation with allowlisted fields', () => {
    for (const request of [
      {operation: 'spec_propose', market: '900001'}, {operation: 'spec_propose', event: '800001'},
      {operation: 'spec_set', market: '900001', spec}, {operation: 'spec_set', market: '900001', spec: {...spec, operator: 'between', threshold: null, band_low: 20, band_high: 39}},
      {operation: 'spec_set', market: '900001', spec: {...spec, aggregation: 'MAX_ROLLING_MEAN', rolling_days: 7, window_start: null, rounding: 'whole_number_chart'}},
      {operation: 'spec_verify', spec_id: 3}, {operation: 'spec_reject', spec_id: 3},
      {operation: 'specs', market_ids: ['900001', '900002']}, {operation: 'observables'}
    ]) expect(validateResearchRequest(request)).toEqual(request)
  })
  it.each([
    {operation: 'spec_verify', spec_id: 0},
    {operation: 'spec_verify', spec_id: 1.5},
    {operation: 'spec_set', market: '900001', spec: {...spec, wallet: '0xabc'}},
    {operation: 'spec_set', market: '900001', spec: {...spec, rule_quote: undefined}},
    {operation: 'spec_set', market: '900001', spec: {...spec, aggregation: 'MEDIAN'}},
    {operation: 'spec_set', market: '900001', spec: {...spec, observable_key: 'Hormuz'}},
    {operation: 'spec_set', market: '900001', spec: {...spec, window_end: '2026-02-30'}},
    {operation: 'spec_set', market: '900001', spec: {...spec, window_start: '2026-05-18'}},
    {operation: 'spec_set', market: '900001', spec: {...spec, operator: 'between'}},
    {operation: 'spec_set', market: '900001', spec: {...spec, band_low: 1, band_high: 2}},
    {operation: 'spec_set', market: '900001', spec: {...spec, rolling_days: 7}},
    {operation: 'spec_set', market: '900001', spec: {...spec, threshold: -1}},
    {operation: 'spec_set', market: '900001', spec: {...spec, revision_policy: 'whenever'}}
  ])('rejects invalid spec requests: %j', request => {
    expect(() => validateResearchRequest(request)).toThrow()
  })
})

describe('single-date measurement specs', () => {
  const rolling = {observable_key: 'portwatch:hormuz:transit_calls', aggregation: 'ROLLING_MEAN_ON', window_start: '2026-12-31', window_end: '2026-12-31',
    rolling_days: 7, operator: '>=', threshold: 22, revision_policy: 'final_published', vessel_scope: 'tanker', rule_quote: 'q'}
  it('accepts one date and rejects a missing or different start, like the Python service', () => {
    expect(() => validateResearchRequest({operation: 'spec_set', market: '1', spec: rolling})).not.toThrow()
    expect(() => validateResearchRequest({operation: 'spec_set', market: '1', spec: {...rolling, window_start: '2026-12-30'}})).toThrow()
    expect(() => validateResearchRequest({operation: 'spec_set', market: '1', spec: {...rolling, window_start: null}})).toThrow()
  })
})
