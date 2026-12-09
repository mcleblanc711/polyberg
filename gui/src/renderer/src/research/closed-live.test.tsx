import { beforeEach, describe, expect, it, vi } from 'vitest'

// A stateful hook harness without a DOM: hooks keep their values by call order across renders,
// setters apply at once, and effects run after a render when their dependencies change.
const h = vi.hoisted(() => ({slots: [] as Record<string, unknown>[], i: 0, effects: [] as (() => void)[]}))
vi.mock('react', async (original) => {
  const actual = await original<typeof import('react')>()
  const same = (a: unknown[] | undefined, b: unknown[]): boolean => !!a && a.length === b.length && a.every((x, j) => Object.is(x, b[j]))
  return {
    ...actual,
    useState: (initial: unknown) => {
      const i = h.i++
      h.slots[i] ??= {value: typeof initial === 'function' ? (initial as () => unknown)() : initial}
      const slot = h.slots[i]
      return [slot.value, (v: unknown) => { slot.value = typeof v === 'function' ? (v as (p: unknown) => unknown)(slot.value) : v }]
    },
    useRef: (initial: unknown) => { const i = h.i++; return (h.slots[i] ??= {current: initial}) },
    useCallback: (callback: unknown, deps: unknown[]) => {
      const i = h.i++
      const slot = h.slots[i]
      if (slot && same(slot.deps as unknown[], deps)) return slot.callback
      h.slots[i] = {callback, deps}
      return callback
    },
    useEffect: (effect: () => void | (() => void), deps: unknown[]) => {
      const i = h.i++
      const slot = h.slots[i]
      if (slot && same(slot.deps as unknown[], deps)) return
      h.effects.push(() => { (slot?.cleanup as (() => void) | undefined)?.(); h.slots[i] = {deps, cleanup: effect()} })
    }
  }
})
vi.mock('../lib/useLocalState', async () => {
  const React = await import('react')
  return { useLocalState: <T,>(_key: string, fallback: T) => React.useState<T>(fallback) }
})

const { contractCount, useLiveSearch } = await import('./closed')
const { ResearchProvider } = await import('./ResearchProvider')

function render<T>(component: () => T): T {
  h.i = 0; h.effects = []
  const out = component()
  for (const effect of h.effects) effect()
  return out
}
const settle = async (): Promise<void> => { for (let i = 0; i < 5; i++) await new Promise(r => setTimeout(r, 0)) }

interface Call { request: Record<string, unknown>; resolve: (v: unknown) => void }
let calls: Call[]
beforeEach(() => {
  h.slots = []; calls = []
  ;(globalThis as {window?: unknown}).window = { research: {
    onChange: () => () => undefined,
    request: (request: Record<string, unknown>) => new Promise(resolve => { calls.push({request, resolve}) })
  } }
})
const result = (tag: string) => ({events: [], markets: [], warnings: [], tag})

