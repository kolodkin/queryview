import { describe, expect, it } from 'vitest'

import type { Graph } from './graphData'
import { GAP, placeNew, type Spot } from './placeNew'

const graph = (ids: string[], links: [string, string][]): Graph => ({
  nodes: ids.map((id) => ({ id, labels: [], properties: {} })),
  edges: links.map(([start, end]) => ({ id: start + end, type: 'T', start, end, properties: {} })),
  labels: [],
})
const apart = (a: Spot, b: Spot) => Math.hypot(a.x - b.x, a.y - b.y)

describe('placeNew', () => {
  const drawn = new Map([
    ['a', { x: 0, y: 0 }],
    ['b', { x: 200, y: 0 }],
  ])

  it('leaves the drawn nodes and puts a linked one beside its node', () => {
    const at = placeNew(graph(['c', 'a', 'b'], [['b', 'c']]), drawn)
    expect([at.get('a'), at.get('b')]).toEqual([drawn.get('a'), drawn.get('b')])
    expect(apart(at.get('b')!, at.get('c')!)).toBeLessThan(2 * GAP)
  })

  it('keeps every node clear of the others, also around a hub that is new itself', () => {
    const spokes = Array.from({ length: 200 }, (_, i) => `s${i}`)
    const g = graph(
      [...spokes, 'hub', 'a', 'b'],
      spokes.map((s) => ['hub', s]),
    )
    const all = [...placeNew(g, drawn).values()]
    expect(all).toHaveLength(203)
    const least = Math.min(...all.flatMap((p, i) => all.slice(i + 1).map((q) => apart(p, q))))
    expect(least).toBeGreaterThanOrEqual(GAP)
  })
})
