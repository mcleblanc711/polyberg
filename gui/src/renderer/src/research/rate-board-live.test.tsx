import { beforeEach, describe, expect, it, vi } from 'vitest'

// A stateful hook harness without a DOM: hooks keep their values by call order across renders,
// setters apply at once, and effects run after a render when their dependencies change.
const h = vi.hoisted(() => ({slots: [] as Record<string, unknown>[], i: 0, effects: [] as (() => void)[], data: {} as object}))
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


function render<T>(component: () => T): T {
  h.i = 0; h.effects = []
  const out = component()
  for (const effect of h.effects) effect()
  return out
}
const settle = async (): Promise<void> => { for (let i = 0; i < 5; i++) await new Promise(r => setTimeout(r, 0)) }
vi.mock('./ResearchProvider', () => ({ useResearch: () => ({ data: h.data }) }))
const { RateBoard } = await import('./RateBoard')
const { useMarketSelection } = await import('./selection')

interface Call { request: Record<string, unknown>; resolve: (v: unknown) => void; reject: (e: Error) => void }
let calls: Call[]
beforeEach(() => {
  h.slots = []; calls = []; h.data = {}
  ;(globalThis as {window?: unknown}).window = { research: {
    request: (request: Record<string, unknown>) => new Promise((resolve, reject) => { calls.push({request, resolve, reject}) })
  } }
})
const board = (tag: string) => ({project: tag, since: null, computed_at: '', assumption: '', cumulative_note: '',
  banks: [{bank: 'boc', name: 'Bank of Canada', meetings: [], last_decision: null, earlier_decisions: 0,
    other_markets: [{event_id: tag, title: `rows of ${tag}`, trading_end: null, ended: false, warnings: [], markets: []}]}]})
const text = (node: unknown): string => JSON.stringify(node, (k, v) => k === '_owner' || k === '_store' ? undefined : v)

describe('the board shows only the selected project', () => {
  it('hides the previous project while the new one loads, and ignores its late answer', async () => {
    let project = 'A'
    const draw = () => render(() => RateBoard({project, onOpen: () => undefined, onClose: () => undefined}))
    draw()
    calls[0].resolve(board('A')); await settle()
    expect(text(draw())).toContain('rows of A')
    project = 'B'
    const pending = text(draw())
    expect(pending).not.toContain('rows of A')
    expect(pending).toContain('Rate meetings · ')
    expect(pending).toContain('Loading')
    calls[1].resolve(board('B')); await settle()
    expect(text(draw())).toContain('rows of B')
  })
  it('a slow answer for the earlier project never shows under the new one', async () => {
    let project = 'A'
    const draw = () => render(() => RateBoard({project, onOpen: () => undefined, onClose: () => undefined}))
    draw()
    project = 'B'; draw()
    calls[0].resolve(board('A')); await settle()
    expect(text(draw())).not.toContain('rows of A')
    calls[1].resolve(board('B')); await settle()
    expect(text(draw())).toContain('rows of B')
  })
})

const listed = (id: string) => ({identification: {market_id: id}}) as never
describe('opening a contract by ID', () => {
  it('loads a contract the sidebar does not list instead of showing another', async () => {
    const markets = [listed('922')]
    const draw = () => render(() => useMarketSelection(markets))
    expect(draw().market).toBe(markets[0])
    draw().open('923')
    expect(calls[0].request).toEqual({operation: 'show', market: '923'})
    const loading = draw()
    expect(loading.market).toBeUndefined(); expect(loading.loading).toBe(true)
    const hidden = listed('923')
    calls[0].resolve(hidden); await settle()
    const after = draw()
    expect(after.market).toBe(hidden); expect(after.loading).toBe(false)
  })
  it('selects a listed contract without loading it', () => {
    const markets = [listed('922'), listed('923')]
    const draw = () => render(() => useMarketSelection(markets))
    draw().open('923')
    expect(calls).toHaveLength(0)
    expect(draw().market).toBe(markets[1])
  })
  it('keeps the newest choice when an earlier load answers late', async () => {
    const markets = [listed('922')]
    const draw = () => render(() => useMarketSelection(markets))
    draw().open('923')
    draw().select('922')
    calls[0].resolve(listed('923')); await settle()
    expect(draw().market).toBe(markets[0])
  })
  it('keeps the requested ID and reports a failed load instead of showing another contract', async () => {
    const markets = [listed('922')]
    const draw = () => render(() => useMarketSelection(markets))
    draw().open('923')
    calls[0].reject(new Error('disk I/O error')); await settle()
    const after = draw()
    expect(after.market).toBeUndefined(); expect(after.loading).toBe(false)
    expect(after.failed).toEqual({id: '923', message: 'disk I/O error'})
    draw().select('922')
    const back = draw()
    expect(back.market).toBe(markets[0]); expect(back.failed).toBeNull()
  })
  it('only the newest of two opens of the same contract updates the pane', async () => {
    const markets = [listed('922')]
    const draw = () => render(() => useMarketSelection(markets))
    draw().open('923')
    draw().open('923')
    calls[0].reject(new Error('first failed')); await settle()
    const between = draw()
    expect(between.loading).toBe(true); expect(between.failed).toBeNull()
    const hidden = listed('923')
    calls[1].resolve(hidden); await settle()
    expect(draw().market).toBe(hidden)
  })
  it('a failed reopen of a contract loaded before reports the error, not the old copy', async () => {
    const markets = [listed('922')]
    const draw = () => render(() => useMarketSelection(markets))
    draw().open('923')
    calls[0].resolve(listed('923')); await settle()
    expect(draw().market?.identification.market_id).toBe('923')
    draw().open('923')
    const reloading = draw()
    expect(reloading.loading).toBe(true); expect(reloading.market).toBeUndefined()
    calls[1].reject(new Error('disk I/O error')); await settle()
    const after = draw()
    expect(after.market).toBeUndefined()
    expect(after.failed).toEqual({id: '923', message: 'disk I/O error'})
  })
})