describe('search follows the Show closed toggle', () => {
  it('re-runs the shown query in the new mode, both ways', async () => {
    const run = (r: unknown): Promise<unknown> => window.research.request(r as never)
    let show = false
    const draw = () => render(() => useLiveSearch(run as never, show))
    void draw().submit('mixed')
    expect(calls.map(c => c.request)).toEqual([{operation: 'search', reference: 'mixed'}])
    calls[0].resolve(result('hidden')); await settle()
    expect(draw().discovery).toMatchObject({tag: 'hidden'})
    show = true; draw()
    expect(calls[1].request).toEqual({operation: 'search', reference: 'mixed', include_closed: true})
    calls[1].resolve(result('shown')); await settle()
    expect(draw().discovery).toMatchObject({tag: 'shown'})
    show = false; draw()
    expect(calls[2].request).toEqual({operation: 'search', reference: 'mixed'})
    calls[2].resolve(result('hidden again')); await settle()
    expect(draw().discovery).toMatchObject({tag: 'hidden again'})
  })
  it('discards an answer superseded by a toggle', async () => {
    const run = (r: unknown): Promise<unknown> => window.research.request(r as never)
    let show = true
    const draw = () => render(() => useLiveSearch(run as never, show))
    void draw().submit('mixed')
    show = false; draw()
    calls[1].resolve(result('current')); await settle()
    calls[0].resolve(result('stale')); await settle()
    expect(draw().discovery).toMatchObject({tag: 'current'})
  })
  it('clears the shown results when a toggle starts, so a failed re-run leaves none in the old mode', async () => {
    const run = (r: unknown): Promise<unknown> => window.research.request(r as never)
    let show = true
    const draw = () => render(() => useLiveSearch(run as never, show))
    void draw().submit('mixed')
    calls[0].resolve(result('with closed')); await settle()
    expect(draw().discovery).toMatchObject({tag: 'with closed'})
    show = false; draw()  // the toggle's effect runs after this render
    expect(draw().discovery).toBeNull()
    await settle()
    expect(draw().discovery).toBeNull()
    calls[1].resolve(result('without closed')); await settle()
    expect(draw().discovery).toMatchObject({tag: 'without closed'})
  })
  it('keeps no results after a failed re-run', async () => {
    let fail = false
    const run = (r: unknown): Promise<unknown> => fail ? Promise.reject(new Error('Public search failed')) : window.research.request(r as never)
    let show = true
    const draw = () => render(() => useLiveSearch(run as never, show))
    void draw().submit('mixed')
    calls[0].resolve(result('with closed')); await settle()
    fail = true; show = false; draw(); await settle()
    expect(draw().discovery).toBeNull()
  })
  it('does not search on a toggle when no results are shown', async () => {
    const run = (r: unknown): Promise<unknown> => window.research.request(r as never)
    let show = false
    const draw = () => render(() => useLiveSearch(run as never, show))
    draw(); show = true; draw()
    expect(calls).toHaveLength(0)
    void draw().submit('q'); calls[0].resolve(result('r')); await settle()
    draw().close(); show = false; draw()
    expect(calls).toHaveLength(1)
    expect(draw().discovery).toBeNull()
  })
})

describe('the provider reloads with the current filters', () => {
  it('a request finishing after the toggle changed reloads without include_closed', async () => {
    type Value = {showClosed: boolean; setShowClosed: (v: boolean) => void; request: (r: unknown) => Promise<unknown>}
    const draw = (): Value => (render(() => ResearchProvider({children: null})) as {props: {value: Value}}).props.value
    let value = draw()
    expect(calls[0].request).toEqual({operation: 'list'})
    calls[0].resolve({markets: [], projects: []}); await settle()
    value.setShowClosed(true); value = draw()
    expect(calls[1].request).toEqual({operation: 'list', include_closed: true})
    calls[1].resolve({markets: [], projects: []}); await settle()
    const pending = value.request({operation: 'search', reference: 'q', include_closed: true})  // held by the network
    value.setShowClosed(false); value = draw()
    expect(calls[3].request).toEqual({operation: 'list'})
    calls[3].resolve({markets: [], projects: []}); await settle()
    calls[2].resolve(result('search')); await settle()
    expect(calls[4].request).toEqual({operation: 'list'})
    calls[4].resolve({markets: [], projects: []})
    await pending
  })
})

describe('an event says how many of its contracts are open in both modes', () => {
  it('uses the open count from the full event', () => {
    const event = {event_id: '1', title: 'E', expected_market_ids: ['a', 'b'], open_market_ids: ['a']}
    expect(contractCount(event)).toBe('1 open of 2 contracts')
    expect(contractCount({...event, contracts: [{} as never, {} as never]})).toBe('1 open of 2 contracts')
    expect(contractCount({...event, open_market_ids: ['a', 'b']})).toBe('2 contracts')
    expect(contractCount({event_id: '1', title: 'E', expected_market_ids: ['a', 'b']})).toBe('2 contracts')
  })
})
