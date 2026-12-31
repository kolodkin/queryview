import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import {
  DashboardFrame,
  SEARCH_TEXT,
  answerSnapshot,
  entryQuery,
  upgradeQueries,
  federate,
  federatedRows,
  isFederated,
  unfederate,
  withConnection,
  withQuery,
  answerWidget,
  expandShared,
  listenToFrame,
  markedRuns,
  requestSnapshot,
  valuesOf,
  widgetPage,
  widgetQueryNames,
  queriesToRun,
  frameStatus,
  withKeptText,
  withoutFailed,
  withoutUnchangedWorkspace,
  type DashboardResults,
  type FederatedConnection,
  type FrameStatus,
  type PendingSnapshot,
  type QueryEntry,
  type ResolvedParam,
  type WidgetPost,
} from '../core'
import ExportImportControls from './controls/ExportImportControls'
import GitSyncControls from './controls/GitSyncControls'
import { apiFetch, postJson } from './api'
import { CopyName } from './controls/CopyName'
import { SaveButton } from './controls/SaveButton'
import DashboardSqlPanel from './DashboardSqlPanel'
import { announceGitSync, onGitSync } from './gitsync'
import { useUncommitted } from './useUncommitted'
import { activeWorkspace, patchView, viewState } from './session'
import { queryViewHtml, sharedPost } from './widgetHost'
import { fetchConnections } from './savedConnections'

// An unfederated dashboard's queries are SQL strings, run on the viewing
// session's connection; a federated one's name each query's connection
// (core/dashboard/entries.ts).
export type DashboardPush = {
  name: string
  html: string
  queries: Record<string, QueryEntry>
  // Selector specs (docs/user_guide/dashboard_authoring.md, "Dashboard parameters").
  params?: unknown[]
}

type DashboardSummary = { name: string; updated_at: number; error: string | null }

// Not connected / no database: say what to do, not what went wrong.
function runError(data: { reason?: string; message?: string }): string {
  if (data.reason === 'no-session') return 'Connect to a database to run this dashboard.'
  if (data.reason === 'no-database') return 'Select a database to run this dashboard.'
  return data.message ?? 'Failed to run queries.'
}

// `connections` comes with a federated run, failed or not: the pill's rows.
type RunReply = {
  connections?: FederatedConnection[]
  query_status?: FrameStatus['queryStatus']
} &
  // `warning` names the params the backend left out as malformed; the rest still ran.
  (
    | { ok: true; results: DashboardResults; params: ResolvedParam[]; warning?: string }
    // `params` survives a failing query, so the page keeps its selectors.
    | { ok: false; message: string; params?: ResolvedParam[]; warning?: string }
  )

// Run a dashboard's query templates on the session's connection, or a
// federated one's on the connections they name. The backend
// resolves the selectors from `values`, substitutes, and holds back a query
// still waiting on a choice (`default: none`); shared by the load, set-params
// and Execute.
async function runDashboard(
  queries: Record<string, QueryEntry>,
  params: unknown[] | undefined,
  values: Record<string, string>,
): Promise<RunReply> {
  // Nothing to resolve or run (a page of widgets alone): no request, so it
  // still renders in a disconnected session.
  if (!params?.length && !Object.keys(queries).length) return { ok: true, results: {}, params: [] }
  try {
    const res = await postJson('/api/runqueries', { queries, params: params ?? [], values })
    const data = expandShared(await res.json().catch(() => ({})))
    const resolved = data.params as ResolvedParam[] | undefined
    const warning = typeof data.warning === 'string' ? data.warning : undefined
    const connections = data.connections as FederatedConnection[] | undefined
    const query_status = data.query_status as RunReply['query_status']
    if (!res.ok || !data.ok)
      return {
        ok: false,
        message: runError(data),
        params: resolved,
        warning,
        connections,
        query_status,
      }
    return {
      ok: true,
      connections,
      query_status,
      results: (data.results ?? {}) as DashboardResults,
      params: resolved ?? [],
      warning,
    }
  } catch {
    return { ok: false, message: 'Failed to run queries.' }
  }
}

const NEW_QUERY_HTML = queryViewHtml('main')

// The session view holding the unsaved New query draft, so it survives leaving
// the page and a reload (docs/user_guide/session.md).
const VIEW = 'dashboard'

