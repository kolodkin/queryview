// A graph drawn with Cytoscape.js, and the details of the node or relationship
// picked in it. See docs/user_guide/graph.md, "Graph results".

import cytoscape from 'cytoscape'
import { useEffect, useEffectEvent, useRef } from 'react'

import { renderDefaultCell } from '../cells/defaultCell'
import { type Cell } from '../results/rows'
import { called, caption, colorLabel, type Graph, type GraphNode } from './graphData'
import { GRAPH_CAP } from './travel'
import { zoomText } from './zoomText'

// One color per label (colorLabel's), by the label's place in the page's
// sorted list: a label keeps its color whichever chip is picked. Each is a
// highlight, the color and its shade, the stops of the circle's gradient.
const PALETTE = [
  ['#bfdbfe', '#60a5fa', '#2563eb'],
  ['#fbcfe8', '#f472b6', '#db2777'],
  ['#a7f3d0', '#34d399', '#059669'],
  ['#fde68a', '#fbbf24', '#d97706'],
  ['#ddd6fe', '#a78bfa', '#7c3aed'],
  ['#fed7aa', '#fb923c', '#ea580c'],
  ['#a5f3fc', '#22d3ee', '#0891b2'],
  ['#fecaca', '#f87171', '#dc2626'],
]
const STUB = ['#94a3b8', '#475569', '#1e293b']

// Cytoscape reads a list out of the data, which its types leave out.
const STOPS = 'data(stops)' as never

const STYLE: cytoscape.StylesheetJson = [
  {
    selector: 'node',
    style: {
      'background-fill': 'radial-gradient',
      'background-gradient-stop-colors': STOPS,
      'background-gradient-stop-positions': [0, 55, 100],
      'border-width': 1,
      'border-color': 'data(light)',
      'border-opacity': 0.5,
      // A soft glow of the node's own color.
      'underlay-color': 'data(color)',
      'underlay-opacity': 0.18,
      'underlay-padding': 7,
      'underlay-shape': 'ellipse',
      width: 'data(size)',
      height: 'data(size)',
      label: 'data(label)',
      color: '#e2e8f0',
      'text-valign': 'bottom',
      'text-wrap': 'ellipsis',
    },
  },
  {
    selector: 'edge',
    style: {
      width: 1.5,
      // Fades from the color of one end to that of the other.
      'line-fill': 'linear-gradient',
      'line-gradient-stop-colors': STOPS,
      'line-opacity': 0.65,
      'target-arrow-color': 'data(color)',
      'target-arrow-shape': 'triangle',
      'curve-style': 'bezier',
      label: 'data(label)',
      color: '#94a3b8',
      'text-rotation': 'autorotate',
      'text-background-color': '#020617',
    },
  },
  {
    selector: 'node:selected',
    style: {
      'border-width': 3,
      'border-color': '#f8fafc',
      'border-opacity': 1,
      'underlay-opacity': 0.4,
    },
  },
  {
    selector: 'edge:selected',
    style: {
      width: 3,
      'line-fill': 'solid',
      'line-color': '#f8fafc',
      'line-opacity': 1,
      'target-arrow-color': '#f8fafc',
    },
  },
]

