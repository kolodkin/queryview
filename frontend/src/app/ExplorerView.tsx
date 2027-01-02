import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import {
  FieldPickers,
  GraphIcon,
  GraphPanel,
  ResultsTable,
  expandShared,
  extractGraph,
  type Graph,
  rowsGraph,
  type Around,
  columnNames,
  columnTypes,
  cursorLabel,
  filterNames,
  shownColumnIndices,
  type Field,
  type OrderCol,
  type QueryRows,
  Loading,
  LoadingOver,
} from '../core'
import { withWhere } from './browseWhere'
import { connectionKey, isReady, type Connection } from './connection'
import { formatBytes, formatCompact } from './compactNumber'
import { RestForm } from './RestForm'
import {
  buildRequest,
  missing,
  valuesFromUrl,
  valuesToUrl,
  type RestParam,
  type RestValues,
} from './restRequest'
import { WhereBox } from './WhereBox'
import { CopyName } from './controls/CopyName'
import {
  DEFAULT_SIDEBAR_WIDTH,
  MAX_SIDEBAR_WIDTH,
  MIN_SIDEBAR_WIDTH,
  clampSidebarWidth,
  loadSidebarWidth,
  MAX_ENTRIES,
  loadUnionByName,
  saveSidebarWidth,
  saveUnionByName,
} from './explorerSettings'
import { NumberInput } from './NumberInput'
import { useNumberSetting } from './useNumberSetting'
import { PARENT, childFolders, folderLabel, isFolderNav, parentFolder } from './folderNav'
import { apiFetch, postJson } from './api'
import { patchSession } from './session'
import { WHERE_KEY, tabRead, tabWrite } from './tabStorage'
import { decodeOrder, decodeView, encodeOrder } from './urlState'

// Sidebar entry from /api/db/tables. rows/bytes are engine estimates — null
// when the engine doesn't track them (views, never-analyzed Postgres tables);
// query is the ready-to-run browse SELECT, quoted server-side with the
// driver's identifier quote. path is a DuckDB folder file's path from the root.
type TableInfo = {
  name: string
  rows: number | null
  bytes: number | null
  query: string
  path?: string | null
  view?: boolean
  // A table's primary key columns, when its rows can be graph nodes.
  key?: string[]
  // A REST endpoint: what to fill in, how it pages, and its largest page.
  params?: RestParam[]
  paging?: 'page' | 'offset' | 'cursor' | null
  max_limit?: number | null
}

// The "1.2K rows · 3.4MB" subline, or null when the engine knows neither.
function tableMeta(t: TableInfo): string | null {
  const parts = [
    t.rows != null ? `${formatCompact(t.rows)} rows` : null,
    t.bytes != null ? formatBytes(t.bytes) : null,
  ].filter(Boolean)
  return parts.length ? parts.join(' · ') : null
}

// The classical table-navigator page (`/explorer?table=x`): a sidebar lists the
// active database's tables; picking one browses its rows with the same field
// select / order-by select as the query panel, and a Where box. Field selection
// is client-side column visibility; the rest goes to the server.
// A Neo4j label page draws the neighbourhood of the nodes picked in it, fetched
// here (docs/user_guide/graph.md, "A node's neighbourhood"). So does a keyed
// table page, whose rows are the nodes (docs/user_guide/explorer.md, "Rows as
// a graph").
const DEFAULT_LIMIT = 100
const AROUND_LIMIT = 300
const AROUND_QUERY =
  'MATCH (n) WHERE elementId(n) = {id:literal} OPTIONAL MATCH (n)-[r]-(m) RETURN n, r, m'

// What has been fetched around the page `of`: a new page forgets it. `capped`
// stays once any node hit the limit; `error` is the last fetch's failure.
// `graph` is the rows' graph, its labels every one drawn on the page so far, as
// first drawn: a label keeps its place there, and so its color.
type Fetched = {
  of: QueryRows
  rows: QueryRows | null
  graph: Graph | null
  capped: boolean
  error: string | null
}
type Drawing = { of: QueryRows | null; ids: Set<string> }

const size = (g: Graph | null) => (g ? g.nodes.length + g.edges.length : 0)

