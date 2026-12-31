import { describe, expect, test } from 'vitest'
import type { Cell, QueryRows } from '../results/rows'
import { extractGraph, type Graph } from './graphData'
import { chips, chipTables, openingChip, travel, travelNote } from './travel'

const rows = (types: Record<string, string>, ...data: Cell[][]): QueryRows => ({
  meta: Object.entries(types).map(([name, type]) => ({ name, type })),
  data,
})
const node = (id: string, label: string, properties: Record<string, Cell> = {}) => ({
  id,
  labels: [label],
  properties,
})
const rel = (id: string, type: string, start: string, end: string) => ({
  id,
  type,
  start,
  end,
  properties: {},
})
// A page of (a, r, b) rows.
const page = (...triples: [object, object, object][]): Graph =>
  extractGraph(rows({ a: 'Node', r: 'Relationship', b: 'Node' }, ...(triples as Cell[][])))!
const ids = (g: Graph) => g.nodes.map((n) => n.id)

const ada = node('n1', 'Person', { name: 'Ada', age: 34 })
const ben = node('n2', 'Person', { name: 'Ben' })
const lab = node('n3', 'Company', { name: 'Northwind Labs' })
const whole = () =>
  page([ada, rel('r1', 'KNOWS', 'n1', 'n2'), ben], [ada, rel('r2', 'WORKS_AT', 'n1', 'n3'), lab])

// p1..p3 are Person; c1 works with all three, c2 with p1, c3 with p2.
const [p1, p2, p3] = ['p1', 'p2', 'p3'].map((id) => node(id, 'Person'))
const [c1, c2, c3] = ['c1', 'c2', 'c3'].map((id) => node(id, 'Company'))
const star = () =>
  page(
    [p1, rel('e1', 'AT', 'p1', 'c1'), c1],
    [p2, rel('e2', 'AT', 'p2', 'c1'), c1],
    [p3, rel('e3', 'AT', 'p3', 'c1'), c1],
    [p1, rel('e4', 'AT', 'p1', 'c2'), c2],
    [p2, rel('e5', 'AT', 'p2', 'c3'), c3],
  )

describe('chips', () => {
  // req: graph, chips, listed, order
  test('chips lists all, labels then types, in result order, with counts', () => {
    expect(chips(whole()).map(({ key, count }) => ({ key, count }))).toEqual([
      { key: 'all', count: 5 },
      { key: 'label:Person', count: 2 },
      { key: 'label:Company', count: 1 },
      { key: 'type:KNOWS', count: 1 },
      { key: 'type:WORKS_AT', count: 1 },
    ])
  })

  test('a label and a type of the same name are two chips', () => {
    const g = page([node('a', 'Owner'), rel('r', 'Owner', 'a', 'b'), node('b', 'Thing')])
    expect(chips(g).map((c) => c.key)).toEqual(['all', 'label:Owner', 'label:Thing', 'type:Owner'])
  })

  // req: graph, chips, listed, order
  test('a node with two labels counts under both', () => {
    const both = { id: 'x', labels: ['Person', 'Admin'], properties: {} }
    const g = extractGraph(rows({ n: 'Node' }, [both], [ada]))!
    expect(chips(g).map(({ key, count }) => [key, count])).toEqual([
      ['all', 2],
      ['label:Person', 2],
      ['label:Admin', 1],
    ])
  })
})

describe('openingChip', () => {
  // req: graph, chips, opening, type
  test('openingChip is all under the cap, else the first label, else the first type', () => {
    expect(openingChip(whole())).toBe('all')
    expect(openingChip(whole(), 2)).toBe('label:Person')
    // Relationships alone: their ends are stubs, and stubs carry no label.
    const ends = extractGraph(
      rows({ r: 'Relationship' }, [rel('r1', 'KNOWS', 'a', 'b')], [rel('r2', 'KNOWS', 'b', 'c')]),
    )!
    expect(openingChip(ends, 2)).toBe('type:KNOWS')
  })
})

