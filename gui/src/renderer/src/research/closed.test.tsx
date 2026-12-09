import React from 'react'
import { renderToString } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { validateResearchRequest, type AffectedResult } from '../../../shared/research'
import { AffectedList } from './AffectedPanel'
import { SHOW_CLOSED_KEY, hiddenNote, listRequest, searchRequest } from './closed'

const text = (element: React.ReactElement): string => renderToString(element).replace(/<!-- -->/g, '')

describe('hide closed markets', () => {
  it('leaves include_closed out by default and sends it only when asked', () => {
    expect(listRequest({}, false)).toEqual({operation: 'list'})
    expect(listRequest({project: 'rate-decisions'}, false)).toEqual({operation: 'list', project: 'rate-decisions'})
    expect(listRequest({all_markets: true}, true)).toEqual({operation: 'list', all_markets: true, include_closed: true})
    expect(searchRequest('Bank of Canada', false)).toEqual({operation: 'search', reference: 'Bank of Canada'})
    expect(searchRequest('Bank of Canada', true)).toEqual({operation: 'search', reference: 'Bank of Canada', include_closed: true})
  })
  it('builds requests the desktop validator accepts', () => {
    for (const request of [listRequest({project: 'p'}, true), searchRequest('q', true)])
      expect(validateResearchRequest(request).include_closed).toBe(true)
  })
  it('saves the choice under the research key', () => {
    expect(SHOW_CLOSED_KEY).toBe('polyberg:research.showClosed')
  })
  it('says how many were hidden, and nothing when none were', () => {
    expect(hiddenNote(undefined)).toBe('')
    expect(hiddenNote(0)).toBe('')
    expect(hiddenNote(1)).toBe('1 closed contract hidden')
    expect(hiddenNote(84)).toBe('84 closed contracts hidden')
  })
  it('keeps ended markets in the affected list and badges them', () => {
    const result: AffectedResult = {market_id: '990001', depth: 1, affected: [
      {market_id: '990002', question: 'Resolved?', lifecycle: 'closed', ended: true, distance: 1, path: []},
      {market_id: '990003', question: 'Stale?', lifecycle: 'active', ended: true, distance: 1, path: []},
      {market_id: '990004', question: 'Open?', lifecycle: 'active', ended: false, distance: 1, path: []}
    ]}
    const html = text(<AffectedList result={result} />)
    expect(html).toContain('Resolved?')
    expect(html.match(/badge ended/g)).toHaveLength(2)
    expect(html).toContain('>closed<')
    expect(html).toContain('>ended<')
  })
})
