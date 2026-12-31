import { describe, expect, test } from 'vitest'
import type { Cell, QueryRows } from '../results/rows'
import { caption, colorLabel, edgeTable, extractGraph, nodeTable, rowsGraph } from './graphData'
import { chipTables } from './travel'

const ada = { id: 'n1', labels: ['Person'], properties: { name: 'Ada', age: 34 } }
const ben = { id: 'n2', labels: ['Person'], properties: { name: 'Ben', city: 'Oslo' } }
const lab = { id: 'n3', labels: ['Company'], properties: { name: 'Northwind Labs' } }
const knows = { id: 'r1', type: 'KNOWS', start: 'n1', end: 'n2', properties: { since: 2016 } }
const worksAt = { id: 'r2', type: 'WORKS_AT', start: 'n1', end: 'n3', properties: {} }

const rows = (types: Record<string, string>, ...data: Cell[][]): QueryRows => ({
  meta: Object.entries(types).map(([name, type]) => ({ name, type })),
  data,
})
const whole = () =>
  extractGraph(
    rows({ a: 'Node', r: 'Relationship', b: 'Node' }, [ada, knows, ben], [ada, worksAt, lab]),
  )!

describe('extractGraph', () => {
  // req: graph, view, once, columns
  test('finds nodes and edges in cells, lists and paths, each once', () => {
    const path = { nodes: [ada, ben], relationships: [knows] }
    const g = extractGraph(
      rows({ a: 'Node', r: 'Relationship', p: 'Path', l: 'List', m: 'Map' }, [
        ada,
        knows,
        path,
        [ada, [ben]],
        { who: ada },
      ]),
    )!
    expect(g.nodes).toEqual([ada, ben])
    expect(g.edges).toEqual([knows])
    expect(g.labels).toEqual(['Person'])
  })

  test('keeps the first occurrence of an id', () => {
    const later = { ...ada, properties: { name: 'Ada L.' } }
    expect(extractGraph(rows({ a: 'Node' }, [ada], [later]))!.nodes).toEqual([ada])
  })

  // req: graph, view, once, columns
  test('ignores a node-shaped value in a column of another type', () => {
    expect(extractGraph(rows({ doc: 'jsonb' }, [ada]))).toBeNull()
  })

  test('returns null for a page of scalars, and for no rows', () => {
    expect(extractGraph(rows({ name: 'String', c: 'Integer' }, ['Ada', 1]))).toBeNull()
    expect(extractGraph(rows({ a: 'Node' }))).toBeNull()
    expect(extractGraph(rows({ l: 'List', m: 'Map' }, [[1, 'x'], { k: null }]))).toBeNull()
  })

  test('gives a missing end a stub node', () => {
    const g = extractGraph(rows({ r: 'Relationship' }, [knows]))!
    expect(g.nodes).toEqual([
      { id: 'n1', labels: [], properties: {}, stub: true },
      { id: 'n2', labels: [], properties: {}, stub: true },
    ])
    expect(g.edges).toEqual([knows])
    expect(g.labels).toEqual([])
  })

  test('a node that arrives after its edge replaces no stub', () => {
    const g = extractGraph(rows({ r: 'Relationship', b: 'Node' }, [knows, ben]))!
    expect(g.nodes).toEqual([ben, { id: 'n1', labels: [], properties: {}, stub: true }])
  })

  test('sorts the distinct labels', () => {
    const multi = { id: 'n9', labels: ['Person', 'Admin'], properties: {} }
    expect(extractGraph(rows({ a: 'Node' }, [lab], [multi], [ada]))!.labels).toEqual([
      'Admin',
      'Company',
      'Person',
    ])
  })

  test('looks ids up as names, not as object members', () => {
    const odd = {
      id: 'constructor',
      labels: ['__proto__'],
      properties: { __proto__: 1, toString: 'x' },
    }
    const edge = {
      id: 'r9',
      type: 'T',
      start: 'constructor',
      end: 'hasOwnProperty',
      properties: {},
    }
    const g = extractGraph(rows({ a: 'Node', r: 'Relationship' }, [odd, edge]))!
    expect(g.nodes.map((n) => n.id)).toEqual(['constructor', 'hasOwnProperty'])
    expect(g.nodes[1].stub).toBe(true)
    // A node without a `toString` property has none: not Object's own method.
    const bare = { id: 'n8', labels: ['__proto__'], properties: {} }
    const both = extractGraph(rows({ a: 'Node' }, [odd], [bare]))!
    expect(chipTables(both, 'label:__proto__').nodes!.data).toEqual([
      ['__proto__', 'x'],
      ['__proto__', null],
    ])
    expect(caption({ id: 'x', labels: ['L'], properties: {} })).toBe('L')
  })
})

