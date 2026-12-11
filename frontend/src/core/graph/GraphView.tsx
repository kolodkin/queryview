// A graph drawn with Cytoscape.js, and under it the details of the node or
// relationship last clicked. See docs/user_guide/dashboard.md, "Graph results".

import cytoscape from 'cytoscape'
import { useEffect, useRef, useState } from 'react'

import { cellText, type Cell } from '../results/rows'
import { caption, type Graph, type GraphNode } from './graphData'

// One color per label, by the label's place in the page's sorted list: a
// label keeps its color while Node type narrows the graph.
const PALETTE = [
  '#60a5fa',
  '#f472b6',
  '#34d399',
  '#fbbf24',
  '#a78bfa',
  '#fb923c',
  '#22d3ee',
  '#f87171',
]
const STUB = '#475569'

const STYLE: cytoscape.StylesheetJson = [
  {
    selector: 'node',
    style: {
      'background-color': 'data(color)',
      width: 'data(size)',
      height: 'data(size)',
      label: 'data(label)',
      color: '#e2e8f0',
      'font-size': 11,
      'text-valign': 'bottom',
      'text-margin-y': 4,
      'text-wrap': 'ellipsis',
      'text-max-width': '120px',
    },
  },
  {
    selector: 'edge',
    style: {
      width: 1.5,
      'line-color': '#64748b',
      'target-arrow-color': '#64748b',
      'target-arrow-shape': 'triangle',
      'curve-style': 'bezier',
      label: 'data(label)',
      color: '#94a3b8',
      'font-size': 9,
      'text-rotation': 'autorotate',
      'text-background-color': '#020617',
      'text-background-opacity': 1,
      'text-background-padding': '2px',
    },
  },
  { selector: 'node:selected', style: { 'border-width': 3, 'border-color': '#f8fafc' } },
  {
    selector: 'edge:selected',
    style: { width: 3, 'line-color': '#f8fafc', 'target-arrow-color': '#f8fafc' },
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
            <td className="break-all text-slate-200">{cellText(value)}</td>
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

// A node by its caption; one without (a stand-in for a node the page lacks) by its id.
const called = (node: GraphNode | undefined, id: string) => (node && caption(node)) || id

export function GraphView({ graph }: { graph: Graph }) {
  const box = useRef<HTMLDivElement>(null)
  // Remembered with the graph it was picked in: a new page or a narrowed graph clears it.
  const [picked, setPicked] = useState<{ graph: Graph; id: string } | null>(null)
  const pickedId = picked?.graph === graph ? picked.id : null

  useEffect(() => {
    const el = box.current!
    const cy = cytoscape({
      container: el,
      style: STYLE,
      minZoom: 0.1,
      maxZoom: 4,
      elements: [
        ...graph.nodes.map((n) => ({
          data: {
            id: n.id,
            label: n.stub ? '' : caption(n),
            color: n.stub
              ? STUB
              : PALETTE[Math.max(0, graph.labels.indexOf(n.labels[0])) % PALETTE.length],
            size: n.stub ? 14 : 32,
          },
        })),
        ...graph.edges.map((e) => ({
          data: { id: e.id, source: e.start, target: e.end, label: e.type },
        })),
      ],
    })
    cy.on('tap', (event) => {
      setPicked(event.target === cy ? null : { graph, id: event.target.id() })
    })
    cy.one('layoutstop', () => {
      // Fit, but never blow a small graph up past its natural size.
      cy.fit(undefined, 30)
      if (cy.zoom() > 1) {
        cy.zoom(1)
        cy.center()
      }
      // Where each element was drawn, for browser tests to click through.
      const at: Record<string, { x: number; y: number }> = {}
      cy.nodes().forEach((n) => void (at[n.id()] = n.renderedPosition()))
      cy.edges().forEach((e) => void (at[e.id()] = e.renderedMidpoint()))
      el.dataset.positions = JSON.stringify(at)
    })
    // cose spreads the nodes over the box it is given: one sized to the graph
    // (about 150px a side per node) in the panel's shape, so a few nodes are
    // not flung to its corners and many are not packed into it.
    const scale = Math.sqrt((graph.nodes.length * 150 * 150) / (el.clientWidth * el.clientHeight))
    cy.layout({
      name: 'cose',
      animate: false,
      boundingBox: { x1: 0, y1: 0, w: el.clientWidth * scale, h: el.clientHeight * scale },
    }).run()
    return () => {
      delete el.dataset.positions
      cy.destroy()
    }
  }, [graph])

  const node = graph.nodes.find((n) => n.id === pickedId)
  const edge = graph.edges.find((e) => e.id === pickedId)
  const byId = (id: string) => graph.nodes.find((n) => n.id === id)

  return (
    <>
      <div
        ref={box}
        data-testid="qv-graph"
        data-nodes={graph.nodes.length}
        data-edges={graph.edges.length}
        className="h-96 w-full shrink-0 rounded-xl border border-white/10"
      />
      {(node || edge) && (
        <div
          data-testid="qv-details"
          className="space-y-1 rounded-xl border border-white/10 p-2 text-sm"
        >
          {node && (
            <p className="flex flex-wrap items-center gap-1.5">
              {node.labels.map((l) => (
                <Badge key={l} text={l} />
              ))}
              <span className="font-medium text-slate-100">{called(node, node.id)}</span>
            </p>
          )}
          {edge && (
            <p className="flex flex-wrap items-center gap-1.5">
              <Badge text={edge.type} />
              <span className="font-medium text-slate-100">
                {called(byId(edge.start), edge.start)} → {called(byId(edge.end), edge.end)}
              </span>
            </p>
          )}
          <Properties properties={(node ?? edge)!.properties} />
        </div>
      )}
    </>
  )
}
