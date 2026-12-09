import { useRef, useState } from 'react'
import type { ResearchMarket } from '../../../shared/research'

// Which market the detail pane shows. A market opened by ID that the sidebar does not list
// (ended and hidden by Show closed, or outside the current filter) is loaded with `show`, so
// opening it never shows another market instead. While it loads the pane shows nothing; if the
// load fails, the pane says so for that ID rather than falling back to the first listed market.
export function useMarketSelection(markets: ResearchMarket[]): {
  market: ResearchMarket | undefined; loading: boolean; failed: {id: string; message: string} | null
  select: (id: string) => void; open: (id: string) => void
} {
  const [selected, setSelected] = useState<string | null>(null)
  const [loaded, setLoaded] = useState<ResearchMarket | null>(null)
  const [pending, setPending] = useState<string | null>(null)
  const [error, setError] = useState<{id: string; message: string} | null>(null)
  // Every select or open takes a new token; only the newest request may update the pane, even
  // when the same contract is opened twice.
  const token = useRef(0)
  const listed = markets.find(m => m.identification.market_id === selected)
  const extra = loaded && loaded.identification.market_id === selected ? loaded : undefined
  const loading = !listed && !extra && selected !== null && pending === selected
  const failed = !listed && !extra && error && error.id === selected ? error : null
  const market = listed || extra || (loading || failed ? undefined : markets[0])
  const select = (id: string): void => { token.current++; setPending(null); setError(null); setSelected(id) }
  const open = (id: string): void => {
    select(id)
    if (markets.some(m => m.identification.market_id === id)) return
    const mine = token.current
    // A copy from an earlier open must not stand in for this load's loading or error state.
    setLoaded(null)
    setPending(id)
    void window.research.request<ResearchMarket>({operation: 'show', market: id})
      .then(m => { if (token.current === mine) setLoaded(m) })
      .catch((e: Error) => { if (token.current === mine) setError({id, message: e.message || String(e)}) })
      .finally(() => { if (token.current === mine) setPending(null) })
  }
  return {market, loading, failed, select, open}
}
