// A graph drawn with Cytoscape.js, and the details of the node or relationship
// picked in it. See docs/user_guide/graph.md, "Graph results".

import cytoscape from 'cytoscape'
import { useEffect, useEffectEvent, useRef } from 'react'

import { renderDefaultCell } from '../cells/defaultCell'
import { type Cell } from '../results/rows'
import { called, caption, colorLabel, type Graph } from './graphData'
import { placeNew } from './placeNew'
import { GRAPH_CAP } from './travel'
import { wheelZoom } from './wheelZoom'
import { zoomText } from './zoomText'

// One color per label (colorLabel's), by the label's place in the graph's
// list: a label keeps its color whichever chip is picked. Each is a
// highlight, the color and its shade, the stops of the circle's diagonal gradient.
// Past eight labels the colors repeat; a node with no label is grey, as a stub.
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
const shadesOf = (graph: Graph, label: string) => {
  const i = graph.labels.indexOf(label)
  return i < 0 ? STUB : PALETTE[i % PALETTE.length]
}

const STYLE: cytoscape.StylesheetJson = [
  {
    selector: 'node',
    style: {
      'background-fill': 'linear-gradient',
      'background-gradient-direction': 'to-bottom-right',
      'background-gradient-stop-colors': (n) => n.data('stops'),
      'background-gradient-stop-positions': [0, 55, 100],
      'border-width': 1,
      'border-color': 'data(stops.0)',
      'border-opacity': 0.5,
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
      'line-gradient-stop-colors': (e) => e.data('stops'),
      'line-opacity': 0.65,
      'target-arrow-color': 'data(stops.1)',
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

// A labelled on/off switch; the font size is the caller's.
export function Switch({
  on,
  onChange,
  label,
  title,
  testid,
  disabled = false,
}: {
  on: boolean
  onChange: (on: boolean) => void
  label: string
  title: string
  testid: string
  disabled?: boolean
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      data-testid={testid}
      data-qv-chrome
      title={title}
      disabled={disabled}
      onClick={() => onChange(!on)}
      className="flex items-center gap-2 font-medium text-slate-200 disabled:cursor-not-allowed disabled:opacity-40"
    >
      <span
        className={`relative h-5 w-9 rounded-full border border-white/15 shadow-inner transition-colors ${
          on ? 'bg-[var(--qv-accent)]' : 'bg-white/10'
        }`}
      >
        <span
          className={`absolute top-0.5 left-0.5 h-3.5 w-3.5 rounded-full bg-white shadow transition-transform ${
            on ? 'translate-x-4' : ''
          }`}
        />
      </span>
      {label}
    </button>
  )
}

export function GraphView({
  graph,
  picked,
  onPick,
  legend,
  onLegend,
  walk,
}: {
  graph: Graph
  // Which walk the graph is a step of, by identity: nodes stay in place within one.
  walk: object
  // The id of the picked node or relationship, wherever it was picked.
  picked: string | null
  // Called with null when the background is tapped.
  onPick: (id: string | null) => void
  // Whether the legend is shown.
  legend: boolean
  onLegend: (on: boolean) => void
}) {
  const box = useRef<HTMLDivElement>(null)
  // The buttons and the legend, over the drawing's top right.
  const panel = useRef<HTMLDivElement>(null)
  const drawing = useRef<{
    cy: cytoscape.Core
    // Draws a step of a walk.
    show: (graph: Graph, walk: object) => void
    // Fits the drawing into the box.
    fit: () => void
    // Lays every node out afresh.
    rearrange: () => void
  } | null>(null)
  // Not an effect dependency: a new callback does not rebuild the drawing.
  const pick = useEffectEvent(onPick)

  // One drawing for as long as the graph is on screen: rebuilding it for each
  // graph would blank it for a moment at every click.
  useEffect(() => {
    const el = box.current!
    cytoscape.warnings(false) // it warns of any wheelSensitivity
    const cy = cytoscape({
      container: el,
      style: STYLE,
      minZoom: 0.1,
      maxZoom: 4,
      wheelSensitivity: 0, // the scrollzoom listener below zooms instead
    })
    cytoscape.warnings(true)
    cy.on('scrollzoom', ({ originalEvent, position }) => {
      cy.zoom({ level: cy.zoom() * wheelZoom(originalEvent as WheelEvent), position })
    })
    // Text one size on screen whatever the zoom; data-zoom is for browser tests.
    const sizeText = () => {
      const { node, edge } = zoomText(cy.zoom())
      cy.style([...STYLE, { selector: 'node', style: node }, { selector: 'edge', style: edge }])
      el.dataset.zoom = String(cy.zoom())
    }
    sizeText()
    cy.on('zoom', sizeText)
    cy.on('tap', (event) => {
      pick(event.target === cy ? null : event.target.id())
    })
    // Where each element is drawn, for browser tests to click through.
    const mark = () => {
      const at: Record<string, cytoscape.Position> = {}
      cy.nodes().forEach((n) => void (at[n.id()] = n.renderedPosition()))
      cy.edges().forEach((e) => void (at[e.id()] = e.renderedMidpoint()))
      el.dataset.positions = JSON.stringify(at)
    }
    const panelEdges = () => {
      const { offsetLeft, offsetTop, offsetHeight } = panel.current!
      return { left: offsetLeft, bottom: offsetTop + offsetHeight }
    }
    // Whether a node drawn here would be under the panel, where no click reaches it.
    const covered = ({ x, y }: cytoscape.Position, { left, bottom } = panelEdges()) =>
      x > left - 16 && x < cy.width() && y > 0 && y < bottom + 16
    // The view that fits the shapes into the box's left `width` pixels, below its
    // first `top`, never past natural size. Labels are left out: their size
    // follows the zoom, so counting them would shrink each fit.
    const fitted = (width: number, top: number) => {
      const bb = cy.elements().boundingBox({ includeLabels: false })
      const zoom = Math.max(0.1, Math.min(1, (width - 60) / bb.w, (cy.height() - top - 60) / bb.h))
      const pan = {
        x: (width - zoom * (bb.x1 + bb.x2)) / 2,
        y: (cy.height() + top - zoom * (bb.y1 + bb.y2)) / 2,
      }
      return { zoom, pan }
    }
    // Over the whole box; when the panel would cover something, left of it or
    // below it, whichever draws larger.
    const bestView = () => {
      const whole = fitted(cy.width(), 0)
      const drawn = ({ x, y }: cytoscape.Position) => ({
        x: x * whole.zoom + whole.pan.x,
        y: y * whole.zoom + whole.pan.y,
      })
      const clear =
        !cy
          .nodes()
          .toArray()
          .some((n) => covered(drawn(n.position()))) &&
        !cy
          .edges()
          .toArray()
          .some((e) => covered(drawn(e.midpoint())))
      if (clear) return whole
      const { left, bottom } = panelEdges()
      const [beside, below] = [fitted(left, 0), fitted(cy.width(), bottom)]
      return below.zoom < beside.zoom ? beside : below
    }
    const fit = () => {
      cy.stop(true, true)
      cy.viewport(bestView())
      mark()
    }
    // The same, gliding there: a view that snaps loses your place.
    const glide = () => {
      if (matchMedia('(prefers-reduced-motion: reduce)').matches) return fit()
      delete el.dataset.positions
      cy.animate({ ...bestView(), duration: 300, easing: 'ease-in-out', complete: mark })
    }
    cy.on('layoutstop', fit)
    const rearrange = () => {
      // The nodes are spread over the box the layout is given: one sized to
      // the graph (about 150px a side per node) in the panel's shape, so a few
      // nodes are not flung to its corners and many are not packed into it.
      const count = cy.nodes().length
      const scale = Math.sqrt((count * 150 * 150) / (el.clientWidth * el.clientHeight))
      // cose starts from where the nodes are: from one point, it finds a new arrangement.
      cy.nodes().positions(() => ({ x: 0, y: 0 }))
      cy.layout({
        // cose runs on the page's own thread, and takes seconds past a few hundred nodes.
        name: count > GRAPH_CAP ? 'grid' : 'cose',
        animate: false,
        fit: false,
        boundingBox: { x1: 0, y1: 0, w: el.clientWidth * scale, h: el.clientHeight * scale },
      } as cytoscape.LayoutOptions).run()
    }
    let laidOut = false
    let lastWalk: object | null = null
    let lastPanel = panelEdges()
    const show = (graph: Graph, walk: object) => {
      cy.stop(true, true)
      const kind = colorLabel(graph)
      // Each node's shades, by its id.
      const shades = new Map(
        graph.nodes.map((n) => [n.id, n.stub ? STUB : shadesOf(graph, kind(n))]),
      )
      const elements = [
        ...graph.nodes.map((n) => ({
          data: {
            id: n.id,
            label: n.stub ? '' : caption(n),
            stops: shades.get(n.id)!,
            size: n.stub ? 14 : 32,
          },
        })),
        ...graph.edges.map((e) => ({
          data: {
            id: e.id,
            source: e.start,
            target: e.end,
            label: e.type,
            stops: [e.start, e.end].map((id) => shades.get(id)![1]),
          },
        })),
      ]
      const ids = new Set(elements.map((e) => e.data.id))
      const kept = new Map<string, cytoscape.Position>()
      cy.batch(() => {
        cy.elements()
          .filter((e) => !ids.has(e.id()))
          .remove()
        cy.nodes().forEach((n) => void kept.set(n.id(), { ...n.position() }))
        for (const e of elements) {
          const old = cy.getElementById(e.data.id)
          if (old.nonempty()) old.data(e.data)
          else cy.add(e)
        }
      })
      const sameWalk = walk === lastWalk
      lastWalk = walk
      const [panelWas, panelNow] = [lastPanel, (lastPanel = panelEdges())]
      if (!laidOut) return
      if (!sameWalk || !kept.size || graph.nodes.length > GRAPH_CAP) {
        laidOut = el.clientWidth > 0
        if (laidOut) rearrange()
        return
      }
      const at = placeNew(graph, kept)
      cy.nodes().positions((n) => at.get(n.id())!)
      // The view stays too, unless what came in falls outside it or the legend
      // grew over a node.
      const fine = (n: cytoscape.NodeSingular) => {
        const p = n.renderedPosition()
        if (kept.has(n.id())) return !covered(p, panelNow) || covered(p, panelWas)
        const inBox = p.x > 30 && p.x < cy.width() - 30 && p.y > 30 && p.y < cy.height() - 30
        return inBox && !covered(p, panelNow)
      }
      if (cy.nodes().toArray().every(fine)) mark()
      else glide()
    }
    drawing.current = { cy, show, fit, rearrange }
    // Laid out once the box has a size (a hidden one has none, and cose throws
    // on it), and fitted again whenever that size changes.
    const sized = new ResizeObserver(() => {
      if (!el.clientWidth || !el.clientHeight) return
      cy.resize()
      if (laidOut) return fit()
      laidOut = true
      rearrange()
    })
    sized.observe(el)
    return () => {
      sized.disconnect()
      delete el.dataset.positions
      delete el.dataset.zoom
      drawing.current = null
      cy.destroy()
    }
  }, [])

  const show = useEffectEvent((g: Graph) => drawing.current!.show(g, walk))
  useEffect(() => show(graph), [graph])

  // Outline what is picked, also when it was picked in the table.
  useEffect(() => {
    const { cy } = drawing.current!
    cy.elements().unselect()
    if (picked) cy.getElementById(picked).select()
  }, [graph, picked])

  const used = new Set(graph.nodes.filter((n) => !n.stub).map(colorLabel(graph)))
  const kinds = graph.labels.filter((l) => used.has(l))
  return (
    <div
      className="relative w-full shrink-0"
      // Unless the graph has focus, the wheel never reaches Cytoscape and scrolls the page.
      onWheelCapture={(e) => {
        if (!box.current!.matches(':focus')) e.stopPropagation()
      }}
    >
      <div
        ref={box}
        tabIndex={-1}
        // Cytoscape cancels the browser's own focus on a press.
        onMouseDown={(e) => e.currentTarget.focus({ preventScroll: true })}
        data-testid="qv-graph"
        data-nodes={graph.nodes.length}
        data-edges={graph.edges.length}
        data-picked={picked ?? undefined}
        className="h-96 w-full rounded-xl border border-white/10 qv-graph-backdrop focus:border-[var(--qv-accent)] focus:outline-none"
      />
      <div
        ref={panel}
        className="pointer-events-none absolute top-2 right-2 flex max-w-[40%] flex-col items-end gap-1 text-xs *:pointer-events-auto"
      >
        <div data-qv-chrome className="flex gap-1">
          <button
            type="button"
            data-testid="qv-graph-rearrange"
            title="Lay out every node afresh"
            onClick={() => drawing.current?.rearrange()}
            className="glass-btn px-2 py-0.5"
          >
            Rearrange
          </button>
          <button
            type="button"
            data-testid="qv-graph-fit"
            title="Fit the drawing into view"
            onClick={() => drawing.current?.fit()}
            className="glass-btn px-2 py-0.5"
          >
            Fit
          </button>
        </div>
        {kinds.length > 0 && (
          <>
            <Switch
              on={legend}
              onChange={onLegend}
              label="Legend"
              title="Show the label of each color"
              testid="qv-legend-toggle"
            />
            {legend && (
              <ul
                data-testid="qv-graph-legend"
                className="max-h-72 max-w-full overflow-y-auto rounded-lg bg-slate-950/60 px-2 py-1 text-slate-200"
              >
                {kinds.map((l) => (
                  <li key={l} className="flex items-center gap-1.5">
                    <span
                      className="h-2.5 w-2.5 shrink-0 rounded-full"
                      style={{ background: shadesOf(graph, l)[1] }}
                    />
                    <span className="truncate" title={l}>
                      {l}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </div>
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
