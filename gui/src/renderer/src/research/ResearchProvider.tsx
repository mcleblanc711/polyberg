import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import type { ResearchList, ResearchRequest } from '../../../shared/research'
import { useLocalState } from '../lib/useLocalState'
import { SHOW_CLOSED_KEY, listRequest, type ListQuery } from './closed'
interface Context {
  data: ResearchList; loading: boolean; error: string
  query: ListQuery
  setQuery: (value: ListQuery) => void
  showClosed: boolean
  setShowClosed: (value: boolean) => void
  request: <T>(request: ResearchRequest) => Promise<T>
}
const ResearchContext = createContext<Context | null>(null)
export function ResearchProvider({ children }: {children: ReactNode}): JSX.Element {
  const [data, setData] = useState<ResearchList>({markets: [], projects: [], activity: {}, events: {}, venues: {}})
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [query, setQuery] = useState<ListQuery>({})
  const [showClosed, setShowClosed] = useLocalState(SHOW_CLOSED_KEY, false)
  const current = useRef(0)
  const reload = useCallback(async () => {
    const generation = ++current.current
    try {
      const result = await window.research.request<ResearchList>(listRequest(query, showClosed))
      if (generation === current.current) { setData(result); setError('') }
    } catch (e) { if (generation === current.current) setError(String(e)) }
  }, [query, showClosed])
  // A request finishing later reloads with the filters current then, never those it started with.
  const latestReload = useRef(reload)
  latestReload.current = reload
  useEffect(() => {
    void reload()
    let timer: ReturnType<typeof setTimeout>
    const unsubscribe = window.research.onChange(() => { clearTimeout(timer); timer = setTimeout(() => void reload(), 250) })
    return () => { current.current++; clearTimeout(timer); unsubscribe() }
  }, [reload])
  const request = async <T,>(input: ResearchRequest): Promise<T> => {
    setLoading(true); setError('')
    try { const result = await window.research.request<T>(input); await latestReload.current(); return result }
    catch (e) { setError(String(e)); throw e }
    finally { setLoading(false) }
  }
  return <ResearchContext.Provider value={{data, loading, error, query, setQuery, showClosed, setShowClosed, request}}>{children}</ResearchContext.Provider>
}
export function useResearch(): Context {
  const context = useContext(ResearchContext)
  if (!context) throw new Error('Research provider missing')
  return context
}
