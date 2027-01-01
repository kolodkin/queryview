import { useEffect, useMemo, useRef, useState } from 'react'

import {
  GraphPanel,
  Loading,
  planGraph,
  ResultsTable,
  Spinner,
  columnNames,
  columnTypes,
  expandShared,
  type Graph,
  type GraphPlan,
  type QueryRows,
} from '../core'
import { postJson } from './api'
import ExportImportControls from './controls/ExportImportControls'
import {
  deleteScript,
  getScript,
  listScripts,
  renameScript,
  saveScript,
  type SavedScript,
  type ScriptResult,
} from './savedScripts'
import { activeWorkspace, flushPatches, patchView, viewState } from './session'
import { useEditLock } from './sessionLock'
import {
  failedSpan,
  runSummary,
  statementRangeAt,
  type Span,
  type StatementResult,
} from './scriptRun'
import TextareaSizes from './controls/TextareaSizes'
import { SaveButton } from './controls/SaveButton'
import { announceGitSync } from './gitsync'
import { useUncommitted } from './useUncommitted'
import { textareaSizeClass } from './textareaSizes'

// A script the agent pushed (MCP push_script).
export type ScriptPush = { script: string; run: boolean }

// The run whose results are shown: its text, and whether its rows may have a
// graph to ask for (docs/specs/scripts.md, "A result as a graph").
type Ran = { id: number; script: string; rowGraph: boolean }

const NO_KEY = "no table's whole primary key is in the rows"

type ScriptsViewProps = {
  pushed: ScriptPush | null
  onPushConsumed: () => void
  remoteId: string | null
  // The connection's type: the statements split with its comments, as the server splits them.
  dialect: string
}

