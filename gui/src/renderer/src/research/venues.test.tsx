import React from 'react'
import { renderToString } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { ResearchMarket, VenueSummary } from '../../../shared/research'
import { ResearchProvider } from './ResearchProvider'
import { VenueSummaryCard, VenuesPanel } from './VenuesPanel'

const summary = (overrides: Partial<VenueSummary>): VenueSummary => ({
  link_id: 1, venue: 'kalshi', relation: 'same', title: 'Synthetic venue market', money_kind: 'real',
  price_kind: 'last_trade', effective_probability: 0.34, gap_pp: 4, retrieved_at: '2026-10-29T12:00:00+00:00', ...overrides
})
const market = {
  identification: {market_id: '900001', event_id: null, slug: null, question: 'Synthetic question 900001?', condition_id: null,
    question_id: null, protocol: 'v1', lifecycle: 'active', trading_start: null, trading_end: null, page_url: null,
    api_url: 'https://example.invalid/markets/900001', outcomes: []},
  status: 'researching', followed: true, tags: [], projects: [], snapshot: null, rules: null, entries: [], relationships: [],
  last_attempt_at: null, last_success_at: null, warnings: []
} as ResearchMarket

describe('other venues', () => {
  it('summarizes linked venues and shows a difference only for "same" links', () => {
    const html = renderToString(React.createElement(VenueSummaryCard, {onOpen: () => undefined, summaries: [
      summary({}), summary({link_id: 2, venue: 'manifold', relation: 'mirror', money_kind: 'play', price_kind: 'play_money_probability', effective_probability: 0.11, gap_pp: null})
    ]}))
    expect(html).toContain('Kalshi')
    expect(html).toContain('34.0%')
    expect(html).toContain('+4.0 pp')
    expect(html).toContain('Play money')
    expect(html).toContain('Information only')
    expect(html.match(/ pp</g)).toHaveLength(1)
  })
  it('invites a search when nothing is linked', () => {
    const html = renderToString(React.createElement(VenueSummaryCard, {summaries: undefined, onOpen: () => undefined}))
    expect(html).toContain('No other venues linked.')
    expect(html).toContain('Find on Kalshi or Manifold')
  })
  it('states that venues are context and Polymarket is the only trading venue', () => {
    const html = renderToString(React.createElement(ResearchProvider, null, React.createElement(VenuesPanel, {market})))
    expect(html).toContain('Information only.')
    expect(html).toContain('Polymarket remains the only trading venue')
    expect(html).toContain('Find on other venues')
  })
})
