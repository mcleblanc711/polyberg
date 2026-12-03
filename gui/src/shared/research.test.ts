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