function Properties({ properties }: { properties: Record<string, Cell> }) {
  const entries = Object.entries(properties)
  if (!entries.length) return <p className="text-slate-400">No properties</p>
  return (
    <table className="font-mono text-xs">
      <tbody>
        {entries.map(([key, value]) => (
          <tr key={key}>
            <th className="pr-4 text-left align-top font-normal text-slate-400">{key}</th>
            <td className="break-all text-slate-200">{renderDefaultCell(key, value, null)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

const Badge = ({ text }: { text: string }) => (
  <span className="rounded bg-white/10 px-1.5 py-0.5 text-xs font-medium text-slate-100">
    {text}
  </span>
)

export function GraphView({
  graph,
  picked,
  onPick,
}: {
  graph: Graph
  // The id of the picked node or relationship, wherever it was picked.
  picked: string | null
  // Called with null when the background is tapped.
  onPick: (id: string | null) => void
}) {
  const box = useRef<HTMLDivElement>(null)
  const drawing = useRef<cytoscape.Core | null>(null)
  // Fits the drawing into the box; set once the drawing exists.
  const fit = useRef<() => void>(() => {})
  // Not an effect dependency: a new callback does not rebuild the drawing.
  const pick = useEffectEvent(onPick)

  useEffect(() => {
    const el = box.current!
    const kind = colorLabel(graph)
    const shades = (n: GraphNode) =>
      n.stub ? STUB : PALETTE[Math.max(0, graph.labels.indexOf(kind(n))) % PALETTE.length]
    const byId = new Map(graph.nodes.map((n) => [n.id, n]))
    const cy = (drawing.current = cytoscape({
      container: el,
      style: STYLE,
      minZoom: 0.1,
      maxZoom: 4,
      elements: [
        ...graph.nodes.map((n) => {
          const [light, color] = shades(n)
          return {
            data: {
              id: n.id,
              label: n.stub ? '' : caption(n),
              light,
              color,
              stops: shades(n).join(' '),
              size: n.stub ? 14 : 32,
            },
          }
        }),
        ...graph.edges.map((e) => {
          const [from, to] = [e.start, e.end].map((id) => shades(byId.get(id)!)[1])
          return {
            data: {
              id: e.id,
              source: e.start,
              target: e.end,
              label: e.type,
              color: to,
              stops: `${from} ${to}`,
            },
          }
        }),
      ],
    }))
    // Text one size on screen whatever the zoom; data-zoom is for browser tests.
    const sizeText = () => {
      const s = zoomText(cy.zoom())
      cy.style().selector('node').style(s.node).selector('edge').style(s.edge).update()
      el.dataset.zoom = String(cy.zoom())
    }
    sizeText()
    cy.on('zoom', sizeText)
    cy.on('tap', (event) => {
      pick(event.target === cy ? null : event.target.id())
    })
    const place = () => {
      // Fit the shapes, never past natural size. Labels are left out: their
      // size follows the zoom, so counting them would shrink each fit.
      const bb = cy.elements().boundingBox({ includeLabels: false })
      const zoom = Math.max(0.1, Math.min(1, (cy.width() - 60) / bb.w, (cy.height() - 60) / bb.h))
      const pan = {
        x: (cy.width() - zoom * (bb.x1 + bb.x2)) / 2,
        y: (cy.height() - zoom * (bb.y1 + bb.y2)) / 2,
      }
      cy.viewport({ zoom, pan })
      // Where each element was drawn, for browser tests to click through.
      const at: Record<string, { x: number; y: number }> = {}
      cy.nodes().forEach((n) => void (at[n.id()] = n.renderedPosition()))
      cy.edges().forEach((e) => void (at[e.id()] = e.renderedMidpoint()))
      el.dataset.positions = JSON.stringify(at)
    }
    fit.current = place
    cy.one('layoutstop', place)
    let laidOut = false
    // Laid out once the box has a size (a hidden one has none, and cose throws
    // on it), and fitted again whenever that size changes.
    const sized = new ResizeObserver(() => {
      const area = el.clientWidth * el.clientHeight
      if (!area) return
      cy.resize()
      if (laidOut) return place()
      laidOut = true
      // The nodes are spread over the box the layout is given: one sized to
      // the graph (about 150px a side per node) in the panel's shape, so a few
      // nodes are not flung to its corners and many are not packed into it.
      const scale = Math.sqrt((graph.nodes.length * 150 * 150) / area)
      cy.layout({
        // cose runs on the page's own thread, and takes seconds past a few hundred nodes.
        name: graph.nodes.length > GRAPH_CAP ? 'grid' : 'cose',
        animate: false,
        boundingBox: { x1: 0, y1: 0, w: el.clientWidth * scale, h: el.clientHeight * scale },
      } as cytoscape.LayoutOptions).run()
    })
    sized.observe(el)
    return () => {
      sized.disconnect()
      delete el.dataset.positions
      delete el.dataset.zoom
      fit.current = () => {}
      cy.destroy()
    }
  }, [graph])

  // Outline what is picked, also when it was picked in the table.
  useEffect(() => {
    const cy = drawing.current!
    cy.elements().unselect()
    if (picked) cy.getElementById(picked).select()
  }, [graph, picked])

  return (
    <div className="relative w-full shrink-0">
      <div
        ref={box}
        data-testid="qv-graph"
        data-nodes={graph.nodes.length}
        data-edges={graph.edges.length}
        data-picked={picked ?? undefined}
        className="h-96 w-full rounded-xl border border-white/10 bg-[radial-gradient(ellipse_at_center,rgb(148_163_184/0.1),transparent_75%)]"
      />
      <button
        type="button"
        data-testid="qv-graph-fit"
        title="Fit the drawing into view"
        onClick={() => fit.current()}
        className="glass-btn absolute top-2 right-2 px-2 py-0.5 text-xs"
      >
        Fit
      </button>
    </div>
  )
}

// The labels (or type and two ends) and properties of the node or relationship `id`.
export function GraphDetails({ graph, id }: { graph: Graph; id: string }) {
  const node = graph.nodes.find((n) => n.id === id)
  const edge = graph.edges.find((e) => e.id === id)
  if (!node && !edge) return null
  return (
    <div
      data-testid="qv-details"
      className="shrink-0 space-y-1 rounded-xl border border-white/10 p-2 text-sm"
    >
      {node && (
        <p className="flex flex-wrap items-center gap-1.5">
          {node.labels.map((l) => (
            <Badge key={l} text={l} />
          ))}
          <span className="font-medium text-slate-100">{called(graph, node.id)}</span>
        </p>
      )}
      {edge && (
        <p className="flex flex-wrap items-center gap-1.5">
          <Badge text={edge.type} />
          <span className="font-medium text-slate-100">
            {called(graph, edge.start)} → {called(graph, edge.end)}
          </span>
        </p>
      )}
      <Properties properties={(node ?? edge)!.properties} />
    </div>
  )
}
