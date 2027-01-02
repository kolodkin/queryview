// A page's nodes and relationships drawn as a graph, listed as a table, or the
// two side by side, with one pick shared by both. The select view widget, the
// Explorer and the Scripts page all show a graph result this way. See
// docs/user_guide/graph.md, "Graph results".

import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'

import { renderDefaultCell } from '../cells/defaultCell'
import { ResultsTable } from '../results/ResultsTable'
import { columnNames, type QueryRows } from '../results/rows'
import { Loading, LoadingOver } from '../Spinner'
import { GraphDetails, GraphView, Switch } from './GraphView'
import { extractGraph, type ElementTable, type Graph } from './graphData'
import { chips, chipTables, GRAPH_CAP, openingChip, travel, travelNote, type Chip } from './travel'

export type GraphMode = 'graph' | 'table' | 'both'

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

const isNode = (g: Graph | null | undefined, id: string) =>
  !!g?.nodes.some((n) => n.id === id && !n.stub)

// The graph drawn around picked nodes, for a page that holds no relationships
// (docs/user_guide/graph.md, "A node's neighbourhood"). Fetching it is the caller's.
export type Around = {
  // What has been fetched so far; null until a node is picked.
  graph: Graph | null
  // Called with a node id picked in the table or clicked in the graph; `add`
  // keeps what is drawn, otherwise the node's neighbourhood replaces it.
  onExplore: (id: string, add: boolean) => void
  note: { text: string; error: boolean } | null
  // A fetch is running.
  loading: boolean
}

// The page's own table, drawn in place of the node and relationship tables: it
// shows `picked` and reports a pick by node id.
export type TableSlot = (pick: { picked: string | null; onPick: (id: string) => void }) => ReactNode

