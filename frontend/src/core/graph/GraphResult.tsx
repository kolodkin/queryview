// A page's nodes and relationships drawn as a graph, listed as a table, or the
// two side by side, with one pick shared by both. The select view widget, the
// Explorer and the Scripts page all show a graph result this way. See
// docs/user_guide/dashboard.md, "Graph results".

import { useCallback, useMemo, useState } from 'react'

import { renderDefaultCell } from '../cells/defaultCell'
import { ResultsTable } from '../results/ResultsTable'
import { columnNames } from '../results/rows'
import { GraphDetails, GraphView } from './GraphView'
import { edgeTable, nodeTable, type ElementTable, type Graph } from './graphData'

export type GraphMode = 'graph' | 'table' | 'both'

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
  table: ElementTable
  testid: string
  picked: string | null
  onPick: (id: string) => void
  dimmed: boolean
}) {
  if (!table.ids.length) return null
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

// Remembered with the graph it was picked in: a new page or a narrowed graph clears it.
type Picked = { graph: Graph; id: string }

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
  const pickedId = picked && picked.graph === graph ? picked.id : null
  const pick = useCallback((id: string | null) => setPicked(id ? { graph, id } : null), [graph])
  // The tables list what the graph draws, built only when shown.
  const listed = view === 'graph' ? null : graph
  const nodeRows = useMemo(() => listed && nodeTable(listed), [listed])
  const edgeRows = useMemo(() => listed && edgeTable(listed), [listed])

  const graphPane = <GraphView graph={graph} picked={pickedId} onPick={pick} />
  const tables = nodeRows && edgeRows && (
    <>
      <ElementRows
        table={nodeRows}
        testid="qv-nodes"
        picked={pickedId}
        onPick={pick}
        dimmed={dimmed}
      />
      <ElementRows
        table={edgeRows}
        testid="qv-edges"
        picked={pickedId}
        onPick={pick}
        dimmed={dimmed}
      />
    </>
  )
  return (
    <>
      {view === 'graph' && graphPane}
      {view === 'table' && tables}
      {view === 'both' && (
        <div className="flex shrink-0 flex-wrap gap-2">
          <div className="min-w-[18rem] flex-1">{graphPane}</div>
          <div className="flex h-96 min-w-[18rem] flex-1 flex-col gap-2">{tables}</div>
        </div>
      )}
      {pickedId && <GraphDetails graph={graph} id={pickedId} />}
    </>
  )
}

const PAGE_VIEWS = ['table', 'graph', 'both'] as const

// The Explorer's and the Scripts page's graph result: it opens side by side.
export function GraphPanel({ graph, dimmed }: { graph: Graph; dimmed: boolean }) {
  const [view, setView] = useState<GraphMode>('both')
  return (
    <div className="flex min-h-0 flex-col gap-2 overflow-y-auto">
      <ViewButtons views={PAGE_VIEWS} view={view} onChange={setView} />
      <GraphResult graph={graph} view={view} dimmed={dimmed} />
    </div>
  )
}