// `sql`: the page is a SQL table's, so the server finds what a row is linked to.
function useAround(page: QueryRows | null, sql: boolean): Around {
  const [fetched, setFetched] = useState<Fetched | null>(null)
  const current = fetched && fetched.of === page ? fetched : null
  const graph = current?.graph ?? null
  const latest = useRef(page)
  // The drawing being fetched, and the nodes asked for it. A pick that replaces
  // the drawing starts a new one: an answer to an older one is dropped.
  const asked = useRef<Drawing>({ of: null, ids: new Set() })
  // The fetches running for the newest drawing; one it replaced no longer counts.
  const [waiting, setWaiting] = useState<{ drawing: Drawing; n: number } | null>(null)
  const wait = (drawing: Drawing, step: 1 | -1) =>
    setWaiting((w) => {
      if (w?.drawing === drawing) return { drawing, n: w.n + step }
      return step > 0 ? { drawing, n: 1 } : w
    })
  useEffect(() => {
    latest.current = page
  }, [page])

  // `add`: keep what is drawn; otherwise the answer replaces it.
  const onExplore = useCallback(
    async (id: string, add: boolean) => {
      const of = page
      if (!of) return
      const was = asked.current
      // Replacing a drawing with the one node it is of changes nothing.
      const keep = was.of === of && (add || (was.ids.size === 1 && was.ids.has(id)))
      if (!keep) asked.current = { of, ids: new Set() }
      const mine = asked.current
      if (mine.ids.has(id)) return
      mine.ids.add(id)
      const empty: Fetched = { of, rows: null, graph: null, capped: false, error: null }
      const land = (f: (drawn: Fetched) => Fetched) =>
        latest.current === of &&
        mine === asked.current &&
        setFetched((prev) => f(prev && prev.of === of ? prev : empty))
      const fail = (message: string) => {
        mine.ids.delete(id)
        // A failed replace keeps what is drawn.
        land((p) => ({ ...p, error: message }))
      }
      wait(mine, 1)
      try {
        const res = sql
          ? await postJson('/api/db/around', { id, limit: AROUND_LIMIT })
          : await postJson('/api/db/query', {
              query: AROUND_QUERY,
              limit: AROUND_LIMIT,
              offset: 0,
              params: [{ name: 'id', kind: 'text' }],
              values: { id },
            })
        const data = expandShared(await res.json())
        if (!data.ok) return fail(data.message ?? 'query failed')
        const more: unknown[][] = data.data ?? []
        land((drawn) => {
          const p = add ? drawn : empty
          // A column of nulls (a node with no relationships) comes back
          // untyped: keep the type an earlier answer gave it.
          const meta = ((data.meta ?? []) as QueryRows['meta']).map((c, i) =>
            c.type ? c : (p.rows?.meta[i] ?? c),
          )
          const rows = { meta, data: [...(p.rows?.data ?? []), ...more] } as QueryRows
          const capped = p.capped || more.length >= AROUND_LIMIT
          const g = extractGraph(rows)
          // Nothing new to draw: keep the same graph, so the layout stays.
          if (p.graph && size(g) === size(p.graph)) return { ...p, capped, error: null }
          const labels = [...new Set([...(drawn.graph?.labels ?? []), ...(g?.labels ?? [])])]
          return { of, rows, graph: g && { ...g, labels }, capped, error: null }
        })
      } catch (err) {
        fail(err instanceof Error ? err.message : 'request failed')
      } finally {
        wait(mine, -1)
      }
    },
    [page, sql],
  )
  const loading = !!waiting && waiting.drawing.of === page && waiting.n > 0
  const note = loading
    ? null
    : current?.error
      ? { text: current.error, error: true }
      : current?.capped
        ? {
            text: `A node reached the ${AROUND_LIMIT}-relationship limit; there may be more`,
            error: false,
          }
        : null
  return { graph, onExplore, note, loading }
}

// The columns the URL shows, read live (a link, a reload): every one when it names none.
function linkedColumns(fields: Field[]): string[] {
  const linked = new URLSearchParams(window.location.search).getAll('field')
  const names = fields.map((f) => f.name)
  return linked.length ? names.filter((n) => linked.includes(n)) : names
}