export function GraphResult({
  graph,
  view,
  dimmed,
  around,
  aggregate = false,
  first = null,
  table,
}: {
  graph: Graph
  view: GraphMode
  dimmed: boolean
  around?: Around
  // A picked row or clicked node adds to the drawing instead of replacing it.
  aggregate?: boolean
  // The node picked and drawn on opening; it may be one the page lacks.
  first?: string | null
  table?: TableSlot
}) {
  const [picked, setPicked] = useState<Picked | null>(first ? { graph, id: first } : null)
  useEffect(() => {
    if (first) around?.onExplore(first, false)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  const [chosen, setChosen] = useState<string | null>(null)
  const [expanded, setExpanded] = useState<Expanded | null>(null)
  // Held here, not in GraphView, which a change of view mounts anew.
  const [legend, setLegend] = useState(true)
  // Clicks and picks are one walk; a new page or another chip starts the next.
  const [walk, setWalk] = useState({ graph })
  if (walk.graph !== graph) setWalk({ graph })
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

  const explore = around?.onExplore
  const pickRow = useCallback(
    (id: string | null) => {
      setPicked(id ? { graph, id } : null)
      if (id && explore && isNode(graph, id)) explore(id, aggregate)
    },
    [graph, explore, aggregate],
  )
  const pickDrawn = useCallback(
    (id: string | null) => {
      setPicked(id ? { graph, id } : null)
      if (around) {
        if (id && isNode(around.graph, id)) around.onExplore(id, aggregate)
        return
      }
      // A click in the graph travels: the node's neighbours come in, and the
      // table moves to its first label.
      const node = id ? graph.nodes.find((n) => n.id === id && !n.stub) : undefined
      if (!node) return
      setExpanded({ graph, ids: new Set([...clicked, node.id]) })
      if (chip.key !== 'all' && node.labels.length) setChosen(`label:${node.labels[0]}`)
    },
    [graph, clicked, chip.key, around, aggregate],
  )
  const choose = (key: string) => {
    if (key !== chip.key || clicked.size) setWalk({ graph })
    setChosen(key)
    setExpanded(null)
  }

  const note = around ? around.note : { text: travelNote(chip, shown), error: false }
  const graphPane = (
    <div className="flex flex-col gap-1">
      {around && !around.graph ? (
        <div
          data-testid="qv-graph-empty"
          className="qv-graph-backdrop flex h-96 w-full items-center justify-center rounded-xl border border-white/10 text-sm text-slate-400"
        >
          {around.loading ? (
            <Loading label="Loading…" />
          ) : (
            'Pick a row to draw its node and relationships.'
          )}
        </div>
      ) : (
        <div className="relative">
          <GraphView
            graph={around?.graph ?? drawn}
            picked={pickedId}
            onPick={pickDrawn}
            legend={legend}
            onLegend={setLegend}
            walk={walk}
          />
          {around?.loading && <LoadingOver label="Loading" testid="qv-graph-busy" />}
        </div>
      )}
      {note && (
        <p
          data-testid={note.error ? 'qv-around-error' : 'qv-travel-note'}
          className={`text-xs ${note.error ? 'text-red-300' : 'text-slate-400'}`}
        >
          {note.text}
        </p>
      )}
    </div>
  )
  const tablePane = table
    ? table({ picked: pickedId, onPick: pickRow })
    : tables && (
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
      {!around && <Chips chips={all} chip={chip.key} onChange={choose} />}
      {view === 'graph' && graphPane}
      {view === 'table' && tablePane}
      {view === 'both' && (
        <div className="flex shrink-0 flex-wrap gap-2">
          <div className="flex h-96 min-w-[18rem] flex-1 flex-col gap-2">{tablePane}</div>
          <div className="min-w-[18rem] flex-1">{graphPane}</div>
        </div>
      )}
      {pickedId && (
        <GraphDetails
          graph={around?.graph && !isNode(graph, pickedId) ? around.graph : graph}
          id={pickedId}
        />
      )}
    </>
  )
}

const PAGE_VIEWS = ['table', 'graph', 'both'] as const

// The Explorer's and the Scripts page's result: a page of nodes or relationships
// opens as a graph beside its table; any other page shows `children`.
export function GraphPanel({
  rows,
  dimmed = false,
  around,
  graph: given,
  opens = 'both',
  onView,
  first,
  aggregates = false,
  onAggregate,
  table,
  children,
}: {
  rows: QueryRows
  dimmed?: boolean
  around?: Around
  // The page's graph when its rows are not graph values (a SQL table's rows).
  graph?: Graph | null
  // How it opens; each is read once, so a new opening takes a new `key`.
  opens?: GraphMode
  first?: string | null
  aggregates?: boolean
  // Told of the user's changes, for the caller to keep.
  onView?: (view: GraphMode) => void
  onAggregate?: (on: boolean) => void
  table?: TableSlot
  children: ReactNode
}) {
  // Keyed to the rows alone, so a run starting does not redraw the graph.
  const found = useMemo(() => extractGraph(rows), [rows])
  const graph = given ?? found
  const [view, setView] = useState<GraphMode>(opens)
  const [aggregate, setAggregate] = useState(aggregates)
  if (!graph) return children
  return (
    <div className="flex min-h-0 flex-col gap-2 overflow-y-auto">
      <span className="flex items-center gap-2 text-sm">
        <ViewButtons
          views={PAGE_VIEWS}
          view={view}
          onChange={(v) => {
            setView(v)
            onView?.(v)
          }}
        />
        {around && (
          <Switch
            on={aggregate}
            onChange={(on) => {
              setAggregate(on)
              onAggregate?.(on)
            }}
            label="Aggregate view"
            title="On: picking a row or clicking a node adds to the drawing. Off: it replaces the drawing. Grayed out in the Table view."
            testid="qv-aggregate"
            disabled={view === 'table'}
          />
        )}
      </span>
      <GraphResult
        graph={graph}
        view={view}
        dimmed={dimmed}
        around={around}
        aggregate={aggregate}
        first={first}
        table={table}
      />
    </div>
  )
}
