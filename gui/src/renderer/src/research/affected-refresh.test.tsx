import { beforeEach, describe, expect, it, vi } from 'vitest'

// No DOM here: a minimal hook harness. useEffect runs its callback when its dependencies change
// between renders, after running the previous run's cleanup, as React does. useState records
// every value set, by the order of the useState call. useResearch returns whatever the provider
// last loaded.
const hooks = vi.hoisted(() => ({
  deps: [] as unknown[][], cleanups: [] as (void | (() => void))[], index: 0, state: 0,
  sets: [] as unknown[][], data: {} as object
}))
vi.mock('react', async (original) => {
  const actual = await original<typeof import('react')>()
  return {
    ...actual,
    useState: <T,>(initial: T) => {
      const i = hooks.state++
      hooks.sets[i] ??= []
      return [initial, (v: T) => { hooks.sets[i].push(v) }]
    },
    useEffect: (effect: () => void | (() => void), deps: unknown[]) => {
      const i = hooks.index++
      const before = hooks.deps[i]
      if (!before || deps.some((d, j) => !Object.is(d, before[j]))) {
        const cleanup = hooks.cleanups[i]
        if (cleanup) cleanup()
        hooks.deps[i] = deps
        hooks.cleanups[i] = effect()
      }
    }
  }
})
vi.mock('./ResearchProvider', () => ({ useResearch: () => ({ data: hooks.data }) }))

const { AffectedPanel } = await import('./AffectedPanel')

describe('affected list refresh', () => {
  const calls: unknown[] = []
  // Each request stays pending until the test settles it, in any order.
  const pending: {resolve: (v: unknown) => void; reject: (e: Error) => void}[] = []
  beforeEach(() => {
    calls.length = 0; pending.length = 0; hooks.deps = []; hooks.cleanups = []; hooks.sets = []
    ;(globalThis as {window?: unknown}).window = { research: { request: (r: unknown) => {
      calls.push(r)
      return new Promise((resolve, reject) => { pending.push({resolve, reject}) })
    } } }
  })
  const render = (data: object): void => { hooks.index = 0; hooks.state = 0; hooks.data = data; AffectedPanel({marketId: '990001'}) }
  const RESULT = 1, FAILED = 2  // useState order in AffectedPanel: depth, result, failed
  const settle = async (): Promise<void> => { await new Promise(r => setTimeout(r, 0)) }
  it('asks again after the provider reloads following a graph edit', () => {
    render({markets: []})
    expect(calls).toHaveLength(1)
    render(hooks.data)  // a rerender with the same data: no new request
    expect(calls).toHaveLength(1)
    render({markets: [], reloaded: true})  // a save reloads the provider with new data
    expect(calls).toHaveLength(2)
    expect(calls[1]).toEqual({operation: 'affected', market: '990001', depth: 2})
  })
  it('keeps the newer answer when an older request resolves after it', async () => {
    render({markets: []})
    render({markets: [], reloaded: true})  // an edit reloads the provider before the first answer
    expect(calls).toHaveLength(2)
    const older = {market_id: '990001', depth: 2, affected: [{market_id: 'stale'}]}
    const newer = {market_id: '990001', depth: 2, affected: [{market_id: 'fresh'}]}
    pending[1].resolve(newer)
    await settle()
    pending[0].resolve(older)  // the superseded request answers last
    await settle()
    expect(hooks.sets[RESULT]).toEqual([newer])
  })
  it('ignores a superseded request that fails after the newer one answered', async () => {
    render({markets: []})
    render({markets: [], reloaded: true})
    const newer = {market_id: '990001', depth: 2, affected: []}
    pending[1].resolve(newer)
    await settle()
    pending[0].reject(new Error('older request failed'))
    await settle()
    expect(hooks.sets[RESULT]).toEqual([newer])
    expect(hooks.sets[FAILED]).toEqual([null, null])  // each run clears the error; no stale one is set
  })
})