function ExplorerView({
  connection,
  pushes,
  onSelectDatabase,
}: {
  connection: Connection | null
  // How many times an agent opened the Explorer: each loads the table anew.
  pushes: number
  onSelectDatabase: (database: string) => void
}) {
  const ready = isReady(connection)
  const scope = connectionKey(connection)
  const cypher = connection?.type === 'neo4j'
  const rest = connection?.type === 'rest'
  const hasWhere = connection?.type !== 'graphql' && !rest
  const [searchParams, setSearchParams] = useSearchParams()
  const table = searchParams.get('table') ?? ''
  // Remember the selection for this connection, so reopening it comes back
  // here. An empty one (a plain /explorer visit) keeps the remembered table.
  useEffect(() => {
    if (ready && table) void patchSession({ table })
  }, [ready, table])

  const [tables, setTables] = useState<TableInfo[]>([])
  const [tablesError, setTablesError] = useState<string | null>(null)
  const [tablesLoading, setTablesLoading] = useState(false)
  const [tableFilter, setTableFilter] = useState('')
  const [fields, setFields] = useState<Field[]>([])
  const [visibleCols, setVisibleCols] = useState<string[]>([])
  // A REST endpoint's columns are those its pages have shown so far, since a
  // describe request could count against the API's quota; null for a table.
  const seenFields = useRef<Field[] | null>(null)
  const [orderBy, setOrderBy] = useState<OrderCol[]>([])
  // The condition the rows run with, and a link's that waits for Enter.
  const [where, setWhere] = useState('')
  const [linkedWhere, setLinkedWhere] = useState('')
  // The request a REST endpoint's rows come from; '' until its required
  // parameters are filled and run.
  const [request, setRequest] = useState('')
  const [limit, setLimit] = useState(DEFAULT_LIMIT)
  const [offset, setOffset] = useState(0)
  // A cursor-paged result (docs/user_guide/explorer.md, "Cursor paging"): the
  // cursor this page was fetched after, and the one that fetches the next.
  const [cursorPaged, setCursorPaged] = useState(false)
  const [cursor, setCursor] = useState<string | null>(null)
  const [nextCursor, setNextCursor] = useState<string | null>(null)
  const [result, setResult] = useState<QueryRows | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  // The limit the current output was fetched with, so a no-op blur of the
  // Limit input doesn't refetch the page.
  const appliedLimit = useRef(DEFAULT_LIMIT)
  // Where the page before each offset began: a REST API can send short pages,
  // so it is not always one Limit back.
  const before = useRef(new Map<number, number>())
  // Sidebar width, dragged on its right edge and remembered across reloads so
  // long table names stay readable.
  const [sidebarWidth, setSidebarWidth] = useState(loadSidebarWidth)
  // Folder mode's glob entries: union_by_name on or off (docs/user_guide/explorer.md).
  const [union, setUnion] = useState(loadUnionByName)
  // Folder mode's list limit; the backend reads it from the session.
  const maxEntriesField = useNumberSetting(MAX_ENTRIES)
  const maxEntries = maxEntriesField.value
  const [tablesTruncated, setTablesTruncated] = useState(false)
  const [dragging, setDragging] = useState(false)
  const asideRef = useRef<HTMLElement | null>(null)
  // Captured on grab: the panel's left edge (fixed — widening the row's first
  // item can't move it) and the pointer's offset from its right edge, so the
  // panel doesn't jump when the handle is grabbed off-centre. dragWidth is
  // where the drag has got to, committed to state on release.
  const dragLeft = useRef(0)
  const dragOffset = useRef(0)
  const dragWidth = useRef(0)
  // Browse runs overlap — adding an order-by column and flipping its direction
  // fire back to back, and paging follows a limit change — and the server
  // answers them concurrently. Each run takes a ticket so only the newest may
  // write the output; otherwise a slower earlier query's rows land last and the
  // table contradicts the controls until something else re-runs it.
  const runSeq = useRef(0)

  // The sidebar entry the URL selects, once the list has it. Row loading keys
  // off this: nothing fires until the table is confirmed present, so a stale
  // selection (e.g. after a database switch) never issues doomed queries.
  const selected = tables.find((t) => t.name === table)
  // A table the server gave a key (Postgres, MySQL, SQLite): its rows are nodes.
  const pageGraph = useMemo(
    () => (result && selected?.key ? rowsGraph(result, selected.name, selected.key) : undefined),
    [result, selected],
  )
  const rowIds = useMemo(() => pageGraph?.nodes.map((n) => n.id) ?? [], [pageGraph])
  const around = useAround(result, !!pageGraph)
  // Which of the page's rows have linked rows, asked once per page; a failed
  // ask marks none.
  const [linked, setLinked] = useState<{ of: string[]; ids: Set<string> } | null>(null)
  useEffect(() => {
    if (!rowIds.length) return
    let cancelled = false
    void (async () => {
      try {
        const data = await (await postJson('/api/db/linked', { ids: rowIds })).json()
        if (!cancelled && data.ok) setLinked({ of: rowIds, ids: new Set(data.ids as string[]) })
      } catch {
        /* no marks */
      }
    })()
    return () => {
      cancelled = true
    }
  }, [rowIds])
  const marked = linked?.of === rowIds ? linked.ids : null
  // Tables first, then views (listed under their own heading).
  const shownTables = useMemo(() => {
    const shown = filterNames(tables, tableFilter, (t) => t.name)
    return [...shown.filter((t) => !t.view), ...shown.filter((t) => t.view)]
  }, [tables, tableFilter])
  const firstView = shownTables.find((t) => t.view)
  const viewCount = tables.filter((t) => t.view).length
  const count = (n: number, noun: string) => `${n} ${noun}${n === 1 ? '' : 's'}`

  // Load the sidebar whenever the active database changes; a selected table
  // that vanished (database switch) is dropped from the URL.
  const listedScope = useRef(scope)
  useEffect(() => {
    if (!ready) return
    // The row drawn is another database's.
    if (listedScope.current !== scope) setLinkParams('row', [])
    listedScope.current = scope
    let cancelled = false
    setTablesLoading(true) // eslint-disable-line react-hooks/set-state-in-effect
    void (async () => {
      try {
        const res = await apiFetch(`/api/db/tables${union ? '?union=1' : ''}`)
        const data = await res.json()
        if (cancelled) return
        if (data.ok) {
          const list = (data.tables ?? []) as TableInfo[]
          setTables(list)
          setTablesTruncated(data.truncated === true)
          setTablesError(null)
          if (table && !list.some((t) => t.name === table)) {
            setSearchParams({}, { replace: true })
          }
        } else {
          setTables([])
          setTablesTruncated(false)
          setTablesError((data.message as string) ?? 'failed to list tables')
        }
      } catch (err) {
        if (!cancelled) {
          setTables([])
          setTablesTruncated(false)
          setTablesError(err instanceof Error ? err.message : 'request failed')
        }
      } finally {
        if (!cancelled) setTablesLoading(false)
      }
    })()
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, scope, union, maxEntries])

  const runQuery = useCallback(
    async (sql: string, lim: number, off: number, ord: OrderCol[], cur: string | null = null) => {
      const ticket = ++runSeq.current
      setBusy(true)
      setError(null)
      try {
        const res = await postJson('/api/db/query', {
          query: sql,
          limit: lim,
          offset: off,
          order_by: ord,
          cursor: cur ?? undefined,
        })
        const data = expandShared(await res.json())
        if (ticket !== runSeq.current) return
        if (data.ok) {
          setResult({ meta: data.meta ?? [], data: data.data ?? [] })
          const seen = seenFields.current
          if (seen) {
            const added = ((data.meta ?? []) as Field[]).filter(
              (f) => !seen.some((s) => s.name === f.name),
            )
            seenFields.current = [...seen, ...added]
            setFields(seenFields.current)
            const names = added.map((f) => f.name)
            setVisibleCols((cols) => (seen.length ? [...cols, ...names] : linkedColumns(added)))
          }
          setOffset(off)
          setCursorPaged(data.cursor_paged === true)
          setCursor(cur)
          setNextCursor((data.next_cursor as string | null | undefined) ?? null)
          appliedLimit.current = lim
        } else {
          setError((data.message as string) ?? 'query failed')
        }
      } catch (err) {
        if (ticket !== runSeq.current) return
        setError(err instanceof Error ? err.message : 'request failed')
      } finally {
        if (ticket === runSeq.current) setBusy(false)
      }
    },
    [],
  )

  // A confirmed selection (also after a database switch reloads the list):
  // reset the presentation, then describe and load the first page — the two
  // requests are independent, so they run concurrently.
  useEffect(() => {
    if (!ready || !selected) return
    let cancelled = false
    /* eslint-disable react-hooks/set-state-in-effect */
    setResult(null)
    setError(null)
    setFields([])
    setVisibleCols([])
    seenFields.current = selected.params ? [] : null
    // The URL's columns, sort and condition, read live when a table loads (a
    // link, a reload); picking a table drops them, see pickTable.
    const link = new URLSearchParams(window.location.search)
    const linkOrder = decodeOrder(link.getAll('order'))
    setOrderBy(linkOrder)
    const linkWhere = hasWhere ? (link.get('where') ?? '').trim() : ''
    // Only a condition this tab ran runs by itself: a condition can send rows
    // elsewhere (Cypher's LOAD CSV), so a link must not run one unseen.
    const trusted = linkWhere === tabRead(WHERE_KEY)
    const runWhere = trusted ? linkWhere : ''
    setWhere(runWhere)
    setLinkedWhere(trusted ? '' : linkWhere)
    setOffset(0)
    setCursorPaged(false)
    if (selected.params) {
      const values = valuesFromUrl(window.location.search)
      const waits = missing(selected.params, values).length > 0
      const line = waits ? '' : buildRequest(selected.query, selected.params, values)
      const first = Math.min(DEFAULT_LIMIT, selected.max_limit ?? DEFAULT_LIMIT)
      setRequest(line)
      setLimit(first)
      // A newer ticket: rows still on their way for the last endpoint are dropped.
      if (waits) {
        runSeq.current++
        setBusy(false)
      } else void runQuery(line, first, 0, [])
      return
    }
    /* eslint-enable react-hooks/set-state-in-effect */
    void (async () => {
      try {
        const res = await postJson('/api/db/describe', { query: selected.query })
        const data = await res.json()
        if (!cancelled && data.ok) {
          const next = (data.fields ?? []) as Field[]
          setFields(next)
          setVisibleCols(linkedColumns(next))
        }
        // A failed describe isn't fatal: the run reports the real error.
      } catch {
        /* ditto */
      }
    })()
    void runQuery(withWhere(selected.query, runWhere, cypher), limit, 0, linkOrder)
    return () => {
      cancelled = true
    }
    // limit is intentionally not a dependency: changing it re-runs via its own
    // handler; it must not reset the field/order selections. `tables` (via
    // `selected`) is: a database switch refreshes the list and reloads the rows.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, selected, runQuery, pushes])

  // Every re-run of the open table goes through here, so none loses the condition.
  function browse(cond: string, off: number, ord: OrderCol[], cur: string | null = null) {
    if (!selected) return
    setLinkParams('row', []) // new rows clear the drawing
    if (!rest) void runQuery(withWhere(selected.query, cond, cypher), limit, off, ord, cur)
    else if (request) void runQuery(request, limit, off, [])
  }

  function runRest(values: RestValues) {
    if (!selected?.params) return
    const line = buildRequest(selected.query, selected.params, values)
    setRequest(line)
    setSearchParams(
      (prev) => {
        const kept = [...prev].filter(([key]) => !key.startsWith('p.'))
        return new URLSearchParams([...kept, ...valuesToUrl(values)])
      },
      { replace: true },
    )
    void runQuery(line, limit, 0, [])
  }

  // Order-by changes re-run immediately — browsing wants instant feedback, and
  // the query is the cheap paginated SELECT the server already ran.
  function changeOrder(next: OrderCol[]) {
    setOrderBy(next)
    setLinkParams('order', encodeOrder(next))
    browse(where, offset, next)
  }

  // Back to the first page: the old offset may be past the filtered rows' end.
  function changeWhere(next: string) {
    if (!next && !where && !linkedWhere) return
    tabWrite(WHERE_KEY, next)
    setWhere(next)
    setLinkedWhere('')
    setOffset(0)
    setLinkParams('where', next ? [next] : [])
    browse(next, 0, orderBy)
  }

  // Columns, sort, condition and graph live in the URL too (docs/user_guide/session.md,
  // "Links carry the connection"); all columns shown is no `field` at all, none is
  // one empty `field`.
  function setLinkParams(
    key: 'field' | 'order' | 'where' | 'view' | 'row' | 'aggregate',
    values: string[],
  ) {
    // The live URL: the router's own can trail a change made just before.
    const next = new URLSearchParams(window.location.search)
    if (JSON.stringify(next.getAll(key)) === JSON.stringify(values)) return
    next.delete(key)
    for (const v of values) next.append(key, v)
    setSearchParams(next, { replace: true })
  }

  // The open table stays as it is: its columns, sort and condition too. Another
  // one takes over the chosen view alone.
  function pickTable(name: string) {
    if (name === table) return
    const view = new URLSearchParams(window.location.search).get('view')
    setSearchParams({ table: name, ...(view && { view }) })
  }

  function changeVisible(cols: string[]) {
    setVisibleCols(cols)
    setLinkParams('field', cols.length === fields.length ? [] : cols.length ? cols : [''])
  }

  function page(nextOffset: number, cur: string | null = null) {
    browse(where, Math.max(0, nextOffset), orderBy, cur)
  }

  // An API that skips rows may send fewer than Limit without saying so: the
  // next page starts after what arrived.
  const step = selected?.paging === 'offset' ? (result?.data.length ?? 0) : limit
  function nextPage() {
    if (cursorPaged) return page(0, nextCursor)
    before.current.set(offset + step, offset)
    page(offset + step)
  }

  // Edge drag. Each move paints the width straight onto the panel rather than
  // going through state, which would rebuild the results table (100+ rows) and
  // the table list every frame; state and the storage write happen once, on
  // release. Listeners are on the window so a drag outrunning the handle keeps
  // resizing.
  useEffect(() => {
    if (!dragging) return
    function onMove(e: PointerEvent) {
      const next = clampSidebarWidth(e.clientX - dragOffset.current - dragLeft.current)
      dragWidth.current = next
      if (asideRef.current) asideRef.current.style.width = `${next}px`
    }
    function onUp() {
      setDragging(false)
      resize(dragWidth.current)
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
    window.addEventListener('pointercancel', onUp)
    return () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
      window.removeEventListener('pointercancel', onUp)
    }
  }, [dragging])

  // Every route to a new width (drag release, arrow keys, reset) lands here, so
  // all of them persist.
  function resize(width: number) {
    const next = clampSidebarWidth(width)
    setSidebarWidth(next)
    saveSidebarWidth(next)
  }

  // So the handle works without a pointer.
  function onHandleKeyDown(e: React.KeyboardEvent) {
    const step = e.shiftKey ? 48 : 16
    if (e.key === 'ArrowLeft') {
      e.preventDefault()
      resize(sidebarWidth - step)
    } else if (e.key === 'ArrowRight') {
      e.preventDefault()
      resize(sidebarWidth + step)
    } else if (e.key === 'Home') {
      e.preventDefault()
      resize(DEFAULT_SIDEBAR_WIDTH)
    }
  }

  // How the graph panel opens, read live as it mounts.
  const link = new URLSearchParams(window.location.search)
  const linkedAround: Around = {
    ...around,
    onExplore: (id, add) => {
      around.onExplore(id, add)
      setLinkParams('row', [id])
    },
  }

  const { columns, rows, types } = useMemo(
    () =>
      result
        ? { columns: columnNames(result), rows: result.data, types: columnTypes(result) }
        : { columns: [], rows: [], types: {} },
    [result],
  )
  const shownIdx = useMemo(
    () => shownColumnIndices(columns, fields, visibleCols),
    [columns, fields, visibleCols],
  )
  const tableProps = { columns, rows, types, shownIdx, testid: 'explorer-output' }

  // DuckDB folder mode: `..` and the subfolders, as in the pill menu.
  const folder = connection && isFolderNav(connection) ? (connection.database ?? '.') : null
  const folderParent = folder === null ? null : parentFolder(folder)
  const subfolders = connection && folder !== null ? childFolders(connection.databases, folder) : []
  // The filter narrows the subfolders with the files; `..` always stays.
  const shownFolders = filterNames(subfolders, tableFilter, (f) => folderLabel(f))
  const folderRows = [...(folderParent === null ? [] : [PARENT]), ...shownFolders]
  // A folder connection's sidebar entries are files, not tables.
  const noun = rest ? 'endpoint' : folder === null ? 'table' : 'file'
  const Noun = rest ? 'Endpoint' : folder === null ? 'Table' : 'File'
  function enterFolder(f: string) {
    setTableFilter('')
    onSelectDatabase(f === PARENT ? (folderParent ?? '.') : f)
  }

  if (!ready) {
    return (
      <div className="w-full max-w-md text-center">
        <h1 className="text-3xl font-bold tracking-tight text-white [text-shadow:0_2px_30px_rgba(129,140,248,0.45)]">
          Explorer
        </h1>
        <p data-testid="explorer-hint" className="mt-4 text-sm text-slate-400">
          Pick a connection and database on the Connect page first.
        </p>
      </div>
    )
  }

  return (
    <div className="viewport-page flex w-full gap-4">
      <aside
        ref={asideRef}
        data-testid="explorer-tables"
        data-width={sidebarWidth}
        style={{ width: sidebarWidth }}
        className="glass-panel relative flex shrink-0 flex-col p-4"
      >
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-semibold text-slate-200">{Noun}s</h2>
          {sidebarWidth !== DEFAULT_SIDEBAR_WIDTH && (
            <button
              type="button"
              data-testid="explorer-sidebar-reset"
              onClick={() => resize(DEFAULT_SIDEBAR_WIDTH)}
              title="Reset the sidebar width"
              className="glass-btn ml-auto px-1.5 py-0.5 text-xs text-slate-300"
            >
              Reset width
            </button>
          )}
        </div>
        {connection && isFolderNav(connection) && (
          <div className="mt-2 flex flex-wrap items-center gap-3">
            <label
              className="flex items-center gap-1 text-xs text-slate-300"
              title="Match glob columns by name"
            >
              <input
                type="checkbox"
                data-testid="explorer-union"
                checked={union}
                onChange={(e) => {
                  setUnion(e.target.checked)
                  saveUnionByName(e.target.checked)
                }}
              />
              Union by name
            </label>
            <label
              className="flex items-center gap-1 text-xs text-slate-300"
              title="Most folders scanned, and files listed per folder"
            >
              Max entries
              <NumberInput field={maxEntriesField} testid="explorer-max-entries" className="w-20" />
            </label>
          </div>
        )}
        {tablesTruncated && (
          <p data-testid="explorer-truncated" className="mt-2 text-xs text-amber-300">
            More than {maxEntries} files: only the first {maxEntries} are listed, and *.ext entries
            read only those.
          </p>
        )}
        {connection?.foldersTruncated && (
          <p data-testid="explorer-folders-truncated" className="mt-2 text-xs text-amber-300">
            More than {maxEntries} folders: only the first {maxEntries} are listed.
          </p>
        )}
        {(tables.length > 0 || subfolders.length > 0) && (
          <form
            className="mt-2"
            onSubmit={(e) => {
              // Enter opens the first match, so a typed fragment is enough.
              e.preventDefault()
              if (shownTables.length > 0) pickTable(shownTables[0].name)
              else if (shownFolders.length > 0) enterFolder(shownFolders[0])
            }}
          >
            <input
              type="search"
              value={tableFilter}
              onChange={(e) => setTableFilter(e.target.value)}
              placeholder={`Filter ${
                subfolders.length ? `${count(subfolders.length, 'folder')}, ` : ''
              }${count(tables.length - viewCount, noun)}${
                viewCount ? ` and ${count(viewCount, 'view')}` : ''
              }…`}
              aria-label={`Filter ${noun}s`}
              data-testid="explorer-table-filter"
              autoComplete="off"
              className="glass-input w-full px-3 py-1.5 text-sm"
            />
          </form>
        )}
        {folderRows.length > 0 && (
          // Its own scroll, so many subfolders never push the files off screen.
          <div
            data-testid="explorer-folders"
            className="mt-2 max-h-40 shrink-0 space-y-1 overflow-auto border-b border-white/10 pb-2"
          >
            {folderRows.map((f) => (
              <button
                key={f}
                type="button"
                data-testid="explorer-folder"
                title={f}
                onClick={() => enterFolder(f)}
                className="block w-full truncate rounded px-2 py-1.5 text-left text-sm text-slate-300 hover:bg-white/10"
              >
                {f === PARENT ? f : `${folderLabel(f)}/`}
              </button>
            ))}
          </div>
        )}
        {tablesError && (
          <p data-testid="explorer-tables-error" className="mt-2 text-sm text-red-300">
            {tablesError}
          </p>
        )}
        {tablesLoading ? (
          <Loading label={`Loading ${noun}s…`} testid="explorer-tables-loading" />
        ) : (
          <div className="mt-2 min-h-0 grow basis-0 space-y-1 overflow-auto">
            {shownTables.map((t) => {
              const meta = tableMeta(t)
              return (
                <Fragment key={t.name}>
                  {t === firstView && (
                    <h3
                      data-testid="explorer-views-heading"
                      className="px-2 pt-2 text-sm font-semibold text-slate-200"
                    >
                      Views
                    </h3>
                  )}
                  <div
                    className={`group flex items-center rounded hover:bg-white/10 ${
                      t.name === table ? 'bg-white/10' : ''
                    }`}
                  >
                    <button
                      type="button"
                      data-testid="explorer-table"
                      data-table={t.name}
                      title={t.name}
                      onClick={() => pickTable(t.name)}
                      className={`block min-w-0 flex-1 px-2 py-1.5 text-left text-sm ${
                        t.name === table ? 'font-medium text-indigo-200' : 'text-slate-200'
                      }`}
                    >
                      <span className="block truncate">{t.name}</span>
                      {meta && (
                        <span
                          data-testid="explorer-table-meta"
                          className="block truncate text-xs font-normal text-slate-400"
                        >
                          {meta}
                        </span>
                      )}
                    </button>
                    <CopyName name={t.name} testid="explorer-table-copy" />
                  </div>
                </Fragment>
              )
            })}
            {tables.length === 0 && !tablesError && (
              <p className="text-sm text-slate-400">No {noun}s.</p>
            )}
            {tables.length > 0 && shownTables.length === 0 && (
              <p data-testid="explorer-table-filter-empty" className="text-sm text-slate-400">
                No {noun}s match “{tableFilter.trim()}”.
              </p>
            )}
          </div>
        )}
        <div
          data-testid="explorer-sidebar-resize"
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize the tables sidebar"
          aria-valuenow={sidebarWidth}
          aria-valuemin={MIN_SIDEBAR_WIDTH}
          aria-valuemax={MAX_SIDEBAR_WIDTH}
          tabIndex={0}
          onPointerDown={(e) => {
            e.preventDefault()
            const rect = asideRef.current?.getBoundingClientRect()
            dragLeft.current = rect?.left ?? 0
            dragOffset.current = e.clientX - (rect?.right ?? e.clientX)
            dragWidth.current = sidebarWidth
            setDragging(true)
          }}
          onDoubleClick={() => resize(DEFAULT_SIDEBAR_WIDTH)}
          onKeyDown={onHandleKeyDown}
          title="Drag to resize · double-click to reset"
          className={`absolute -right-1 top-0 h-full w-2 cursor-col-resize rounded-full transition ${
            dragging ? 'bg-indigo-400/70' : 'bg-transparent hover:bg-indigo-400/40'
          } focus:outline-none focus-visible:bg-indigo-400/70`}
        />
      </aside>

      <section
        data-testid="explorer-panel"
        className="glass-panel flex min-w-0 flex-1 flex-col gap-3 p-6"
      >
        {!table ? (
          <p data-testid="explorer-hint" className="text-sm text-slate-400">
            Select {rest ? 'an' : 'a'} {noun} to browse its rows.
          </p>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2">
              {/* flex-1 + min-w-0 truncates a long name rather than wrapping
                  the pagination controls onto a second row. */}
              <div className="flex min-w-0 flex-1 items-center gap-2">
                <h2
                  data-testid="explorer-table-name"
                  title={table}
                  className="min-w-0 truncate text-lg font-semibold text-white"
                >
                  {table}
                </h2>
                {/* A folder-mode file's path from the root, for SQL on the query page. */}
                {selected?.path && (
                  <span className="flex min-w-0 items-center text-xs text-slate-400">
                    <span data-testid="explorer-table-path" className="truncate font-mono">
                      {selected.path}
                    </span>
                    <CopyName name={selected.path} testid="explorer-table-path-copy" />
                  </span>
                )}
              </div>
              <button
                type="button"
                onClick={() => page(offset)}
                disabled={busy || (rest && !request)}
                data-testid="explorer-refresh"
                aria-label="Refresh rows"
                title="Refresh rows"
                className="glass-btn px-2 py-2 text-sm"
              >
                ↻
              </button>
              <label className="text-sm text-slate-300">
                Limit
                <input
                  type="number"
                  value={limit}
                  min={1}
                  onChange={(e) => setLimit(Number(e.target.value) || 1)}
                  onBlur={() => {
                    if (limit !== appliedLimit.current) page(0)
                  }}
                  aria-label="Limit"
                  data-testid="explorer-limit"
                  className="glass-input ml-1 w-20 px-3 py-2"
                />
              </label>
              <button
                type="button"
                onClick={() => page(before.current.get(offset) ?? offset - limit)}
                disabled={busy || offset === 0}
                data-testid="explorer-prev"
                className="glass-btn px-3 py-2 text-sm"
              >
                ← Previous
              </button>
              <button
                type="button"
                onClick={nextPage}
                disabled={
                  busy ||
                  (cursorPaged && !nextCursor) ||
                  selected?.paging === 'cursor' ||
                  (rest && (!request || step === 0))
                }
                data-testid="explorer-next"
                className="glass-btn px-3 py-2 text-sm"
              >
                Next →
              </button>
              <span
                data-testid="explorer-offset"
                title={cursorPaged ? (cursor ?? '') : undefined}
                className="text-xs text-slate-400"
              >
                {cursorPaged ? cursorLabel(cursor) : `offset ${offset}`}
              </span>
            </div>

            {selected?.params && (
              <RestForm
                key={`${scope} ${table}`}
                query={selected.query}
                params={selected.params}
                initial={valuesFromUrl(window.location.search)}
                busy={busy}
                onRun={runRest}
              />
            )}
            {selected?.paging === 'cursor' && (
              <p data-testid="rest-cursor-note" className="text-xs text-slate-400">
                This API pages by cursor: only the first page shows
              </p>
            )}

            {/* Without fields (a failed describe) a condition still shows. */}
            {(fields.length > 0 || linkedWhere || where) && (
              <FieldPickers
                fields={fields}
                visibleCols={visibleCols}
                orderBy={orderBy}
                onVisibleColsChange={changeVisible}
                onOrderByChange={rest ? undefined : changeOrder}
                trailing={
                  <>
                    {hasWhere && (
                      <WhereBox
                        key={table}
                        initial={where || linkedWhere}
                        waits={linkedWhere !== ''}
                        placeholder={cypher ? "n.name = 'x'" : 'total > 100'}
                        onApply={changeWhere}
                      />
                    )}
                    {!linkedWhere && !rest && (
                      <span className="text-xs text-slate-400">(re-runs the query)</span>
                    )}
                  </>
                }
              />
            )}

            {result === null && busy && (
              <div className="flex flex-1 items-center justify-center">
                <Loading label="Loading rows…" testid="explorer-rows-loading" />
              </div>
            )}
            {result !== null && (
              <div className="relative flex min-h-0 flex-col">
                <GraphPanel
                  rows={result}
                  around={linkedAround}
                  graph={pageGraph}
                  opens={decodeView(link.get('view')) ?? (pageGraph ? 'table' : 'both')}
                  onView={(v) => setLinkParams('view', [v])}
                  first={link.get('row')}
                  aggregates={link.get('aggregate') === 'true'}
                  onAggregate={(on) => setLinkParams('aggregate', on ? ['true'] : [])}
                  table={
                    pageGraph
                      ? ({ picked, onPick }) => (
                          <ResultsTable
                            {...tableProps}
                            selectedRow={picked === null ? -1 : rowIds.indexOf(picked)}
                            onRowClick={(i) => onPick(rowIds[i])}
                            rowMark={(i) =>
                              marked?.has(rowIds[i]) && (
                                <GraphIcon label="Has linked rows" testid="qv-row-linked" />
                              )
                            }
                          />
                        )
                      : undefined
                  }
                >
                  <ResultsTable {...tableProps} />
                </GraphPanel>
                {busy && <LoadingOver label="Loading rows" testid="explorer-busy" />}
              </div>
            )}
            {error && (
              <p data-testid="explorer-error" className="text-sm text-red-300">
                {error}
              </p>
            )}
          </>
        )}
      </section>
    </div>
  )
}

export default ExplorerView
