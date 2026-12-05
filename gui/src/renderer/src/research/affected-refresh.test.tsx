import { beforeEach, describe, expect, it, vi } from 'vitest'

// No DOM here: a minimal hook harness. useEffect runs its callback when its dependencies change
// between renders, as React does; useResearch returns whatever the provider last loaded.
const hooks = vi.hoisted(() => ({ deps: [] as unknown[][], index: 0, data: {} as object }))
vi.mock('react', async (original) => {
  const actual = await original<typeof import('react')>()
  return {
    ...actual,
    useState: <T,>(initial: T) => [initial, () => undefined],
    useEffect: (effect: () => void, deps: unknown[]) => {
      const i = hooks.index++
      const before = hooks.deps[i]
      if (!before || deps.some((d, j) => !Object.is(d, before[j]))) { hooks.deps[i] = deps; effect() }
    }
  }
})
vi.mock('./ResearchProvider', () => ({ useResearch: () => ({ data: hooks.data }) }))

const { AffectedPanel } = await import('./AffectedPanel')

describe('affected list refresh', () => {
  const calls: unknown[] = []
  beforeEach(() => {
    calls.length = 0; hooks.deps = []
    ;(globalThis as {window?: unknown}).window = { research: { request: (r: unknown) => { calls.push(r); return new Promise(() => undefined) } } }
  })
  const render = (data: object): void => { hooks.index = 0; hooks.data = data; AffectedPanel({marketId: '990001'}) }
  it('asks again after the provider reloads following a graph edit', () => {
    render({markets: []})
    expect(calls).toHaveLength(1)
    render(hooks.data)  // a rerender with the same data: no new request
    expect(calls).toHaveLength(1)
    render({markets: [], reloaded: true})  // a save reloads the provider with new data
    expect(calls).toHaveLength(2)
    expect(calls[1]).toEqual({operation: 'affected', market: '990001', depth: 2})
  })
})