// The Scripts page (`/scripts`, docs/user_guide/scripts.md), mounted by the App shell only
// for a ready connection: a flat SQL textbox whose statements run as written.
// Run takes the statement under the cursor (or the selection), Run all the
// whole script; a run leaves one status line and the last statement's rows.
// The header saves the text by name; the session keeps the name shown, and its
// workspace, beside the text (`scripts: {sql, name, workspace}`), no name being
// the scratchpad.
function ScriptsView({ pushed, onPushConsumed, remoteId, dialect }: ScriptsViewProps) {
  // The text is restored from the session; results never are (docs/user_guide/session.md).
  const [sql, setSql] = useState(() => {
    const saved = viewState('scripts').sql
    return typeof saved === 'string' ? saved : ''
  })
  // The saved script shown, or null for the scratchpad.
  const [stored, setStored] = useState<SavedScript | null>(null)
  const [names, setNames] = useState<string[]>([])
  // A header request in flight (save, rename, delete, a pick, or the mount's
  // re-read): the select and buttons wait, so its result lands on the script
  // it started from.
  const [acting, setActing] = useState(() => {
    const view = viewState('scripts')
    return typeof view.name === 'string' && !!view.name && view.workspace === activeWorkspace()
  })
  const [scriptError, setScriptError] = useState<string | null>(null)
  const [results, setResults] = useState<StatementResult[] | null>(null)
  const [ran, setRan] = useState<Ran | null>(null)
  const [drawn, setDrawn] = useState<{ ran: Ran; graph: Graph | null; note: string } | null>(null)
  const asked = useRef<Ran | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [saving, setSaving] = useState(false) // the Save in flight, for its label
  const uncommitted = useUncommitted('script')
  const [rows, setRows] = useState(8)
  // The failing statement of the last run, marked red in the textbox until it
  // is clicked into. Kept with the script it was found in: an edit moves the
  // offsets, so the mark only shows while the text is still what ran.
  const [failed, setFailed] = useState<{ script: string; span: Span } | null>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const markRef = useRef<HTMLPreElement>(null)
  const runSeq = useRef(0)
  // Focus in the panel holds the edit lock (a push can't clobber typing);
  // leaving it writes the text to the session.
  const panelRef = useRef<HTMLElement>(null)
  useEditLock(panelRef, remoteId)

  function edit(next: string) {
    setSql(next)
    // Queued for the session; the write lands when the textbox is left.
    patchView('scripts', { sql: next })
  }

  const workspace = activeWorkspace()
  const name = stored?.name ?? ''
  const saved = stored !== null && stored.script === sql
  const refreshList = () => listScripts(workspace).then(setNames)

  // The script shown, written to the session at once: a header act is done.
  function showName(s: SavedScript | null) {
    setStored(s)
    patchView('scripts', { name: s?.name ?? '', workspace })
    void flushPatches()
  }

  const loadError = (e: unknown) =>
    setScriptError(e instanceof Error ? e.message : 'request failed')

  // The session's script, re-read; one deleted elsewhere, or named in another
  // workspace, leaves its text on the scratchpad.
  useEffect(() => {
    void refreshList()
    const view = viewState('scripts')
    const want = view.name
    if (typeof want !== 'string' || !want) return
    if (view.workspace !== workspace) {
      // Nothing is shown yet: only the session forgets the name.
      patchView('scripts', { name: '', workspace })
      return void flushPatches()
    }
    getScript(workspace, want)
      .then((s) => {
        // A push may have moved the page to the scratchpad meanwhile.
        if (viewState('scripts').name === want) showName(s)
      }, loadError)
      .finally(() => setActing(false))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  async function pick(next: string) {
    if (!saved && sql.trim() && !window.confirm('Replace the unsaved script text?')) return
    let s: SavedScript | null = null
    if (next) {
      setActing(true)
      try {
        s = await getScript(workspace, next)
      } catch (e) {
        return loadError(e)
      } finally {
        setActing(false)
      }
      if (!s) {
        setScriptError(`Script “${next}” no longer exists.`)
        return void refreshList()
      }
    }
    edit(s?.script ?? '')
    showName(s)
    setResults(null)
    setError(null)
    setScriptError(null)
    setFailed(null)
  }

  async function act(
    request: () => Promise<ScriptResult>,
    then: (r: ScriptResult) => Promise<void>,
  ) {
    setActing(true)
    setScriptError(null)
    try {
      const r = await request()
      if (r.ok) {
        await then(r)
        announceGitSync() // the unsynced and not-committed marks
      } else setScriptError(r.message ?? 'request failed')
    } catch (e) {
      loadError(e)
    } finally {
      setActing(false)
    }
  }

  async function save() {
    const saveAs = name || window.prompt('Save script as (name):')?.trim()
    if (!saveAs) return
    const script = { name: saveAs, script: sql, rev: name ? stored?.rev : undefined }
    setSaving(true)
    await act(
      async () =>
        !name && (await listScripts(workspace)).includes(saveAs)
          ? { ok: false, message: `A script named “${saveAs}” already exists.` }
          : saveScript(workspace, script),
      async (r) => {
        showName({ ...script, rev: r.rev })
        await refreshList()
      },
    )
    setSaving(false)
  }

  async function rename() {
    const newName = window.prompt('Rename script to:', name)?.trim()
    if (!newName || newName === name || !stored) return
    await act(
      () => renameScript(workspace, name, newName),
      async () => {
        showName({ ...stored, name: newName })
        await refreshList()
      },
    )
  }

  async function remove() {
    if (!window.confirm(`Delete script “${name}”?`)) return
    await act(
      () => deleteScript(workspace, name),
      async () => {
        showName(null)
        await refreshList()
      },
    )
  }

  // An import may overwrite the script shown: re-read it, leaving the textbox.
  async function imported() {
    await refreshList()
    if (name) setStored(await getScript(workspace, name).catch(() => null))
  }

  // The selection when there is one, else the statement under the cursor.
  function currentStatement(): Span {
    const el = inputRef.current!
    if (sql.slice(el.selectionStart, el.selectionEnd).trim()) {
      return { start: el.selectionStart, end: el.selectionEnd }
    }
    return statementRangeAt(sql, el.selectionStart, dialect) ?? { start: 0, end: 0 }
  }

  // Runs the [start, end) slice of `script` (the textbox, unless a push's text
  // hasn't reached state yet).
  async function run({ start, end }: Span, script = sql) {
    const text = script.slice(start, end)
    // No busy guard here: a push must run even mid-run (runSeq drops the stale
    // result); the buttons and shortcut guard the user's own double runs.
    if (!text.trim()) return
    const ticket = ++runSeq.current
    setBusy(true)
    setError(null)
    setFailed(null)
    try {
      const res = await postJson('/api/db/execute', { script: text })
      const data = expandShared(await res.json())
      if (ticket !== runSeq.current) return
      if (data.ok) {
        const results = (data.results ?? []) as StatementResult[]
        setResults(results)
        setRan({ id: ticket, script: text, rowGraph: data.row_graph === true })
        const span = failedSpan(text, start, results, dialect)
        setFailed(span && { script, span })
      } else {
        setError((data.message as string) ?? 'request failed')
      }
    } catch (err) {
      if (ticket !== runSeq.current) return
      setError(err instanceof Error ? err.message : 'request failed')
    } finally {
      if (ticket === runSeq.current) setBusy(false)
    }
  }

  // Apply a push once: load the text (saved to the session like an edit), then
  // run it all when asked. The ref keeps StrictMode's double mount effect from
  // running a script (writes included) twice.
  const appliedPush = useRef<ScriptPush | null>(null)
  useEffect(() => {
    if (!pushed || appliedPush.current === pushed) return
    appliedPush.current = pushed
    // Onto the scratchpad, so a later Save cannot overwrite a saved script.
    showName(null)
    edit(pushed.script)
    void flushPatches()
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (pushed.run) void run({ start: 0, end: pushed.script.length }, pushed.script)
    onPushConsumed()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pushed])

  function onKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
      e.preventDefault()
      if (busy) return
      void run(e.shiftKey ? { start: 0, end: sql.length } : currentStatement())
    }
  }

  const summary = runSummary(results ?? [])
  // The last statement run, when it returned rows: the table below. A failed
  // statement has no meta.
  const last = results?.at(-1) ?? null
  const lastRows: QueryRows | null = useMemo(
    () => (last?.meta && last.data ? { meta: last.meta, data: last.data } : null),
    [last],
  )
  // Memoized so typing in the textbox doesn't re-render the grid.
  // A Neo4j statement's nodes or relationships show as a graph beside their
  // table; a SQL one's rows show as a table until a view with a graph is picked.
  const graph = drawn && drawn.ran === ran ? drawn.graph : null
  const note = drawn && drawn.ran === ran ? drawn.note : null
  const table = useMemo(() => {
    if (!lastRows || !ran) return null
    // Once per run: `asked` also drops an answer that a later run's overtook.
    async function lookup() {
      if (!lastRows || !ran || asked.current === ran) return
      asked.current = ran
      const answer = { ran, graph: null as Graph | null, note: NO_KEY }
      try {
        const body = { script: ran.script, columns: lastRows.meta }
        const data = await (await postJson('/api/db/script-graph', body)).json()
        if (data.ok) answer.graph = planGraph(lastRows, data.graph as GraphPlan)
        else answer.note = (data.message as string) ?? 'request failed'
      } catch (err) {
        answer.note = err instanceof Error ? err.message : 'request failed'
      }
      if (asked.current === ran) setDrawn(answer)
    }
    const grid = (
      <ResultsTable
        columns={columnNames(lastRows)}
        rows={lastRows.data}
        types={columnTypes(lastRows)}
        shownIdx={lastRows.meta.map((_, i) => i)}
        testid="scripts-output"
        dimmed={busy}
      />
    )
    const asks = ran.rowGraph && lastRows.data.length > 0
    const missing = note ? (
      <p data-testid="scripts-no-graph" role="status" className="text-sm text-slate-400">
        No graph: {note}
      </p>
    ) : (
      <Loading label="Looking for a graph…" />
    )
    return (
      <GraphPanel
        // A SQL result opens on its table, whatever view the one before was left on.
        key={asks ? ran.id : 'rows'}
        rows={lastRows}
        dimmed={busy}
        graph={graph}
        missing={asks ? missing : undefined}
        onView={asks ? (v) => v !== 'table' && void lookup() : undefined}
        opens={asks ? 'table' : 'both'}
        table={graph ? () => grid : undefined}
      >
        {grid}
      </GraphPanel>
    )
  }, [lastRows, ran, graph, note, busy])
  const mark = failed && failed.script === sql && rows > 0 ? failed.span : null

  return (
    <div data-testid="scripts-page" className="viewport-page flex w-full flex-col">
      <div className="mb-6 flex flex-wrap items-center justify-center gap-3">
        <h1 className="text-3xl font-bold tracking-tight text-white [text-shadow:0_2px_30px_rgba(129,140,248,0.45)]">
          Scripts
        </h1>
        <select
          data-testid="script-select"
          aria-label="Scripts"
          value={name}
          onChange={(e) => void pick(e.target.value)}
          disabled={acting}
          className="glass-input min-w-48 px-3 py-2 text-sm"
        >
          <option value="">New script</option>
          {names.map((n) => (
            <option key={n} value={n}>
              {n}
            </option>
          ))}
        </select>
        <SaveButton
          testid="script-save"
          saving={saving}
          saved={saved && !uncommitted(name)}
          disabled={acting || !sql.trim()}
          onClick={() => void save()}
        />
        <button
          type="button"
          data-testid="script-rename"
          onClick={() => void rename()}
          disabled={acting || !name}
          className="glass-btn px-3 py-2 text-sm font-medium"
        >
          Rename
        </button>
        <button
          type="button"
          data-testid="script-delete"
          onClick={() => void remove()}
          disabled={acting || !name}
          className="glass-btn px-3 py-2 text-sm font-medium"
        >
          Delete
        </button>
        <ExportImportControls
          kind="script"
          name={name}
          disabled={acting}
          onImported={() => void imported().catch(loadError)}
        />
      </div>
      <section ref={panelRef} className="glass-panel flex grow flex-col gap-3 p-6">
        <TextareaSizes rows={rows} onChange={setRows} testid="scripts-size" />
        {/* The mark is a transparent twin of the textarea laid over it (same
            font, padding, border, wrapping, scroll) with only the failing
            statement painted, so it lands on the same glyphs. */}
        <div className="relative">
          <textarea
            ref={inputRef}
            value={sql}
            onChange={(e) => edit(e.target.value)}
            onFocus={() => setFailed(null)}
            onClick={() => setFailed(null)}
            onKeyDown={onKeyDown}
            onScroll={(e) => {
              if (markRef.current) markRef.current.scrollTop = e.currentTarget.scrollTop
            }}
            aria-label="SQL script"
            data-testid="scripts-input"
            rows={rows || 1}
            spellCheck={false}
            placeholder={'CREATE TABLE …;\nINSERT INTO …;\nSELECT …'}
            className={`glass-input w-full px-3 font-mono text-sm ${textareaSizeClass(rows)}`}
          />
          {mark && (
            <pre
              ref={markRef}
              aria-hidden="true"
              className="pointer-events-none absolute inset-0 overflow-hidden whitespace-pre-wrap break-words border border-transparent px-3 py-2 font-mono text-sm text-transparent"
            >
              {sql.slice(0, mark.start)}
              <mark
                data-testid="scripts-failed-mark"
                className="rounded bg-red-500/15 text-red-300"
              >
                {sql.slice(mark.start, mark.end)}
              </mark>
              {sql.slice(mark.end)}
            </pre>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void run(currentStatement())}
            disabled={busy || !sql.trim()}
            data-testid="scripts-run-current"
            title="Run the statement under the cursor, or the selection (Ctrl/⌘+Enter)"
            className="glass-btn-primary px-4 py-2 font-semibold"
          >
            ▶ Run
          </button>
          <button
            type="button"
            onClick={() => void run({ start: 0, end: sql.length })}
            disabled={busy || !sql.trim()}
            data-testid="scripts-run-all"
            title="Run every statement, in order (Ctrl/⌘+Shift+Enter)"
            className="glass-btn px-3 py-2 text-sm font-medium"
          >
            ▶▶ Run all
          </button>
          {busy && (
            <span data-testid="scripts-busy" role="status" aria-label="Running">
              <Spinner />
            </span>
          )}
          <span className="text-xs text-slate-400">
            Separate statements with <code className="font-mono">;</code>. Run all stops at the
            first error.
          </span>
        </div>
        {scriptError && (
          <p data-testid="script-error" className="text-sm text-red-300">
            {scriptError}
          </p>
        )}
        {error && (
          <p data-testid="scripts-error" className="text-sm text-red-300">
            {error}
          </p>
        )}
        {results !== null && (
          <p
            data-testid="scripts-status"
            data-ok={summary.ok}
            className={`text-sm ${summary.ok ? 'text-slate-400' : 'text-red-300'}`}
          >
            {summary.text}
          </p>
        )}
        {table}
      </section>
    </div>
  )
}

export default ScriptsView