describe('nodeTable', () => {
  test('tables the nodes: their labels, then the union of their properties', () => {
    expect(nodeTable(whole())).toEqual({
      meta: ['labels', 'name', 'age', 'city'].map((name) => ({ name, type: '' })),
      data: [
        ['Person', 'Ada', 34, null],
        ['Person', 'Ben', null, 'Oslo'],
        ['Company', 'Northwind Labs', null, null],
      ],
      ids: ['n1', 'n2', 'n3'],
    })
  })

  test('tables a narrowed graph, and a label or property holding a backtick or a space', () => {
    expect(chipTables(whole(), 'label:Company').nodes!.data).toEqual([
      ['Company', 'Northwind Labs'],
    ])
    const odd = { id: 'n7', labels: ['My `odd` Label', 'B'], properties: { 'a b': 1 } }
    expect(nodeTable(extractGraph(rows({ a: 'Node' }, [odd]))!)).toEqual({
      meta: [
        { name: 'labels', type: '' },
        { name: 'a b', type: '' },
      ],
      data: [['My `odd` Label, B', 1]],
      ids: ['n7'],
    })
  })

  test('leaves out the stand-in for a node the page lacks', () => {
    const g = extractGraph(rows({ r: 'Relationship' }, [knows]))!
    expect(nodeTable(g)).toEqual({ meta: [], data: [], ids: [] })
  })
})

describe('edgeTable', () => {
  test('tables the relationships: type, the two ends by caption, then properties', () => {
    expect(edgeTable(whole())).toEqual({
      meta: ['type', 'from', 'to', 'since'].map((name) => ({ name, type: '' })),
      data: [
        ['KNOWS', 'Ada', 'Ben', 2016],
        ['WORKS_AT', 'Ada', 'Northwind Labs', null],
      ],
      ids: ['r1', 'r2'],
    })
  })

  test('names an end the page lacks by its id, and is empty without relationships', () => {
    const g = extractGraph(rows({ a: 'Node', r: 'Relationship' }, [ada, knows]))!
    expect(edgeTable(g).data).toEqual([['KNOWS', 'Ada', 'n2', 2016]])
    expect(edgeTable({ ...whole(), edges: [] })).toEqual({ meta: [], data: [], ids: [] })
  })
})

describe('caption', () => {
  // req: graph, view, caption, order
  test('captions by name, title, first property, then label', () => {
    expect(caption(ada)).toBe('Ada')
    expect(
      caption({ id: 'x', labels: ['Movie'], properties: { year: 1999, title: 'Atlas' } }),
    ).toBe('Atlas')
    expect(caption({ id: 'x', labels: ['Movie'], properties: { year: 1999 } })).toBe('1999')
    expect(caption({ id: 'x', labels: ['Movie'], properties: {} })).toBe('Movie')
    expect(caption({ id: 'x', labels: [], properties: {}, stub: true })).toBe('')
  })

  // req: graph, view, caption, order
  test('skips a null name', () => {
    expect(caption({ id: 'x', labels: ['P'], properties: { name: null, title: 'T' } })).toBe('T')
  })
})

describe('rowsGraph', () => {
  const page = rows(
    { order_id: 'int8', line_no: 'int4', sku: 'text' },
    [42, 1, 'A-1'],
    [42, 2, 'B-7'],
  )

  test('makes a node of each row, identified by table and key', () => {
    const g = rowsGraph(page, 'order_lines', ['order_id', 'line_no'])!
    expect(g.nodes.map((n) => n.id)).toEqual([
      '["order_lines","42","1"]',
      '["order_lines","42","2"]',
    ])
    expect(g.nodes[0]).toMatchObject({
      labels: ['order_lines'],
      properties: { order_id: 42, line_no: 1, sku: 'A-1' },
    })
    expect(g.edges).toEqual([])
    expect(g.labels).toEqual(['order_lines'])
  })

  test('is null without a key, or when the page lacks a key column', () => {
    expect(rowsGraph(page, 'order_lines', [])).toBeNull()
    expect(rowsGraph(page, 'order_lines', ['id'])).toBeNull()
  })
})

describe('colorLabel', () => {
  const node = (id: string, labels: string[], stub?: true) => ({ id, labels, properties: {}, stub })
  const graph = (...nodes: ReturnType<typeof node>[]) => ({ nodes, edges: [], labels: [] })

  test('skips a label every drawn node shares', () => {
    const color = colorLabel(
      graph(node('a', ['Node', 'account']), node('b', ['Node', 'component'])),
    )
    expect(color(node('a', ['Node', 'account']))).toBe('account')
    expect(color(node('b', ['Node', 'component']))).toBe('component')
  })

  test('falls back to the first label when all a node has is shared', () => {
    const color = colorLabel(graph(node('a', ['Node']), node('b', ['Node', 'component'])))
    expect(color(node('a', ['Node']))).toBe('Node')
    expect(color(node('b', ['Node', 'component']))).toBe('component')
  })

  test('a single label is kept, and stubs do not count', () => {
    const color = colorLabel(graph(node('a', ['QvPerson']), node('s', [], true)))
    expect(color(node('a', ['QvPerson']))).toBe('QvPerson')
  })
})
