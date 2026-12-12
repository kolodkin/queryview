// A page's nodes and relationships drawn as a graph, listed as a table, or the
// two side by side, with one pick shared by both. The select view widget, the
// Explorer and the Scripts page all show a graph result this way. See
// docs/user_guide/graph.md, "Graph results".

import { useCallback, useMemo, useState, type ReactNode } from 'react'

import { renderDefaultCell } from '../cells/defaultCell'
import { ResultsTable } from '../results/ResultsTable'
import { columnNames, type QueryRows } from '../results/rows'
import { GraphDetails, GraphView } from './GraphView'
import { extractGraph, type ElementTable, type Graph } from './graphData'
import { chips, chipTables, GRAPH_CAP, openingChip, travel, travelNote, type Chip } from './travel'

type GraphMode = 'graph' | 'table' | 'both'

const sameElements = (a: Graph, b: Graph) =>
  a.labels === b.labels &&
  a.nodes.length === b.nodes.length &&
  a.edges.length === b.edges.length &&
  a.nodes.every((n, i) => n === b.nodes[i]) &&
  a.edges.every((e, i) => e === b.edges[i])

const LABELS: Record<string, string> = {
  graph: 'Graph',
  table: 'Table',
  both: 'Side by side',
  rows: 'Rows',
}

// One button per view, joined into a single bar.
export function ViewButtons<V extends string>({
  views,
  view,
  onChange,
}: {
  views: readonly V[]
  view: V
  onChange: (view: V) => void
}) {
  return (
    <span className="flex">
      {views.map((v, i) => (
        <button
          key={v}
          type="button"
          aria-pressed={view === v}
          onClick={() => onChange(v)}
          data-testid={`qv-view-${v}`}
          className={`px-3 py-1 text-sm font-medium ${
            view === v ? 'glass-btn-primary' : 'glass-btn'
          } ${i > 0 ? 'rounded-l-none' : ''} ${i < views.length - 1 ? 'rounded-r-none' : ''}`}
        >
          {LABELS[v] ?? v}
        </button>
      ))}
    </span>
  )
}

// A table of nodes or of relationships, a row of which can be picked.
function ElementRows({
  table,
  testid,
  picked,
  onPick,
  dimmed,
}: {
  table: ElementTable | null
  testid: string
  picked: string | null
  onPick: (id: string) => void
  dimmed: boolean
}) {
  if (!table?.ids.length) return null
  return (
    <ResultsTable
      columns={columnNames(table)}
      rows={table.data}
      shownIdx={table.meta.map((_, i) => i)}
      testid={testid}
      dimmed={dimmed}
      selectedRow={picked === null ? -1 : table.ids.indexOf(picked)}
      onRowClick={(i) => onPick(table.ids[i])}
      renderCell={(col, value) => renderDefaultCell(col, value, null)}
    />
  )
}

// Remembered with the graph they belong to: a new page forgets them.
type Picked = { graph: Graph; id: string }
type Expanded = { graph: Graph; ids: ReadonlySet<string> }
const NONE: ReadonlySet<string> = new Set()

// One chip per type on the page; the picked one decides what both panes show.
function Chips({
  chips,
  chip,
  onChange,
}: {
  chips: Chip[]
  chip: string
  onChange: (key: string) => void
}) {
  return (
    <div data-testid="qv-chips" data-qv-chrome className="flex flex-wrap gap-1">
      {chips.map((c) => (
        <button
          key={c.key}
          type="button"
          aria-pressed={c.key === chip}
          onClick={() => onChange(c.key)}
          data-testid={`qv-chip-${c.key === 'all' ? 'all' : c.key.replace(':', '-')}`}
          className={`glass-toggle px-3 py-1 text-xs ${c.key === chip ? 'is-active' : ''}`}
        >
          {c.name} {c.count.toLocaleString()}
        </button>
      ))}
    </div>
  )
}

