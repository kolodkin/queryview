// Places the nodes that came into a drawing, around the ones already drawn,
// which do not move. Each goes to a free spot on the nearest ring around a placed
// node it is linked to, the spot closest to the middle of the drawing, so a long
// walk stays compact; one linked to nothing placed goes to the right of it all.
// Not Cytoscape's cose: it packs new nodes onto locked ones.
import type { Graph } from './graphData'

export type Spot = { x: number; y: number }

// The least distance between a new node and any other, in graph pixels: room
// for a node (32) and its caption.
export const GAP = 110

// Every node's position; `drawn` holds at least one.
export function placeNew(graph: Graph, drawn: ReadonlyMap<string, Spot>): Map<string, Spot> {
  const at = new Map(drawn)
  const links = new Map<string, string[]>(graph.nodes.map((n) => [n.id, []]))
  for (const e of graph.edges) {
    links.get(e.start)!.push(e.end)
    links.get(e.end)!.push(e.start)
  }
  const xs = [...drawn.values()].map((p) => p.x)
  const ys = [...drawn.values()].map((p) => p.y)
  const middle = (v: number[]) => (Math.min(...v) + Math.max(...v)) / 2
  const [midX, midY] = [middle(xs), middle(ys)]
  // The ring each node is filling: a full one never frees up.
  const rings = new Map<string, number>()
  const beside = (id: string, from: Spot): Spot => {
    const placed = [...at.values()]
    for (let ring = rings.get(id) ?? 1; ; ring++) {
      rings.set(id, ring)
      const spots = Array.from({ length: 12 * ring }, (_, i) => {
        const [r, a] = [GAP * (ring + 0.2), (i * Math.PI) / (6 * ring)]
        return { x: from.x + r * Math.cos(a), y: from.y + r * Math.sin(a) }
      }).filter((s) => placed.every((p) => (p.x - s.x) ** 2 + (p.y - s.y) ** 2 >= GAP * GAP))
      const off = (s: Spot) => Math.hypot(s.x - midX, s.y - midY)
      if (spots.length) return spots.reduce((a, b) => (off(b) < off(a) ? b : a))
    }
  }
  const todo = graph.nodes.map((n) => n.id).filter((id) => !at.has(id))
  while (todo.length) {
    const linked = todo.findIndex((id) => links.get(id)!.some((l) => at.has(l)))
    const [id] = todo.splice(Math.max(linked, 0), 1)
    const near = links.get(id)!.find((l) => at.has(l))
    at.set(
      id,
      near ? beside(near, at.get(near)!) : beside('', { x: Math.max(...xs) + GAP, y: midY }),
    )
  }
  return at
}
