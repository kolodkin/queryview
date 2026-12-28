import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import { CopyName } from './controls/CopyName'
import { SaveButton } from './controls/SaveButton'
import { announceGitSync } from './gitsync'
import { useUncommitted } from './useUncommitted'
import ExportImportControls from './controls/ExportImportControls'
import TextareaSizes from './controls/TextareaSizes'
import {
  NEW_HOOK,
  deleteHook,
  getHook,
  listHooks,
  parseEnv,
  parseEvery,
  renameHook,
  runHook,
  saveHook,
  type Hook,
  type HookPush,
  type HookResult,
  type LastRun,
} from './hooks'
import { activeWorkspace } from './session'
import { useEditLock } from './sessionLock'
import { textareaSizeClass } from './textareaSizes'
import { timeAgo } from '../core/timeAgo'

// How often a shown saved hook is re-read for the schedule's last run.
const POLL_MS = 5000

// The Hooks page (`/hooks`, docs/user_guide/hooks.md): the workspace's hooks,
// one shown at a time, named by `?name=`. A new hook is a draft held in page
// state only, until Save names it.
type HooksViewProps = {
  remoteId: string | null
  pushed: HookPush | null
  onPushConsumed: () => void
}

function HooksView({ remoteId, pushed, onPushConsumed }: HooksViewProps) {
  const [hooks, setHooks] = useState<Hook[]>([])
  // The saved hook shown, or null for a new draft.
  const [stored, setStored] = useState<Hook | null>(null)
  const [script, setScript] = useState(NEW_HOOK.script)
  const [everyText, setEveryText] = useState(String(NEW_HOOK.every))
  const [envText, setEnvText] = useState('')
  const [lastRun, setLastRun] = useState<LastRun | null>(null)
  const [ran, setRan] = useState<HookResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [saving, setSaving] = useState(false) // the Save in flight, for its label
  const uncommitted = useUncommitted('hook')
  const [error, setError] = useState<string | null>(null)
  const [rows, setRows] = useState(12)
  const [searchParams, setSearchParams] = useSearchParams()
  const urlName = searchParams.get('name') ?? ''
  const panelRef = useRef<HTMLElement>(null)
  useEditLock(panelRef, remoteId)

  const workspace = activeWorkspace()
  const name = stored?.name ?? ''
  const every = parseEvery(everyText)
  const env = parseEnv(envText)
  const saved =
    stored !== null &&
    stored.script === script &&
    stored.every === every &&
    stored.env.join(',') === env.join(',')

  const refreshList = () => listHooks(workspace).then(setHooks)

  useEffect(() => {
    void refreshList()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // The schedule's last run of the shown hook.
  useEffect(() => {
    if (!name) return
    const poll = () =>
      void getHook(workspace, name).then(
        (h) => setLastRun(h?.last_run ?? null),
        () => {},
      )
    const timer = setInterval(poll, POLL_MS)
    return () => clearInterval(timer)
  }, [workspace, name])

  function show(h: Hook | null) {
    const shown = h ?? NEW_HOOK
    setStored(h)
    setScript(shown.script)
    setEveryText(String(shown.every))
    setEnvText(shown.env.join(', '))
    setLastRun(h?.last_run ?? null)
    setRan(null)
    setError(null)
  }

  async function act(request: () => Promise<HookResult>, then: (r: HookResult) => Promise<void>) {
    setBusy(true)
    setError(null)
    try {
      const r = await request()
      if (r.ok) {
        await then(r)
        announceGitSync() // the unsynced and not-committed marks
      } else setError(r.message ?? 'request failed')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'request failed')
    } finally {
      setBusy(false)
    }
  }

  // A broken hook shows as a new one, with why it cannot be read.
  async function open(next: string) {
    try {
      show(next ? await getHook(workspace, next) : null)
    } catch (e) {
      show(null)
      setError(e instanceof Error ? e.message : 'request failed')
    }
  }

  // The URL names the hook shown: a select, rename, delete or Back changes it.
  const pick = (next: string, replace = false) =>
    setSearchParams(next ? { name: next } : {}, { replace })
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (urlName !== name) void open(urlName)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [urlName])

  // An agent's push, applied once: the saved hook it names (or a new draft)
  // with the pushed fields over it, unsaved until the user's Save.
  const appliedPush = useRef<HookPush | null>(null)
  useEffect(() => {
    if (!pushed || appliedPush.current === pushed) return
    appliedPush.current = pushed
    void (async () => {
      show(pushed.name ? await getHook(workspace, pushed.name).catch(() => null) : null)
      setScript(pushed.script)
      setEveryText(String(pushed.every))
      setEnvText(pushed.env.join(', '))
      pick(pushed.name, true)
      onPushConsumed()
    })()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pushed])

  async function save() {
    if (every === null) return
    const saveAs = name || window.prompt('Save hook as (name):')?.trim()
    if (!saveAs) return
    if (!name && hooks.some((h) => h.name === saveAs)) {
      setError(`A hook named “${saveAs}” already exists.`)
      return
    }
    const hook = { name: saveAs, script, every, env, rev: name ? stored?.rev : undefined }
    setSaving(true)
    await act(
      () => saveHook(workspace, hook),
      async (r) => {
        await refreshList()
        setStored({ ...hook, rev: r.rev, last_run: lastRun ?? undefined })
        pick(saveAs, true)
      },
    )
    setSaving(false)
  }

  async function rename() {
    const newName = window.prompt('Rename hook to:', name)?.trim()
    if (!newName || newName === name) return
    await act(
      () => renameHook(workspace, name, newName),
      async () => {
        await refreshList()
        pick(newName)
      },
    )
  }

  async function remove() {
    if (!window.confirm(`Delete hook “${name}”?`)) return
    await act(
      () => deleteHook(workspace, name),
      async () => {
        await refreshList()
        pick('')
      },
    )
  }

  async function run() {
    setBusy(true)
    setRan(null)
    try {
      setRan(await runHook(script, env))
    } catch (e) {
      setRan({ ok: false, message: e instanceof Error ? e.message : 'request failed' })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div data-testid="hooks-view" className="viewport-page flex w-full flex-col">
      <div className="mb-6 flex flex-wrap items-center justify-center gap-3">
        <h1 className="text-3xl font-bold tracking-tight text-white [text-shadow:0_2px_30px_rgba(129,140,248,0.45)]">
          Hooks
        </h1>
        <select
          data-testid="hook-select"
          aria-label="Hooks"
          value={name}
          onChange={(e) => pick(e.target.value)}
          className="glass-input min-w-48 px-3 py-2 text-sm"
        >
          <option value="">New hook</option>
          {hooks.map((h) => (
            <option key={h.name} value={h.name}>
              {h.name}
              {h.error ? ` · ${h.error}` : ''}
            </option>
          ))}
        </select>
        {name && <CopyName name={name} testid="hook-copy" />}
        <SaveButton
          testid="hook-save"
          saving={saving}
          saved={saved && !uncommitted(name)}
          disabled={busy || every === null || !script.trim()}
          onClick={() => void save()}
        />
        <button
          type="button"
          data-testid="hook-rename"
          onClick={() => void rename()}
          disabled={busy || !name}
          className="glass-btn px-3 py-2 text-sm font-medium"
        >
          Rename
        </button>
        <button
          type="button"
          data-testid="hook-delete"
          onClick={() => void remove()}
          disabled={busy || !name}
          className="glass-btn px-3 py-2 text-sm font-medium"
        >
          Delete
        </button>
        <ExportImportControls
          kind="hook"
          name={name}
          onImported={() => void refreshList().then(() => (name ? open(name) : undefined))}
        />
      </div>
      <section ref={panelRef} className="glass-panel flex grow flex-col gap-3 p-6">
        <div className="flex flex-wrap items-center gap-4 text-sm text-slate-300">
          <label className="flex items-center gap-2">
            Every
            <input
              data-testid="hook-every"
              inputMode="numeric"
              value={everyText}
              onChange={(e) => setEveryText(e.target.value)}
              aria-invalid={every === null}
              className="glass-input w-24 px-2 py-1"
            />
            s
          </label>
          <label className="flex grow items-center gap-2">
            Env
            <input
              data-testid="hook-env"
              value={envText}
              onChange={(e) => setEnvText(e.target.value)}
              placeholder="WATCH_REGION, WATCH_API_TOKEN"
              className="glass-input grow px-2 py-1 font-mono"
            />
          </label>
          <TextareaSizes rows={rows} onChange={setRows} testid="hook-size" />
        </div>
        <textarea
          data-testid="hook-script"
          aria-label="Hook script"
          value={script}
          onChange={(e) => setScript(e.target.value)}
          rows={rows || 1}
          spellCheck={false}
          className={`glass-input w-full px-3 font-mono text-sm ${textareaSizeClass(rows)}`}
        />
        <div className="flex flex-col items-start gap-2">
          <button
            type="button"
            data-testid="hook-run"
            onClick={() => void run()}
            disabled={busy || !script.trim()}
            title="Run the script once; stores nothing"
            className="glass-btn-primary px-4 py-2 font-semibold"
          >
            ▶ Run now
          </button>
          {ran && (
            <span
              data-testid="hook-run-result"
              data-ok={ran.ok}
              className={`font-mono text-sm whitespace-pre-wrap ${ran.ok ? 'text-slate-200' : 'text-red-300'}`}
            >
              {ran.ok ? ran.value : ran.message}
            </span>
          )}
        </div>
        {error && (
          <p data-testid="hook-error" className="text-sm text-red-300">
            {error}
          </p>
        )}
        {lastRun && (
          <p
            data-testid="hook-last-run"
            className={`text-sm ${lastRun.error ? 'text-red-300' : 'text-slate-400'}`}
          >
            Last run {timeAgo(lastRun.at)}:
            <span className="block font-mono whitespace-pre-wrap">
              {lastRun.error ?? lastRun.value}
            </span>
          </p>
        )}
      </section>
    </div>
  )
}

export default HooksView
