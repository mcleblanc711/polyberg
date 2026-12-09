import { useCallback, useEffect, useRef, useState } from 'react'
import type { ResearchDiscovery, ResearchRequest } from '../../../shared/research'

// Ended markets (closed, archived, inactive, or stored as open with an end date long past) are
// left out of the sidebar and of search results unless the user asks for them. The choice is
// saved in localStorage under this key and shared by both requests.
export const SHOW_CLOSED_KEY = 'polyberg:research.showClosed'

export interface ListQuery { project?: string; all_markets?: boolean }

export const listRequest = (query: ListQuery, showClosed: boolean): ResearchRequest =>
  ({operation: 'list', ...query, ...(showClosed ? {include_closed: true} : {})})

export const searchRequest = (reference: string, showClosed: boolean): ResearchRequest =>
  ({operation: 'search', reference, ...(showClosed ? {include_closed: true} : {})})

export const hiddenNote = (hidden: number | undefined): string =>
  hidden ? `${hidden} closed ${hidden === 1 ? 'contract' : 'contracts'} hidden` : ''

// "N open of M contracts" when an event has ended children. The open count comes from the full
// event (open_market_ids), so it reads the same whether closed contracts are shown or not.
export function contractCount(event: ResearchDiscovery['events'][number]): string {
  const total = event.expected_market_ids.length
  const open = event.open_market_ids?.length
  return open != null && open !== total ? `${open} open of ${total} contracts` : `${total} contracts`
}

type Run = <T>(request: ResearchRequest) => Promise<T>

// Public search results that follow the Show closed toggle: while results are shown, a toggle
// clears them and re-runs the last submitted query in the new mode, so results of the old mode
// never stay on screen, even when the re-run fails. Only the newest answer is kept, so a reply
// to a superseded request (an earlier mode or query) never replaces it.
export function useLiveSearch(run: Run, showClosed: boolean): {
  discovery: ResearchDiscovery | null; submit: (reference: string) => Promise<void>; close: () => void
} {
  const [discovery, setDiscovery] = useState<ResearchDiscovery | null>(null)
  const [submitted, setSubmitted] = useState<string | null>(null)
  const generation = useRef(0)
  const latest = useRef(run)
  latest.current = run
  const search = useCallback(async (reference: string, show: boolean): Promise<void> => {
    const current = ++generation.current
    setSubmitted(reference)
    const result = await latest.current<ResearchDiscovery>(searchRequest(reference, show))
    if (current === generation.current) setDiscovery(result)
  }, [])
  useEffect(() => {
    if (submitted === null) return
    setDiscovery(null)
    void search(submitted, showClosed).catch(() => undefined)
    // Only a toggle re-runs the query; a new submission runs it itself.
  }, [showClosed])
  const close = useCallback(() => { generation.current++; setDiscovery(null); setSubmitted(null) }, [])
  return {discovery, submit: reference => search(reference, showClosed), close}
}
