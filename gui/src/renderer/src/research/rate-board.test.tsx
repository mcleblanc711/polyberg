import React from 'react'
import { renderToString } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { isIsoTime, validateResearchRequest, type RateBank, type RateBucketCell } from '../../../shared/research'
import { BankBoard, BOARD_SINCE_KEY, boardRequest, bps, localInput, sinceIso, sumOff, tone } from './RateBoard'

const text = (element: React.ReactElement): string => renderToString(element).replace(/<!-- -->/g, '')
const cell = (key: string, label: string, price: number, delta: number | null): RateBucketCell => ({
  key, label, market_id: `9${key}`, question: `Synthetic ${label}?`, ended: false, price, price_source: 'midpoint',
  retrieved_at: '2031-06-03T16:00:00Z', baseline: delta == null ? null : price - delta, baseline_retrieved_at: null, delta
})
const bank: RateBank = {
  bank: 'boc', name: 'Bank of Canada', earlier_decisions: 2,
  last_decision: {event_id: '799', title: 'Bank of Canada Decision in June?', trading_end: null, settled_bucket: '+25', settled_market_id: '913', warnings: ['Missing buckets: −50+']},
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
    for (const part of ['Bank of Canada Decision in July?', '45.0¢', '48.0¢', '0.960', '+11.5 bp', 'settled +25', 'not the official record', '2 earlier hidden', 'Missing buckets: +50+', 'Last decision: Missing buckets: −50+', 'Fed path?', 'raw prices'])
      expect(html).toContain(part)
    expect(html).not.toContain('since')
  })
  it('shows signed deltas and says when there is no baseline', () => {
    const html = text(<BankBoard bank={bank} compare onOpen={() => undefined} />)
    expect(html).toContain('class="down">−10.0¢'); expect(html).toContain('class="up">+10.0¢')
    expect(html).toContain('no baseline'); expect(html).toContain('+2.5 bp since')
  })
  it('accepts the same ISO times as Python, and refuses the rest', () => {
    for (const ok of ['2031-06-03', '2031-06-03T18:00', '2031-06-03T18:00:00.000Z', '2031-06-03T13:00:00-05:00', '2032-02-29T00:00:00Z'])
      expect(isIsoTime(ok)).toBe(true)
    for (const bad of ['12/09/2026', '2031-02-30T12:00:00Z', '2031-02-29', '2031-06-03x18:00:00Z', '2031-06-03 18:00', '2031-06-03T24:00',
      '2031-06-03T18:60', '2031-13-01', '2031-06-03T18:00:00.1234567Z', '2031-06-03T18:00:00+24:00', '2031-06-03T18:00:00+05:60', '2031-06-03T18:00:60Z', '', '2031-06-03T18:00:00Z' + ' '.repeat(30)])
      expect(isIsoTime(bad), bad).toBe(false)
    expect(() => validateResearchRequest({operation: 'rate_board', since: '2031-02-30T12:00:00Z'})).toThrow('Invalid since time')
    expect(() => validateResearchRequest({operation: 'rate_board', since: '12/09/2026'})).toThrow('Invalid since time')
  })
  it('flags Σ only beyond three points', () => {
    expect(sumOff(1.03)).toBe(false); expect(sumOff(0.97)).toBe(false); expect(sumOff(1.030001)).toBe(true); expect(sumOff(0.969)).toBe(true)
    const html = text(<BankBoard bank={{...bank, meetings: [{...bank.meetings[0], sum: 1.03}]}} compare={false} onOpen={() => undefined} />)
    expect(html).not.toContain('class="warning">1.030')
  })
  it('seeds a chosen time as the local wall time of the same instant', () => {
    const at = new Date('2031-06-03T17:00:00Z')
    const seeded = localInput(at)
    expect(seeded).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/)
    expect(new Date(seeded).getTime()).toBe(at.getTime())  // datetime-local text is read as local time
    expect(sinceIso(seeded, new Date())).toBe(at.toISOString())
  })
  it('lists every selected contract of an other-market event, ended ones marked', () => {
    const ended = {market_id: '920', question: 'Will the Bank of Canada decrease the rate?', ended: true, price: 0.12, price_source: 'midpoint' as const,
      retrieved_at: null, baseline: 0.02, baseline_retrieved_at: null, delta: 0.1}
    const mixed = {...bank, other_markets: [{event_id: '800', title: 'Mixed July', trading_end: null, ended: false,
      warnings: ['Some contracts in this event could not be read as rate buckets'], markets: [ended]}]}
    const html = text(<BankBoard bank={mixed} compare onOpen={() => undefined} />)
    expect(html).toContain('1 contracts')
    expect(html).toContain('Will the Bank of Canada decrease the rate?')
    expect(html).toContain('12.0¢'); expect(html).toContain('+10.0¢')
    expect(html).toContain('badge ended')
  })
  it('marks an ended other-market event that is kept for its warning', () => {
    const closed = {market_id: '921', question: 'Will the Bank of Canada surprise markets in July?', ended: true, price: 0.03, price_source: 'midpoint' as const,
      retrieved_at: null, baseline: null, baseline_retrieved_at: null, delta: null}
    const kept = {...bank, other_markets: [{event_id: '800', title: 'Mixed July', trading_end: null, ended: true,
      warnings: ['Some contracts in this event could not be read as rate buckets'], markets: [closed]}]}
    const html = text(<BankBoard bank={kept} compare={false} onOpen={() => undefined} />)
    const summary = html.match(/<summary>.*?<\/summary>/s)?.[0] ?? ''
    expect(summary).toContain('Mixed July'); expect(summary).toContain('badge ended')
    expect(html).toContain('Some contracts in this event could not be read as rate buckets')
    expect(html).toContain('3.0¢')
  })
})
