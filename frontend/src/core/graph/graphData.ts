// A result page read as a graph. The Neo4j driver returns a node, relationship
// or path as a plain object (docs/specs/neo4j.md); these find them in
// the rows, so the select view can draw them and table them. rowsGraph reads a
// SQL table's page as nodes instead.
import { cellText, type Cell, type QueryRows } from '../results/rows'

type Props = { [key: string]: Cell }
export type GraphNode = { id: string; labels: string[]; properties: Props; stub?: true }
export type GraphEdge = { id: string; type: string; start: string; end: string; properties: Props }
// labels: the distinct labels of the nodes, sorted.
export type Graph = { nodes: GraphNode[]; edges: GraphEdge[]; labels: string[] }

// The column types the Neo4j driver gives a value that can hold a node.
// Looking nowhere else keeps a SQL JSON column from ever reading as a graph.
const GRAPH_TYPES = new Set(['Node', 'Relationship', 'Path', 'List', 'Map'])

const isObject = (v: unknown): v is Props =>
  typeof v === 'object' && v !== null && !Array.isArray(v)
const isNode = (v: Props): boolean =>
  typeof v.id === 'string' && Array.isArray(v.labels) && isObject(v.properties)
const isEdge = (v: Props): boolean =>
  [v.id, v.type, v.start, v.end].every((x) => typeof x === 'string') && isObject(v.properties)

function toGraph(nodes: GraphNode[], edges: GraphEdge[]): Graph {
  return { nodes, edges, labels: [...new Set(nodes.flatMap((n) => n.labels))].sort() }
}

// The id the server gives the same row (docs/specs/explorer.md, "Rows as a
// graph"): its table and the values of its key columns, `at`.
const rowId = (table: string, at: number[], row: Cell[]) =>
  JSON.stringify([table, ...at.map((i) => String(row[i]))])

// null when the page holds no node and no relationship. Each id is kept once,
// as first seen. A relationship whose end is not in the page gets a stub node
// there, so it can still be drawn.
export function extractGraph(rows: QueryRows): Graph | null {
  const nodes = new Map<string, GraphNode>()
  const edges = new Map<string, GraphEdge>()
  const visit = (v: Cell): void => {
    if (Array.isArray(v)) v.forEach(visit)
    else if (!isObject(v)) return
    else if (isNode(v)) {
      if (!nodes.has(v.id as string)) nodes.set(v.id as string, v as GraphNode)
    } else if (isEdge(v)) {
      if (!edges.has(v.id as string)) edges.set(v.id as string, v as GraphEdge)
    } else Object.values(v).forEach(visit) // a path's nodes and relationships, or a map's values
  }
  rows.meta.forEach((column, i) => {
    if (GRAPH_TYPES.has(column.type)) for (const row of rows.data) visit(row[i])
  })
  if (nodes.size === 0 && edges.size === 0) return null
  for (const edge of edges.values()) {
    for (const id of [edge.start, edge.end]) {
      if (!nodes.has(id)) nodes.set(id, { id, labels: [], properties: {}, stub: true })
    }
  }
  return toGraph([...nodes.values()], [...edges.values()])
}

// A SQL table's page as nodes, one per row in row order: the table is the label,
// the columns the properties. null without a key, or when the page lacks a key column.
export function rowsGraph(rows: QueryRows, table: string, key: string[]): Graph | null {
  const at = key.map((k) => rows.meta.findIndex((c) => c.name === k))
  if (!key.length || at.includes(-1)) return null
  return {
    nodes: rows.data.map((row) => ({
      id: rowId(table, at, row),
      labels: [table],
      properties: Object.fromEntries(rows.meta.map((c, i) => [c.name, row[i]])),
    })),
    edges: [],
    labels: [table],
  }
}

// How a SQL script's rows read as a graph, as the server says it
// (docs/specs/scripts.md, "A result as a graph"). Numbers are column positions;
// a link's start and end are positions in `nodes`.
export type GraphPlan = {
  nodes: { table: string; key: number[]; columns: [string, number][] }[]
  links: { type: string; start: number; end: number; on: [number, number][] }[]
}