// The draft the session remembers, when the page opens without a dashboard.
function restoredDraft(params: URLSearchParams): DashboardPush | null {
  if (params.has('name') || params.has('new')) return null
  const d = viewState(VIEW).draft as
    { html?: unknown; queries?: unknown; params?: unknown } | null | undefined
  if (!d || typeof d.html !== 'string' || !d.queries || typeof d.queries !== 'object') return null
  const queries = upgradeQueries(d.queries as Record<string, QueryEntry>)
  return { name: '', html: d.html, queries, params: Array.isArray(d.params) ? d.params : [] }
}

// A query a <qv-select-view> names is the widget's alone: it runs per widget,
// paged, so it is left out of the up-front run and of `window.queries`.
function withoutWidgetQueries(
  queries: Record<string, QueryEntry>,
  html: string,
): Record<string, QueryEntry> {
  const owned = new Set(widgetQueryNames(html))
  return Object.fromEntries(Object.entries(queries).filter(([name]) => !owned.has(name)))
}

// The dashboard page (`/dashboard?name=x`). Picks a saved dashboard (dropdown or
// `?name=`), runs its queries via /api/runqueries (which resolves its params)
// on the session's connection and selected database, and renders the agent HTML in a
// sandboxed iframe with results as `window.queries` and selectors as
// `window.params`. A pushed dashboard renders without a refetch.
function DashboardView({
  pushed,
  onPushConsumed,
  runOn,
  remoteId = null,
  activeConnection = null,
  onFederated,
  rerunNonce = 0,
}: {
  pushed?: DashboardPush | null
  onPushConsumed?: () => void
  // The session's connection and database; a change re-runs the queries.
  runOn?: string | null
  // The armed remote session, for the query popup's edit lock.
  remoteId?: string | null
  // The session's connection name: what Federated gives every query.
  activeConnection?: string | null
  // A federated dashboard's connections for the shell's pill (names, then
  // the last full run's statuses); null for an unfederated one or none.
  onFederated?: (connections: (FederatedConnection | string)[] | null) => void
  // Bumped by the shell after an Unlock: re-run, as Execute with nothing edited.
  rerunNonce?: number
}) {
  const [searchParams, setSearchParams] = useSearchParams()
  const name = searchParams.get('name') ?? ''

  const [dashboards, setDashboards] = useState<DashboardSummary[]>([])
  // In a repo, a dashboard whose files no commit holds is marked in the picker
  // (docs/user_guide/gitsync.md#restore).
  const uncommitted = useUncommitted('dashboard')
  // The files' content as each dashboard was last loaded or saved here: sent
  // with a Save, which is refused when they changed on disk since.
  const revs = useRef<Record<string, string | undefined>>({})
  // Captured locally so consuming the shell push doesn't re-trigger resolve.
  const [localPush, setLocalPush] = useState<DashboardPush | null>(() =>
    restoredDraft(searchParams),
  )
  const [active, setActive] = useState<DashboardPush | null>(null)
  const [results, setResults] = useState<DashboardResults | null>(null)
  // Resolved selectors at load; later changes live in the frame (window.params).
  const [params, setParams] = useState<ResolvedParam[]>([])
  // The selectors as last resolved (load or set-params): what a widget's
  // query is substituted with.
  const resolvedRef = useRef<ResolvedParam[]>([])
  const rerunQueue = useRef<Promise<unknown>>(Promise.resolve())
  const frameRef = useRef<HTMLIFrameElement>(null)
  // The query popup's results frame, answered like the dashboard's own.
  const popupFrameRef = useRef<HTMLIFrameElement>(null)
  // A Snapshot waiting for the frame's serialized document.
  const snapshotRef = useRef<PendingSnapshot | null>(null)
  // The SQL as last run (load or Execute). The frame's widgets and param
  // re-runs use this, so a half-typed edit in the query popup never runs.
  const executedRef = useRef<Record<string, QueryEntry>>({})
  // A kind or connection change since the last run: Execute re-runs everything.
  const rerunAllRef = useRef(false)
  // The instance's connection names, for the query popup's drop-down.
  const [connectionList, setConnectionList] = useState<string[]>([])
  // The page-query results the frame holds as `window.queries`.
  const shownRef = useRef<DashboardResults>({})
  // The frame's window.queryStatus and window.connections, kept as results are.
  const statusRef = useRef<FrameStatus>(frameStatus({}))
  // The open dashboard with unsaved SQL-panel edits, or null.
  const editedRef = useRef<DashboardPush | null>(null)
  // The object last known to equal the store's copy: Save has nothing to
  // write while `active` is it.
  const savedRef = useRef<DashboardPush | null>(null)
  const [showSql, setShowSql] = useState(false)
  // Bumped per load, keying the frame: a draft reloads from memory with the
  // same HTML and results, which alone would leave the old frame (and its
  // widgets' rows from the previous database) in place.
  const [loadSeq, setLoadSeq] = useState(0)
  const [error, setError] = useState<string | null>(null)
  // The malformed params the load left out: a standing fact about the
  // dashboard, not the outcome of an action, so it is set once per load.
  const [warning, setWarning] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  // Bumped after a git restore to re-trigger the load effect below without
  // otherwise changing its dependencies.
  const [reloadNonce, setReloadNonce] = useState(0)

  // Refetch the dropdown list (also used after a Save to surface a new name).
  async function loadDashboards() {
    try {
      const d = await (
        await apiFetch(`/api/dashboards?workspace=${encodeURIComponent(activeWorkspace())}`)
      ).json()
      setDashboards((d.dashboards ?? []) as DashboardSummary[])
    } catch {
      /* non-fatal; keep the last list */
    }
  }

  // One Save / Rename / Delete request: errors go to the banner; on success
  // the dropdown and the git marks refresh, then `done`.
  async function runAction(
    request: () => Promise<Response>,
    failure: string,
    done: (data: { rev?: string }) => void,
  ) {
    setSaving(true)
    setError(null)
    try {
      const res = await request()
      const data = await res.json().catch(() => ({}))
      if (!res.ok || !data.ok) {
        setError(data.message ?? failure)
        return
      }
      announceGitSync()
      await loadDashboards()
      done(data)
    } catch {
      setError(failure)
    } finally {
      setSaving(false)
    }
  }

  // User-only persist: an agent push renders a draft; this Save writes the
  // currently-active dashboard (draft or loaded) to the store.
  async function save() {
    if (!active) return
    // An agent's new draft arrives unnamed: naming it is the user's.
    const saveAs = active.name || window.prompt('Save dashboard as (name):')?.trim()
    if (!saveAs) return
    if (!active.name && dashboards.some((d) => d.name === saveAs)) {
      setError(`A dashboard named “${saveAs}” already exists.`)
      return
    }
    const request = () =>
      postJson('/api/dashboards', {
        name: saveAs,
        html: active.html,
        queries: active.queries,
        params: active.params ?? [],
        rev: active.name ? revs.current[active.name] : undefined,
        workspace: activeWorkspace(),
      })
    await runAction(request, 'Failed to save dashboard.', (data) => {
      revs.current[saveAs] = data.rev
      if (active.name) {
        savedRef.current = active
        return
      }
      // Same object in both: the reload under the new name keeps running
      // the SQL as last executed, not an unexecuted edit just saved.
      const saved = { ...active, name: saveAs }
      savedRef.current = saved
      editedRef.current = saved
      setLocalPush(saved)
      patchView(VIEW, { draft: null })
      setSearchParams({ name: saveAs })
    })
  }

  // Rename the open saved dashboard; unsaved SQL-panel edits move with it.
  // A taken name is the server's 409.
  async function rename() {
    if (!active?.name) return
    const newName = window.prompt('Rename dashboard to:', active.name)?.trim()
    if (!newName || newName === active.name) return
    const request = () =>
      postJson(`/api/dashboards/${encodeURIComponent(active.name)}/rename`, {
        new_name: newName,
        workspace: activeWorkspace(),
      })
    await runAction(request, 'Failed to rename dashboard.', () => {
      revs.current[newName] = revs.current[active.name]
      const renamed = { ...active, name: newName }
      if (editedRef.current) editedRef.current = renamed
      else savedRef.current = renamed
      setLocalPush(renamed)
      setSearchParams({ name: newName })
    })
  }

  async function remove() {
    if (!active?.name || !window.confirm(`Delete dashboard “${active.name}”?`)) return
    const url = `/api/dashboards/${encodeURIComponent(active.name)}?workspace=${encodeURIComponent(activeWorkspace())}`
    await runAction(
      () => apiFetch(url, { method: 'DELETE' }),
      'Failed to delete dashboard.',
      () => {
        reopen(null)
        setSearchParams({})
      },
    )
  }

  // `/dashboard?new` opens a New query draft.
  useEffect(() => {
    if (!searchParams.has('new')) return
    newQuery('', true)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams])

  // A sync may have brought dashboards in.
  useEffect(() => onGitSync(() => void loadDashboards()), [])

  // Load the dropdown list; refresh on each push so a new dashboard appears.
  useEffect(() => {
    let cancelled = false
    apiFetch(`/api/dashboards?workspace=${encodeURIComponent(activeWorkspace())}`)
      .then((r) => r.json())
      .then((d) => {
        if (!cancelled) setDashboards((d.dashboards ?? []) as DashboardSummary[])
      })
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [pushed])

  // Capture a pushed dashboard and release it from the shell.
  useEffect(() => {
    if (pushed) {
      reopen(pushed)
      onPushConsumed?.()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pushed])

  // Resolve the selected dashboard (pushed payload if it matches, else the store),
  // then run its queries. Fail-fast: a non-2xx /api/runqueries response surfaces
  // as a dashboard-level error and renders no iframe.
  useEffect(() => {
    let cancelled = false

    // The selected dashboard; returns null (and sets an error) if it can't load.
    async function loadDashboard(): Promise<DashboardPush | null> {
      // Edits belong to the dashboard they were made on.
      if (editedRef.current && editedRef.current.name !== name) editedRef.current = null
      if (editedRef.current) return editedRef.current
      if (localPush && localPush.name === name) return localPush
      try {
        const res = await fetch(
          `/api/dashboards/${encodeURIComponent(name)}?workspace=${encodeURIComponent(activeWorkspace())}`,
        )
        if (!res.ok) {
          const why = res.status === 422 ? (await res.json()).message : 'not found'
          if (!cancelled) setError(`Dashboard “${name}”: ${why}.`)
          return null
        }
        const loaded = (await res.json()) as DashboardPush & { rev?: string }
        revs.current[name] = loaded.rev
        savedRef.current = loaded
        return savedRef.current
      } catch {
        if (!cancelled) setError('Failed to load dashboard.')
        return null
      }
    }

    async function resolve() {
      setError(null)
      setWarning(null)
      setResults(null)
      setActive(null)
      // No dashboard on screen: the session's own pill again.
      if (!name && localPush?.name !== '') return onFederated?.(null)

      const dash = await loadDashboard()
      if (cancelled) return
      if (!dash) return onFederated?.(null)
      setActive(dash)
      // A reload with unexecuted edits (a database switch) keeps them in the
      // editor and re-runs the SQL as last executed.
      if (dash !== editedRef.current) executedRef.current = dash.queries
      const executed = executedRef.current
      report(executed, dash)

      setLoading(true)
      try {
        const r = await runDashboard(withoutWidgetQueries(executed, dash.html), dash.params, {})
        if (cancelled) return
        report(executed, dash, r)
        if (r.ok) {
          setParams(r.params)
          resolvedRef.current = r.params
          setResults(r.results)
          shownRef.current = r.results
          statusRef.current = frameStatus(r)
          setLoadSeq((n) => n + 1)
        } else setError(r.message)
        setWarning(r.warning ?? null)
      } finally {
        if (!cancelled) setLoading(false)
      }
    }

    void resolve()
    return () => {
      cancelled = true
    }
    // report reads only its arguments and the shell's setter.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [name, localPush, runOn, reloadNonce])

  // Re-run the open dashboard's own queries, as last executed, and build the
  // message the frame expects. `values` are fresh selections to resolve; null
  // keeps the current ones (the SQL changed, not the params).
  // `only` limits the run to those queries (the ones Execute changed); the
  // frame keeps the rest, and only widgets over those re-query.
  // One at a time, in the order asked: a re-run starts from what the one
  // before it resolved (a typed text), and the frame gets the answers in order.
  function rerun(
    dash: DashboardPush,
    values: Record<string, string> | null,
    only: string[] | null = null,
  ): Promise<Record<string, unknown> | null> {
    // Null once the dashboard was switched: a run whose turn comes after that
    // would overwrite the new one's refs, and its answer is for a frame now gone.
    const frame = frameRef.current
    const run = async () => {
      if (frameRef.current !== frame) return null
      return rerunNow(dash, values, only, frame)
    }
    const answer = rerunQueue.current.then(run, run)
    rerunQueue.current = answer
    return answer
  }

  async function rerunNow(
    dash: DashboardPush,
    values: Record<string, string> | null,
    limitTo: string[] | null,
    frame: HTMLIFrameElement | null,
  ): Promise<Record<string, unknown> | null> {
    // Fresh selections, with any text the page left out; else the current ones.
    const resolved = resolvedRef.current
    const sent = withoutUnchangedWorkspace(
      values ? withKeptText(values, resolved) : valuesOf(resolved),
      resolved,
    )
    const executed = executedRef.current
    const only = queriesToRun(limitTo, resolved, isFederated(executed, dash.params))
    const queries = only ? Object.fromEntries(only.map((n) => [n, executed[n]])) : executed
    const r = await runDashboard(withoutWidgetQueries(queries, dash.html), dash.params, sent)
    // The page was left or the dashboard switched meanwhile (its iframe is gone).
    if (frameRef.current !== frame) return null
    report(executed, dash, r)
    if (r.params) resolvedRef.current = r.params
    statusRef.current = frameStatus(r)
    if (!r.ok) {
      shownRef.current = withoutFailed(shownRef.current, statusRef.current.queryStatus)
      return {
        type: 'params-results',
        ok: false,
        message: r.message,
        results: shownRef.current,
        params: r.params ?? [],
        ...statusRef.current,
      }
    }
    // Replaced whole in the frame: keep what this run left alone.
    const kept = only
      ? Object.fromEntries(Object.entries(shownRef.current).filter(([n]) => !only.includes(n)))
      : {}
    shownRef.current = { ...kept, ...r.results }
    return {
      type: 'params-results',
      ok: true,
      results: shownRef.current,
      params: r.params,
      queries: only,
      ...statusRef.current,
    }
  }

  // An edit in the query popup. Kept in a ref too, so a reload (a database
  // switch) keeps it in the editor; nothing runs it until Execute.
  function editQuery(query: string, sql: string) {
    if (!active) return
    edit({
      ...active,
      queries: { ...active.queries, [query]: withQuery(active.queries[query], sql) },
    })
  }

  function edit(next: DashboardPush) {
    editedRef.current = next
    setActive(next)
    // Queued; written when the query popup is left (its edit lock flushes).
    if (!next.name) {
      const { html, queries, params } = next
      patchView(VIEW, { draft: { html, queries, params } })
    }
  }

  // The query popup's connection drop-down.
  function setConnection(query: string, connection: string) {
    if (!active) return
    rerunAllRef.current = true
    const queries = {
      ...active.queries,
      [query]: withConnection(active.queries[query], connection),
    }
    edit({ ...active, queries })
  }

  // The Federated checkbox: the whole dashboard changes kind, on the session's
  // connection, else the instance's first.
  function setFederated(on: boolean) {
    if (!active) return
    const params = active.params ?? []
    const connection = activeConnection ?? connectionList[0]
    if (on && !connection) return
    rerunAllRef.current = true
    const next = on
      ? federate(active.queries, params, connection)
      : unfederate(active.queries, params)
    edit({ ...active, ...next })
  }

  // The pill's connections for `queries` as run, with `r`'s statuses once it answered.
  function report(queries: Record<string, QueryEntry>, dash: DashboardPush, r?: RunReply) {
    const rows = federatedRows(queries, dash.params ?? [], r?.connections)
    onFederated?.(isFederated(queries, dash.params ?? []) ? rows : null)
  }
  useEffect(() => () => onFederated?.(null), [onFederated])

  useEffect(() => {
    if (!showSql) return
    let live = true
    fetchConnections()
      .then((list) => live && setConnectionList(list.map((c) => c.name)))
      .catch(() => {})
    return () => {
      live = false
    }
  }, [showSql])

  // Execute from the query popup: post into the live frame rather than rebuild
  // it, so the page keeps its state; its widgets re-query on the same message.
  async function execute() {
    if (!active) return
    const before = executedRef.current
    const changed = Object.keys(active.queries).filter((n) => active.queries[n] !== before[n])
    executedRef.current = active.queries
    const only = changed.length && !rerunAllRef.current ? changed : null
    rerunAllRef.current = false
    await refresh(active, only)
  }

  // Re-run `only` of the executed queries, or all of them, into the live frame.
  async function refresh(dash: DashboardPush, only: string[] | null) {
    const frame = frameRef.current
    if (!frame) {
      setReloadNonce((n) => n + 1)
      return
    }
    // Nothing edited: Execute refreshes everything.
    const answer = await marked(() => rerun(dash, null, only))
    // The page keeps its last results; the failure shows above it.
    if (answer) setError(answer.ok ? null : String(answer.message))
  }

  // After an Unlock in the shell: the queries as last executed, all of them.
  const firstNonce = useRef(rerunNonce)
  useEffect(() => {
    if (rerunNonce !== firstNonce.current && active) void refresh(active, null)
    // Only the nonce asks; `active` is read as it is then.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rerunNonce])

  // A re-run's results go to the dashboard's frame and the query popup's at
  // the same moment: their tables re-query on it, and an identical page they
  // both show runs once (widgetHost.ts).
  const [marked] = useState(() => markedRuns(() => [frameRef.current, popupFrameRef.current]))

  // Download the dashboard as one static HTML file (docs/user_guide/dashboard.md).
  function snapshot() {
    if (active) requestSnapshot(frameRef, active.name || 'dashboard', snapshotRef, setError)
  }

  // Open `push` in place of the current dashboard (null: the store's copy of
  // the selected one), dropping unsaved edits and the remembered draft.
  function reopen(push: DashboardPush | null) {
    editedRef.current = null
    setLocalPush(push)
  }

  // Unsaved scratch: one widget over one query, the query popup open.
  function newQuery(sql = '', replace = false) {
    reopen({
      name: '',
      html: NEW_QUERY_HTML,
      queries: { main: sql },
      params: [],
    })
    patchView(VIEW, { draft: { html: NEW_QUERY_HTML, queries: { main: sql } } })
    // From `?new`, replace it: Back must not land on it and reset the draft.
    setSearchParams({}, { replace })
    setShowSql(true)
  }

  // Answer the open dashboard's frame: its setParams (values only), its
  // widgets and its snapshot. The SQL is the dashboard's own, substituted by
  // the backend, so the page never issues SQL of its own.
  useEffect(() => {
    if (!active) return
    const params = active.params ?? []
    // Run or describe one of this dashboard's queries with the current selections.
    const post: WidgetPost = async (kind, req) => {
      if (req.type === 'widget-options') {
        // A search param's own options_query, the typed text one more text param.
        const p = (params as Record<string, unknown>[]).find((o) => o?.name === req.param)
        if (!p?.search) return { ok: false, message: `Unknown search param “${req.param}”` }
        return sharedPost(runOn ?? '', '/api/db/query', {
          query: p.options_query,
          connection: p.connection,
          database: p.database,
          params: [...params, { name: SEARCH_TEXT, kind: 'text' }],
          values: { ...valuesOf(resolvedRef.current), [SEARCH_TEXT]: req.text },
          ...widgetPage(req),
        })
      }
      // hasOwn: a name like `constructor` must not find Object's own.
      if (!Object.hasOwn(executedRef.current, req.query))
        return { ok: false, message: `Unknown query “${req.query}”` }
      const entry = executedRef.current[req.query]
      const query = entryQuery(entry)
      if (!query.trim()) return { ok: false, message: 'Enter a query.' }
      // A federated query pages on its own connection.
      const on =
        typeof entry === 'string'
          ? {}
          : { connection: entry.connection, database: entry.database, when: entry.when }
      const body = {
        query,
        ...on,
        params,
        values: valuesOf(resolvedRef.current),
        ...widgetPage(req),
      }
      // Shared: the same page asked for by both frames runs once.
      return sharedPost(runOn ?? '', `/api/db/${kind}`, body)
    }
    // The dashboard's frame and the query popup's are answered alike.
    return listenToFrame(
      () => [frameRef.current, popupFrameRef.current],
      {
        onSnapshot: (snap, frame) => answerSnapshot(snapshotRef, snap, frame),
        onWidget: (req) => answerWidget(req, post, setError),
        onSetParams: (values) => rerun(active, values),
      },
      marked,
    )
    // rerun reads only refs beyond its arguments.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, runOn])

  return (
    // mt clears the floating header when the page is taller than the window.
    <div className="mt-10 w-full" data-testid="dashboard-view">
      <div className="mb-4 flex items-center justify-center gap-3">
        <h1 className="text-2xl font-bold tracking-tight text-white [text-shadow:0_2px_30px_rgba(129,140,248,0.45)]">
          Dashboards
        </h1>
        <select
          data-testid="dashboard-select"
          aria-label="Dashboards"
          value={name}
          onChange={(e) => {
            const next = e.target.value
            // Leaving a dashboard drops its unsaved state: the store is what
            // a pick opens.
            reopen(null)
            patchView(VIEW, { draft: null })
            if (next) setSearchParams({ name: next })
            else setSearchParams({})
          }}
          className="glass-input min-w-48 px-3 py-2 text-sm"
        >
          <option value="">Select a dashboard…</option>
          {name !== '' && !dashboards.some((d) => d.name === name) && (
            <option value={name}>{name}</option>
          )}
          {dashboards.map((d) => (
            <option key={d.name} value={d.name}>
              {d.name}
              {d.error ? ` · ${d.error}` : uncommitted(d.name) ? ' · not committed' : ''}
            </option>
          ))}
        </select>
        {active?.name && <CopyName name={active.name} testid="dashboard-copy" />}
        <SaveButton
          testid="dashboard-save"
          saving={saving}
          saved={!!active && active === savedRef.current && !uncommitted(active.name)}
          disabled={!active}
          onClick={() => void save()}
        />
        <button
          type="button"
          data-testid="dashboard-rename"
          onClick={() => void rename()}
          disabled={!active?.name || saving}
          className="glass-btn px-3 py-2 text-sm font-medium"
        >
          Rename
        </button>
        <button
          type="button"
          data-testid="dashboard-delete"
          onClick={() => void remove()}
          disabled={!active?.name || saving}
          className="glass-btn px-3 py-2 text-sm font-medium"
        >
          Delete
        </button>
        <button
          type="button"
          data-testid="dashboard-edit-queries"
          onClick={() => setShowSql(true)}
          disabled={!active}
          className="glass-btn px-3 py-2 text-sm font-medium"
        >
          Edit queries
        </button>
        <GitSyncControls
          kind="dashboard"
          name={name}
          disabled={!name}
          changed={uncommitted(name)}
          onRestored={() => {
            void loadDashboards()
            reopen(null)
            setReloadNonce((n) => n + 1)
          }}
        />
        <ExportImportControls
          kind="dashboard"
          name={name}
          onImported={() => {
            // The imported file may carry any dashboard name: refresh the
            // dropdown, and re-load the open one in case it was overwritten.
            void loadDashboards()
            reopen(null)
            setReloadNonce((n) => n + 1)
          }}
        />
        <button
          type="button"
          data-testid="dashboard-snapshot"
          onClick={snapshot}
          disabled={!active || loading}
          title="Download this dashboard as a static HTML file"
          className="glass-btn px-3 py-2 text-sm font-medium"
        >
          Snapshot
        </button>
      </div>

      {showSql && active && (
        <DashboardSqlPanel
          queries={active.queries}
          federated={isFederated(active.queries, active.params ?? [])}
          onFederated={setFederated}
          onConnection={setConnection}
          connections={connectionList}
          onChange={editQuery}
          onExecute={() => void execute()}
          onClose={() => setShowSql(false)}
          remoteId={remoteId}
          frameRef={popupFrameRef}
          loadSeq={loadSeq}
        />
      )}

      {!name && !active && (
        <p className="text-center text-sm text-slate-400" data-testid="dashboard-empty">
          {dashboards.length
            ? 'Pick a dashboard to view it.'
            : 'No dashboards yet. An agent can create one with the push_dashboard tool.'}
        </p>
      )}

      {warning && (
        <p
          className="rounded-xl border border-amber-400/40 bg-amber-500/10 px-4 py-3 text-center text-sm text-amber-200"
          data-testid="dashboard-warning"
        >
          {warning}
        </p>
      )}

      {error && (
        <p
          className="rounded-xl border border-red-400/40 bg-red-500/10 px-4 py-3 text-center text-sm text-red-200"
          data-testid="dashboard-error"
        >
          {error}
        </p>
      )}

      {!error && loading && !(active && results) && (
        <p className="text-center text-sm text-slate-400" data-testid="dashboard-loading">
          Running queries…
        </p>
      )}

      {active && results && (
        <DashboardFrame
          key={loadSeq}
          ref={frameRef}
          html={active.html}
          results={results}
          params={params}
          status={statusRef.current}
        />
      )}
    </div>
  )
}

export default DashboardView
