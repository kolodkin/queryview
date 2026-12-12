// What part of a large graph page is shown: the chips, what the graph draws and
// what the table lists. See docs/user_guide/graph.md, "Travelling the graph".
import { edgeTable, nodeTable, type ElementTable, type Graph, type GraphNode } from './graphData'

// The most nodes drawn before clicks add more; past it the layout is rows.
export const GRAPH_CAP = 300

// key: 'all', 'label:<name>' or 'type:<name>'.
export type Chip = { key: string; name: string; count: number }

type Travel = {
  drawn: Graph
  core: { shown: number; total: number }
  neighbours: { shown: number; total: number }
}

const real = (graph: Graph) => graph.nodes.filter((n) => !n.stub)

export function chips(graph: Graph): Chip[] {
  const count = (keys: string[]) => {
    const seen = new Map<string, number>()
    for (const k of keys) seen.set(k, (seen.get(k) ?? 0) + 1)
    return seen
  }
  const nodes = real(graph)
  const labels = count(nodes.flatMap((n) => n.labels))
  const types = count(graph.edges.map((e) => e.type))
  return [
    { key: 'all', name: 'All', count: nodes.length + graph.edges.length },
    ...[...labels].map(([name, n]) => ({ key: `label:${name}`, name, count: n })),
    ...[...types].map(([name, n]) => ({ key: `type:${name}`, name, count: n })),
  ]
}

export function openingChip(graph: Graph, cap = GRAPH_CAP): string {
  if (graph.nodes.length <= cap) return 'all' // stubs are drawn too
  const all = chips(graph)
  return (all.find((c) => c.key.startsWith('label:')) ?? all[1] ?? all[0]).key
}

// The chip's own nodes, in page order.
function coreOf(graph: Graph, chip: string): GraphNode[] {
  if (chip.startsWith('label:')) {
    const label = chip.slice('label:'.length)
    return real(graph).filter((n) => n.labels.includes(label))
  }
  if (chip.startsWith('type:')) {
    const type = chip.slice('type:'.length)
    const ends = new Set(
      graph.edges.filter((e) => e.type === type).flatMap((e) => [e.start, e.end]),
    )
    return graph.nodes.filter((n) => ends.has(n.id))
  }
  return graph.nodes // All draws stubs too: a page of relationships has nothing else
}

export function travel(
  graph: Graph,
  chip: string,
  expanded: ReadonlySet<string>,
  cap = GRAPH_CAP,
  picked: string | null = null,
): Travel {
  const core = coreOf(graph, chip)
  const shownCore = core.slice(0, cap)
  const drawn = new Set(shownCore.map((n) => n.id))
  const linked = new Map<string, Set<string>>()
  const link = (a: string, b: string) => {
    if (!linked.has(a)) linked.set(a, new Set())
    linked.get(a)!.add(b)
  }
  for (const e of graph.edges) {
    link(e.start, e.end)
    link(e.end, e.start)
  }
  // Neighbours fill the room left, the most linked to the chip's nodes first.
  let total = 0
  if (core.length <= cap) {
    const order = new Map(graph.nodes.map((n, i) => [n.id, i]))
    const score = new Map<string, number>()
    for (const id of drawn)
      for (const other of linked.get(id) ?? [])
        if (!drawn.has(other)) score.set(other, (score.get(other) ?? 0) + 1)
    total = score.size
    const best = [...score.keys()].sort(
      (a, b) => score.get(b)! - score.get(a)! || order.get(a)! - order.get(b)!,
    )
    best.slice(0, cap - drawn.size).forEach((id) => drawn.add(id))
  }
  // A clicked node brings its own neighbours in, past the cap.
  // A clicked node stays drawn even when the chip's first nodes leave it out.
  const byId = new Map(graph.nodes.map((n) => [n.id, n]))
  const clicked = [...expanded].filter((id) => byId.has(id) && !byId.get(id)!.stub)
  clicked.forEach((id) => drawn.add(id))
  for (const id of clicked) for (const other of linked.get(id) ?? []) drawn.add(other)
  // What is picked in the table is drawn too: a node, or a relationship's two ends.
  const edge = graph.edges.find((e) => e.id === picked)
  if (edge) [edge.start, edge.end].forEach((id) => drawn.add(id))
  else if (picked && byId.has(picked)) drawn.add(picked)
  return {
    drawn: {
      nodes: graph.nodes.filter((n) => drawn.has(n.id)),
      edges: graph.edges.filter((e) => drawn.has(e.start) && drawn.has(e.end)),
      labels: graph.labels,
    },
    core: { shown: shownCore.length, total: core.length },
    neighbours: {
      shown: drawn.size - shownCore.length,
      total: Math.max(total, drawn.size - shownCore.length),
    },
  }
}

// The table of a chip: a label's nodes, a type's relationships, or both for All.
export function chipTables(
  graph: Graph,
  chip: string,
): { nodes: ElementTable | null; edges: ElementTable | null } {
  if (chip.startsWith('label:'))
    return { nodes: nodeTable({ ...graph, nodes: coreOf(graph, chip) }), edges: null }
  if (chip.startsWith('type:')) {
    const type = chip.slice('type:'.length)
    return {
      nodes: null,
      edges: edgeTable({ ...graph, edges: graph.edges.filter((e) => e.type === type) }),
    }
  }
  return { nodes: nodeTable(graph), edges: edgeTable(graph) }
}

export function travelNote(chip: Chip, t: Travel): string {
  const what =
    t.core.shown < t.core.total
      ? `${chip.name} ${t.core.shown.toLocaleString()} of ${t.core.total.toLocaleString()} nodes`
      : `${chip.name} ${chip.count.toLocaleString()}`
  const { shown, total } = t.neighbours
  return total
    ? `${what} · neighbours ${shown.toLocaleString()} of ${total.toLocaleString()}`
    : what
}