// The plan applied to the rows: a node where a row holds the whole key, a link
// where it holds both ends and their values match. null when nothing is drawn.
export function planGraph(rows: QueryRows, plan: GraphPlan): Graph | null {
  const nodes = new Map<string, GraphNode>()
  const edges = new Map<string, GraphEdge>()
  for (const row of rows.data) {
    const ids = plan.nodes.map(({ table, key, columns }) => {
      if (key.some((i) => row[i] === null)) return null // an outer join's empty side
      const id = rowId(table, key, row)
      const properties = Object.fromEntries(columns.map(([name, i]) => [name, row[i]]))
      // Two uses of a table may each select other columns of the same row.
      const seen = nodes.get(id)
      if (seen) Object.assign(seen.properties, properties)
      else nodes.set(id, { id, labels: [table], properties })
      return id
    })
    for (const { type, start: a, end: b, on } of plan.links) {
      const [start, end] = [ids[a], ids[b]]
      const linked = on.every(([i, j]) => row[i] !== null && String(row[i]) === String(row[j]))
      if (!start || !end || !linked) continue
      const id = `[${JSON.stringify(type)},${start},${end}]`
      edges.set(id, { id, type, start, end, properties: {} })
    }
  }
  if (!nodes.size) return null
  return toGraph([...nodes.values()], [...edges.values()])
}

// A table of a graph's elements; ids[i] is the element row i shows.
export type ElementTable = QueryRows & { ids: string[] }

// `lead` columns, then one column per property any element has (in
// first-seen order), null where an element lacks it.
function elementTable<T extends { id: string; properties: Props }>(
  elements: T[],
  lead: Record<string, (element: T) => Cell>,
): ElementTable {
  if (!elements.length) return { meta: [], data: [], ids: [] }
  const names = [...new Set(elements.flatMap((e) => Object.keys(e.properties)))]
  return {
    meta: [...Object.keys(lead), ...names].map((name) => ({ name, type: '' })),
    data: elements.map((e) => [
      ...Object.values(lead).map((cell) => cell(e)),
      // hasOwn: a property may be called `toString`.
      ...names.map((name) => (Object.hasOwn(e.properties, name) ? e.properties[name] : null)),
    ]),
    ids: elements.map((e) => e.id),
  }
}

// One row per node the page holds: its labels, then its properties.
export const nodeTable = (graph: Graph): ElementTable =>
  elementTable(
    graph.nodes.filter((n) => !n.stub),
    { labels: (n) => n.labels.join(', ') },
  )

// One row per relationship: its type, its two ends, then its properties.
export function edgeTable(graph: Graph): ElementTable {
  const byId = new Map(graph.nodes.map((n) => [n.id, n]))
  const end = (id: string) => {
    const node = byId.get(id)
    return (node && caption(node)) || id
  }
  return elementTable(graph.edges, {
    type: (e) => e.type,
    from: (e) => end(e.start),
    to: (e) => end(e.end),
  })
}

// A node by its caption; one without (a stand-in for a node the page lacks) by its id.
export function called(graph: Graph, id: string): string {
  const node = graph.nodes.find((n) => n.id === id)
  return (node && caption(node)) || id
}

// What a node is called in the drawing: its name, else its title, else its
// first property, else its first label.
export function caption(node: GraphNode): string {
  const own = (key: string) => (Object.hasOwn(node.properties, key) ? node.properties[key] : null)
  const value =
    own('name') ?? own('title') ?? Object.values(node.properties).find((v) => v !== null)
  return value != null ? cellText(value) : (node.labels[0] ?? '')
}

// The label a node is colored by: its first label that not every drawn node
// has (Neo4j graphs often give every node a common `Node` label), else its first.
export function colorLabel(graph: Graph): (node: GraphNode) => string {
  const drawn = graph.nodes.filter((n) => !n.stub)
  const shared = new Set(drawn[0]?.labels.filter((l) => drawn.every((n) => n.labels.includes(l))))
  return (node) => node.labels.find((l) => !shared.has(l)) ?? node.labels[0] ?? ''
}