describe('travel', () => {
  // req: graph, chips, graph, most linked
  test('travel on a label draws it, then neighbours most linked first, up to the cap', () => {
    const t = travel(star(), 'label:Person', new Set(), 5)
    expect(ids(t.drawn)).toEqual(['p1', 'p2', 'p3', 'c1', 'c2'])
    expect(t.core).toEqual({ shown: 3, total: 3 })
    expect(t.neighbours).toEqual({ shown: 2, total: 3 })
    expect(t.drawn.edges.map((e) => e.id)).toEqual(['e1', 'e2', 'e3', 'e4'])
  })

  // req: graph, travel, cap, no neighbours
  test('a type over the cap draws its first nodes and no neighbours', () => {
    const p4 = node('p4', 'Person')
    const g = page(
      [p1, rel('e1', 'AT', 'p1', 'c1'), c1],
      [p2, rel('e2', 'AT', 'p2', 'c1'), c1],
      [p3, rel('e3', 'AT', 'p3', 'c1'), c1],
      [p4, rel('e4', 'AT', 'p4', 'c1'), c1],
    )
    const t = travel(g, 'label:Person', new Set(), 3)
    expect(ids(t.drawn)).toEqual(['p1', 'p2', 'p3'])
    expect(t.core).toEqual({ shown: 3, total: 4 })
    expect(t.neighbours).toEqual({ shown: 0, total: 0 })
  })

  // req: graph, chips, graph, type
  test('a relationship type draws its relationships and their ends', () => {
    const t = travel(whole(), 'type:KNOWS', new Set())
    expect(ids(t.drawn)).toEqual(['n1', 'n2', 'n3'])
    expect(t.core).toEqual({ shown: 2, total: 2 })
    expect(t.drawn.edges.map((e) => e.id)).toEqual(['r1', 'r2'])
  })

  test('an expanded node adds its neighbours past the cap', () => {
    expect(ids(travel(star(), 'label:Person', new Set(), 4).drawn)).toEqual([
      'p1',
      'p2',
      'p3',
      'c1',
    ])
    const t = travel(star(), 'label:Person', new Set(['p1']), 4)
    expect(ids(t.drawn)).toEqual(['p1', 'p2', 'p3', 'c1', 'c2'])
    expect(t.neighbours).toEqual({ shown: 2, total: 3 })
  })

  test('a clicked node past the cap stays drawn, with its neighbours', () => {
    // Company is over a cap of 1, so only c1 is in its core; c3 was clicked.
    const t = travel(star(), 'label:Company', new Set(['c3']), 1)
    expect(ids(t.drawn)).toEqual(['p2', 'c1', 'c3'])
  })

  test('a picked node or relationship past the cap is drawn too', () => {
    expect(ids(travel(star(), 'label:Company', new Set(), 1, 'c3').drawn)).toEqual(['c1', 'c3'])
    expect(ids(travel(star(), 'label:Company', new Set(), 1, 'e5').drawn)).toEqual([
      'p2',
      'c1',
      'c3',
    ])
  })

  test('an expanded stub or unknown id adds nothing', () => {
    const ends = extractGraph(rows({ r: 'Relationship' }, [rel('r1', 'KNOWS', 'a', 'b')]))!
    const before = ids(travel(ends, 'type:KNOWS', new Set()).drawn)
    expect(ids(travel(ends, 'type:KNOWS', new Set(['a', 'nope'])).drawn)).toEqual(before)
  })

  test('all on a page of relationships alone draws them and their stub ends', () => {
    const ends = extractGraph(rows({ r: 'Relationship' }, [rel('r1', 'KNOWS', 'a', 'b')]))!
    const t = travel(ends, 'all', new Set())
    expect([ids(t.drawn), t.drawn.edges.length]).toEqual([['a', 'b'], 1])
  })

  test('all under the cap draws the whole page', () => {
    const t = travel(whole(), 'all', new Set())
    expect(ids(t.drawn)).toEqual(['n1', 'n2', 'n3'])
    expect(t.drawn.edges).toHaveLength(2)
  })
})

describe('chipTables', () => {
  test('chipTables: a label lists only its nodes with its own columns; a type only its relationships', () => {
    const people = chipTables(whole(), 'label:Person')
    expect(people.nodes!.meta.map((m) => m.name)).toEqual(['labels', 'name', 'age'])
    expect(people.nodes!.ids).toEqual(['n1', 'n2'])
    expect(people.edges).toBeNull()
    const knows = chipTables(whole(), 'type:KNOWS')
    expect(knows.nodes).toBeNull()
    expect(knows.edges!.ids).toEqual(['r1'])
    const all = chipTables(whole(), 'all')
    expect([all.nodes!.ids.length, all.edges!.ids.length]).toEqual([3, 2])
  })
})

describe('travelNote', () => {
  test('travelNote', () => {
    const [all, person] = chips(star())
    expect(travelNote(person, travel(star(), 'label:Person', new Set(), 5))).toBe(
      'Person 3 · neighbours 2 of 3',
    )
    expect(travelNote(person, travel(star(), 'label:Person', new Set(), 2))).toBe(
      'Person 2 of 3 nodes',
    )
    const at = chips(star()).find((c) => c.key === 'type:AT')!
    expect(travelNote(at, travel(star(), 'type:AT', new Set(), 2))).toBe('AT 2 of 6 nodes')
    expect(travelNote(all, travel(star(), 'all', new Set()))).toBe('All 11')
  })
})
