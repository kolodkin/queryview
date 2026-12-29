import { useEffect, useState } from 'react'
import ExportImportControls from './ExportImportControls'
import { useDismiss } from '../../core'
import {
  announceGitSync,
  conflictNotice,
  gitCancelSync,
  gitState,
  gitSync,
  onGitSync,
  type GitState,
} from '../gitsync'
import {
  createWorkspace,
  deleteWorkspace,
  listWorkspaces,
  updateWorkspace,
  type Workspace,
  type WorkspaceChanges,
} from '../workspace'

type Props = {
  workspace: string
  onSwitch: (name: string) => void
}

// Header dropdown for the active workspace plus a small manage panel
// (create / rename / remote or local path / delete), a mark for commits not
// yet pushed, and the notice of a sync left in conflict. Workspace settings
// are admin config; a remote's token is write-only: the server never returns it.
export default function WorkspaceSwitcher({ workspace, onSwitch }: Props) {
  const [open, setOpen] = useState(false)
  const [manage, setManage] = useState(false)
  const [list, setList] = useState<Workspace[]>([])
  const [error, setError] = useState('')
  const [git, setGit] = useState<GitState | null>(null)
  const notice = conflictNotice(git)
  const [warnOpen, setWarnOpen] = useState(false)
  const [syncing, setSyncing] = useState(false)
  const [syncNote, setSyncNote] = useState('')
  // Manage-panel form state; empty remote means "leave as-is" on save.
  const [name, setName] = useState('')
  const [remote, setRemote] = useState('')
  const [branch, setBranch] = useState('')
  const [localPath, setLocalPath] = useState('')
  const [subfolder, setSubfolder] = useState('')
  const current = list.find((w) => w.name === workspace)
  // The manage panel light-dismisses only while untouched: once it holds
  // unsaved input (a new remote URL above all), it closes through its buttons.
  const dirty =
    manage &&
    (name.trim() !== workspace ||
      remote.trim() !== '' ||
      branch.trim() !== (current?.branch ?? '') ||
      localPath.trim() !== (current?.local_path ?? '') ||
      subfolder.trim() !== (current?.subfolder ?? ''))
  const rootRef = useDismiss<HTMLDivElement>(open || warnOpen || (manage && !dirty), () => {
    setOpen(false)
    setWarnOpen(false)
    setManage(false)
  })

  // The folder's git state changes with each sync, save and restore.
  useEffect(() => {
    let live = true
    const load = () => void gitState(workspace).then((g) => live && setGit(g))
    load()
    const off = onGitSync(load)
    return () => {
      live = false
      off()
    }
  }, [workspace])

  async function reload() {
    try {
      setList(await listWorkspaces())
    } catch {
      /* keep the last list */
    }
  }

  useEffect(() => {
    // setList runs after the fetch await, so it doesn't cascade renders.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void reload()
  }, [])

  function openManage() {
    setManage(true)
    setName(workspace)
    setRemote('')
    setBranch(current?.branch ?? '')
    setLocalPath(current?.local_path ?? '')
    setSubfolder(current?.subfolder ?? '')
    setError('')
    setSyncNote('')
  }

  async function syncNow() {
    setSyncing(true)
    setSyncNote('')
    const r = await gitSync(workspace).catch(() => ({ ok: false, message: 'sync failed' }) as const)
    setSyncing(false)
    if (!r.ok) {
      setSyncNote(`Sync failed: ${r.message ?? 'unknown error'}`)
      return
    }
    if (r.conflicts?.length) {
      setSyncNote('Sync stopped on a conflict (see ⚠).')
      setManage(false)
      setWarnOpen(true)
      return
    }
    const did = [r.merged && 'merged the remote', r.pushed && 'pushed'].filter(Boolean)
    setSyncNote(`Synced: ${did.join(', ') || 'nothing new'}.`)
  }

  async function cancelSync() {
    const r = await gitCancelSync(workspace).catch(() => ({ ok: false, message: 'cancel failed' }))
    if (r.ok) setWarnOpen(false)
    else setError(r.message ?? 'cancel failed')
  }

  async function saveSettings() {
    const changes: WorkspaceChanges = {}
    if (name.trim() && name.trim() !== workspace) changes.name = name.trim()
    if (remote.trim()) changes.remote = remote.trim()
    if (branch.trim()) changes.branch = branch.trim()
    // Shown as they are, so an emptied box clears the setting.
    if (localPath.trim() !== (current?.local_path ?? ''))
      changes.local_path = localPath.trim() || null
    if (subfolder.trim() !== (current?.subfolder ?? ''))
      changes.subfolder = subfolder.trim() || null
    let r = await updateWorkspace(workspace, changes)
    if (r.join) {
      if (!window.confirm(`${r.message}. Join them?`)) return
      r = await updateWorkspace(workspace, { ...changes, join: true })
    }
    if (!r.ok) {
      setError(r.message ?? 'update failed')
      return
    }
    announceGitSync()
    if (r.sync_error) {
      setError(`Saved, but syncing with the repo failed: ${r.sync_error}`)
      return
    }
    setManage(false)
    await reload()
    if (changes.name) onSwitch(changes.name)
  }

  async function create() {
    if (!name.trim()) return
    const r = await createWorkspace(name.trim(), {
      remote: remote.trim(),
      branch: branch.trim(),
      local_path: localPath.trim(),
      subfolder: subfolder.trim(),
    })
    if (!r.ok) {
      setError(r.message ?? 'create failed')
      return
    }
    announceGitSync()
    setManage(false)
    await reload()
    onSwitch(name.trim())
  }

  async function remove() {
    if (!window.confirm(`Delete workspace '${workspace}'? It must be empty.`)) return
    const r = await deleteWorkspace(workspace)
    if (!r.ok) {
      setError(r.message ?? 'delete failed')
      return
    }
    setManage(false)
    await reload()
    if (r.workspace) onSwitch(r.workspace)
  }

  return (
    <div ref={rootRef} className="relative flex min-w-0 items-center gap-1">
      {git?.remote && git.ahead > 0 && !notice && (
        <span
          data-testid="git-unsynced"
          title={`${git.ahead} ${git.ahead === 1 ? 'commit waits' : 'commits wait'} for a Sync`}
          className="shrink-0 rounded-full px-1.5 py-1 text-xs text-amber-300"
        >
          ↑{git.ahead}
        </span>
      )}
      {notice && (
        <button
          type="button"
          data-testid="workspace-conflicts"
          aria-label="A sync is in conflict"
          title="A sync is in conflict"
          onClick={() => setWarnOpen((o) => !o)}
          className="shrink-0 rounded-full px-1.5 py-1 text-sm text-amber-300 hover:bg-white/10"
        >
          ⚠
        </button>
      )}
      {warnOpen && notice && (
        <div
          data-testid="git-conflict-notice"
          className="glass-popover absolute right-0 top-full z-10 mt-2 w-80 space-y-2 p-3 text-sm"
        >
          <p className="font-medium text-amber-200">
            {current?.local_path ? 'A merge is open in this folder' : 'A sync is in conflict'}
          </p>
          <p className="text-xs text-slate-400">
            {current?.local_path
              ? 'The workspace takes no save until the merge is finished or aborted with git.'
              : 'Changed both here and on the remote. The workspace takes no save until this is closed.'}
          </p>
          <ul className="space-y-1 text-slate-200">
            {notice.items.map((item) => (
              <li key={item} className="truncate">
                {item}
              </li>
            ))}
          </ul>
          <p className="text-xs text-slate-200">
            Ask your agent to resolve the git conflict in this folder.
          </p>
          <code data-testid="git-conflict-path" className="block break-all text-xs text-slate-400">
            {notice.path}
          </code>
          {/* In a local path the merge is the user's own: only git ends it. */}
          {!current?.local_path && (
            <button
              type="button"
              data-testid="git-cancel-sync"
              onClick={() => void cancelSync()}
              title="Abort the merge: the files are as before the sync"
              className="glass-btn px-2 py-1 text-xs font-medium"
            >
              Cancel sync
            </button>
          )}
          {error && <p className="text-xs text-red-300">{error}</p>}
        </div>
      )}
      <button
        type="button"
        data-testid="workspace-switcher"
        onClick={() => {
          setOpen((o) => !o)
          if (!open) void reload()
        }}
        className="glass-toggle flex max-w-full items-center gap-1.5 px-3 py-1.5 text-sm"
      >
        <span className="shrink-0 text-xs text-slate-400">Workspace</span>
        <span className="truncate font-medium">{workspace}</span>
        <span className="text-xs text-slate-400">▾</span>
      </button>
      {open && (
        <div className="glass-popover absolute right-0 top-full z-10 mt-2 w-64 p-1 text-sm">
          {list.map((w) => (
            <button
              key={w.name}
              type="button"
              data-testid="workspace-option"
              onClick={() => {
                setOpen(false)
                onSwitch(w.name)
              }}
              className={`block w-full truncate rounded px-2 py-1.5 text-left hover:bg-white/10 ${
                w.name === workspace ? 'text-indigo-200' : 'text-slate-200'
              }`}
            >
              {w.name}
            </button>
          ))}
          <button
            type="button"
            data-testid="workspace-manage"
            onClick={() => {
              setOpen(false)
              openManage()
            }}
            className="mt-1 block w-full rounded border-t border-white/10 px-2 py-1.5 text-left text-xs text-slate-400 hover:bg-white/10"
          >
            Manage workspaces…
          </button>
        </div>
      )}
      {manage && (
        <div className="glass-popover absolute right-0 top-full z-10 mt-2 w-80 space-y-2 p-3 text-sm">
          <div className="text-xs text-slate-400">Workspace name</div>
          <input
            data-testid="workspace-name-input"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="glass-input w-full px-2 py-1 text-slate-100"
          />
          <div className="text-xs text-slate-400">
            Git remote URL ({current?.remote ? 'leave blank to keep' : 'not set'}; a token is never
            shown back)
          </div>
          <input
            data-testid="workspace-remote-input"
            value={remote}
            onChange={(e) => setRemote(e.target.value)}
            placeholder={current?.remote ?? 'https://user:token@github.com/org/repo.git'}
            className="glass-input w-full px-2 py-1 font-mono text-xs text-slate-100"
          />
          <div className="text-xs text-slate-400">Branch</div>
          <input
            data-testid="workspace-branch-input"
            value={branch}
            onChange={(e) => setBranch(e.target.value)}
            placeholder="main"
            className="glass-input w-full px-2 py-1 text-slate-100"
          />
          <div className="text-xs text-slate-400">
            Local path (a folder of yours instead of a remote; you pull and push it)
          </div>
          <input
            data-testid="ws-local-path"
            value={localPath}
            onChange={(e) => setLocalPath(e.target.value)}
            placeholder="/home/me/reports"
            className="glass-input w-full px-2 py-1 font-mono text-xs text-slate-100"
          />
          <div className="text-xs text-slate-400">Subfolder (inside the folder; optional)</div>
          <input
            data-testid="ws-subfolder"
            value={subfolder}
            onChange={(e) => setSubfolder(e.target.value)}
            placeholder="queryview"
            className="glass-input w-full px-2 py-1 font-mono text-xs text-slate-100"
          />
          {git && (
            <div data-testid="ws-folder" className="break-all text-xs text-slate-400">
              Files: <code>{git.path}</code>
              {git.error && <p className="text-amber-200">{git.error}</p>}
            </div>
          )}
          {current?.configured && !current.local_path && (
            <div className="flex items-center gap-2">
              <button
                type="button"
                data-testid="workspace-sync"
                disabled={syncing}
                onClick={() => void syncNow()}
                title="Fetch the remote's branch, merge it in and push your commits"
                className="glass-btn px-2 py-1 text-xs"
              >
                {syncing ? 'Syncing…' : 'Sync'}
              </button>
              {syncNote && (
                <span data-testid="workspace-sync-note" className="text-xs text-slate-400">
                  {syncNote}
                </span>
              )}
            </div>
          )}
          <div className="text-xs text-slate-400">
            Export / import the whole workspace (its dashboards) as YAML
          </div>
          <ExportImportControls kind="workspace" compact onImported={() => void reload()} />
          <div className="flex gap-2 pt-1">
            <button
              type="button"
              data-testid="workspace-save"
              onClick={() => void saveSettings()}
              className="glass-btn px-2 py-1 text-xs font-medium"
            >
              Save
            </button>
            <button
              type="button"
              data-testid="workspace-create"
              onClick={() => void create()}
              className="glass-btn px-2 py-1 text-xs font-medium"
            >
              Create as new
            </button>
            <button
              type="button"
              data-testid="workspace-delete"
              onClick={() => void remove()}
              className="glass-btn px-2 py-1 text-xs font-medium text-red-300"
            >
              Delete
            </button>
            <button
              type="button"
              onClick={() => setManage(false)}
              className="glass-btn px-2 py-1 text-xs"
            >
              Close
            </button>
          </div>
          {error && (
            <p data-testid="workspace-error" className="text-xs text-red-300">
              {error}
            </p>
          )}
        </div>
      )}
    </div>
  )
}
