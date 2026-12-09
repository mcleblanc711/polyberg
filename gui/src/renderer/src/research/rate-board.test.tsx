import React from 'react'
import { renderToString } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { validateResearchRequest, type RateBank, type RateBucketCell } from '../../../shared/research'
import { BankBoard, BOARD_SINCE_KEY, boardRequest, bps, sinceIso, tone } from './RateBoard'

const text = (element: React.ReactElement): string => renderToString(element).replace(/<!-- -->/g, '')
const cell = (key: string, label: string, price: number, delta: number | null): RateBucketCell => ({
  key, label, market_id: `9${key}`, question: `Synthetic ${label}?`, ended: false, price, price_source: 'midpoint',
  retrieved_at: '2031-06-03T16:00:00Z', baseline: delta == null ? null : price - delta, baseline_retrieved_at: null, delta
})
const bank: RateBank = {
  bank: 'boc', name: 'Bank of Canada', earlier_decisions: 2,
  last_decision: {event_id: '799', title: 'Bank of Canada Decision in June?', trading_end: null, settled_bucket: '+25', settled_market_id: '913'},
  meetings: [{event_id: '800', title: 'Bank of Canada Decision in July?', trading_end: '2031-07-15T00:00:00Z', ended: false,
    buckets: [cell('down50', '−50+', 0.01, 0), cell('down25', '−25', 0.02, null), cell('hold', 'Hold', 0.45, -0.1), cell('up25', '+25', 0.48, 0.1), null],
    sum: 0.96, expected_change_bps: 11.5, baseline_expected_change_bps: 9, cumulative_expected_bps: 11.5, baseline_cumulative_expected_bps: null,
    warnings: ['Missing buckets: +50+']}],
  other_markets: [{event_id: '850', title: 'Fed path?', trading_end: null, ended: false, warnings: [], markets: [
    {market_id: '950', question: 'Hike-hold?', ended: false, price: 0.2, price_source: 'displayed', retrieved_at: null, baseline: null, baseline_retrieved_at: null, delta: null}]}]
}

describe('rate-meetings board', () => {
  it('turns a saved choice into a comparison time', () => {
    const now = new Date('2031-06-03T18:00:00Z')
    expect(sinceIso('', now)).toBeUndefined()
    expect(sinceIso('1h', now)).toBe('2031-06-03T17:00:00.000Z')
    expect(sinceIso('24h', now)).toBe('2031-06-02T18:00:00.000Z')
    expect(sinceIso('2031-06-03T14:00:00Z', now)).toBe('2031-06-03T14:00:00.000Z')
    expect(sinceIso('not a time', now)).toBeUndefined()
    expect(BOARD_SINCE_KEY).toBe('polyberg:research.boardSince')
  })
  it('builds requests the desktop validator accepts, and refuses a bad time', () => {
    expect(boardRequest(undefined, undefined)).toEqual({operation: 'rate_board'})
    const request = boardRequest('rate-decisions', '2031-06-03T14:00:00.000Z')
    expect(validateResearchRequest(request)).toEqual({operation: 'rate_board', project: 'rate-decisions', since: '2031-06-03T14:00:00.000Z'})
    expect(() => validateResearchRequest({operation: 'rate_board', since: 'yesterday'})).toThrow('Invalid since time')
    expect(() => validateResearchRequest({operation: 'rate_board', since: 5})).toThrow()
  })
  it('signs basis points', () => {
    expect(bps(null)).toBe('—'); expect(bps(0)).toBe('0.0 bp'); expect(bps(2.5)).toBe('+2.5 bp'); expect(bps(-12.26)).toBe('−12.3 bp')
    expect(bps(-0.02)).toBe('0.0 bp')
    expect(tone(-0.02, 0.05)).toBe(''); expect(tone(-0.06, 0.05)).toBe('down'); expect(tone(0.001)).toBe('up'); expect(tone(null)).toBe('')
  })
  it('shows buckets, sums, expectations and the last decision', () => {
    const html = text(<BankBoard bank={bank} compare={false} onOpen={() => undefined} />)
    for (const part of ['Bank of Canada Decision in July?', '45.0¢', '48.0¢', '0.960', '+11.5 bp', 'settled +25', 'not the official record', '2 earlier hidden', 'Missing buckets: +50+', 'Fed path?', 'raw prices'])
      expect(html).toContain(part)
    expect(html).not.toContain('since')
  })
  it('shows signed deltas and says when there is no baseline', () => {
    const html = text(<BankBoard bank={bank} compare onOpen={() => undefined} />)
    expect(html).toContain('class="down">−10.0¢'); expect(html).toContain('class="up">+10.0¢')
    expect(html).toContain('no baseline'); expect(html).toContain('+2.5 bp since')
  })
})