export function GraphResult({
  graph,
  view,
  dimmed,
}: {
  graph: Graph
  view: GraphMode
  dimmed: boolean
}) {
  const [picked, setPicked] = useState<Picked | null>(null)
  const [chosen, setChosen] = useState<string | null>(null)
  const [expanded, setExpanded] = useState<Expanded | null>(null)
  const pickedId = picked && picked.graph === graph ? picked.id : null
  const clicked = expanded && expanded.graph === graph ? expanded.ids : NONE

  const [all, opening] = useMemo(() => [chips(graph), openingChip(graph)], [graph])
  // The chip picked lasts across pages; one the page lacks gives way to the opening chip.
  const chip = all.find((c) => c.key === chosen) ?? all.find((c) => c.key === opening)!
  const shown = useMemo(
    () => travel(graph, chip.key, clicked, GRAPH_CAP, pickedId),
    [graph, chip.key, clicked, pickedId],
  )
  // A click that brings in nothing new keeps the drawing, and where its nodes were laid out.
  const [drawn, setDrawn] = useState(shown.drawn)
  if (drawn !== shown.drawn && !sameElements(drawn, shown.drawn)) setDrawn(shown.drawn)
  // The tables are built only when shown.
  const tables = useMemo(
    () => (view === 'graph' ? null : chipTables(graph, chip.key)),
    [graph, chip.key, view],
  )

  const pickRow = useCallback((id: string | null) => setPicked(id ? { graph, id } : null), [graph])
  // A click in the graph travels: the node's neighbours come in, and the
  // table moves to its first label.
  const pickDrawn = useCallback(
    (id: string | null) => {
      setPicked(id ? { graph, id } : null)
      const node = id ? graph.nodes.find((n) => n.id === id && !n.stub) : undefined
      if (!node) return
      setExpanded({ graph, ids: new Set([...clicked, node.id]) })
      if (chip.key !== 'all' && node.labels.length) setChosen(`label:${node.labels[0]}`)
    },
    [graph, clicked, chip.key],
  )
  const choose = (key: string) => {
    setChosen(key)
    setExpanded(null)
  }

  const graphPane = (
    <div className="flex flex-col gap-1">
      <GraphView graph={drawn} picked={pickedId} onPick={pickDrawn} />
      <p data-testid="qv-travel-note" className="text-xs text-slate-400">
        {travelNote(chip, shown)}
      </p>
    </div>
  )
  const tablePane = tables && (
    <>
      <ElementRows
        table={tables.nodes}
        testid="qv-nodes"
        picked={pickedId}
        onPick={pickRow}
        dimmed={dimmed}
      />
      <ElementRows
        table={tables.edges}
        testid="qv-edges"
        picked={pickedId}
        onPick={pickRow}
        dimmed={dimmed}
      />
    </>
  )
  return (
    <>
      <Chips chips={all} chip={chip.key} onChange={choose} />
      {view === 'graph' && graphPane}
      {view === 'table' && tablePane}
      {view === 'both' && (
        <div className="flex shrink-0 flex-wrap gap-2">
          <div className="min-w-[18rem] flex-1">{graphPane}</div>
          <div className="flex h-96 min-w-[18rem] flex-1 flex-col gap-2">{tablePane}</div>
        </div>
      )}
      {pickedId && <GraphDetails graph={graph} id={pickedId} />}
    </>
  )
}

const PAGE_VIEWS = ['table', 'graph', 'both'] as const

// The Explorer's and the Scripts page's result: a page of nodes or relationships
// opens as a graph beside its table; any other page shows `children`.
export function GraphPanel({
  rows,
  dimmed,
  children,
}: {
  rows: QueryRows
  dimmed: boolean
  children: ReactNode
}) {
  // Keyed to the rows alone, so a run starting does not redraw the graph.
  const graph = useMemo(() => extractGraph(rows), [rows])
  const [view, setView] = useState<GraphMode>('both')
  if (!graph) return children
  return (
    <div className="flex min-h-0 flex-col gap-2 overflow-y-auto">
      <ViewButtons views={PAGE_VIEWS} view={view} onChange={setView} />
      <GraphResult graph={graph} view={view} dimmed={dimmed} />
    </div>
  )
}
