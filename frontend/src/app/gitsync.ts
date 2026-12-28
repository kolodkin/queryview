// Client for the /api/git endpoints (see docs/user_guide/gitsync.md).
// Every operation is scoped to a workspace (see docs/user_guide/workspace.md).

import { apiFetch, postJson } from './api'

export type GitKind = 'dashboard'

export type GitRevision = { sha: string; date: number; message: string }

export type GitHistoryResult = {
  ok: boolean
  revisions?: GitRevision[]
  has_more?: boolean
  message?: string
}

// What git says of a workspace's folder (docs/specs/gitsync.md, "Status").
export type GitItem = { kind: 'dashboard' | 'hook' | 'script'; name: string }

export type GitState = {
  repo: boolean
  remote: boolean
  path: string
  ahead: number
  merging: boolean
  conflicts: GitItem[]
  changed: GitItem[]
  error?: string | null // why the folder takes no save: a local path that is gone
}

// The status reads in flight, by workspace: the switcher and the page ask at
// the same moment, and share one request. Emptied by announceGitSync, so a
// read after a change never joins one sent before it.
const reading = new Map<string, Promise<GitState | null>>()

// Null when the status can't be read.
export function gitState(workspace: string): Promise<GitState | null> {
  const shared = reading.get(workspace)
  if (shared) return shared
  const read = apiFetch(`/api/git/status?workspace=${encodeURIComponent(workspace)}`)
    .then(async (res) => (res.ok ? ((await res.json()) as GitState) : null))
    .catch(() => null)
    .finally(() => {
      if (reading.get(workspace) === read) reading.delete(workspace)
    })
  reading.set(workspace, read)
  return read
}

// What the conflict notice shows: null without an open merge.
export function conflictNotice(state: GitState | null): { items: string[]; path: string } | null {
  if (!state?.merging) return null
  return { items: state.conflicts.map((c) => `${c.kind} ${c.name}`), path: state.path }
}

export type GitSyncResult = {
  ok: boolean
  merged?: boolean
  pushed?: boolean
  conflicts?: GitItem[]
  message?: string
}

// Fetch, merge and push `workspace` (see docs/user_guide/gitsync.md, "Sync").
export async function gitSync(workspace: string): Promise<GitSyncResult> {
  const res = await postJson('/api/git/sync', { workspace })
  const data = await res.json()
  announceGitSync()
  return data
}

// Abort the open merge: the files are as before the sync.
export async function gitCancelSync(workspace: string): Promise<{ ok: boolean; message?: string }> {
  const res = await postJson('/api/git/cancel', { workspace })
  const data = await res.json()
  announceGitSync()
  return data
}

// A sync, a save, a restore or a settings change may alter the items or the
// folder's git state. Views listen for this to reload their lists; the
// workspace switcher, to refresh its marks.
export const GIT_SYNCED = 'qv:git-synced'

export function announceGitSync(): void {
  reading.clear()
  window.dispatchEvent(new Event(GIT_SYNCED))
}

// Run `f` whenever a sync has happened; returns the unsubscribe.
export function onGitSync(f: () => void): () => void {
  window.addEventListener(GIT_SYNCED, f)
  return () => window.removeEventListener(GIT_SYNCED, f)
}

export async function gitHistory(
  kind: GitKind,
  name: string,
  opts: { before?: string; limit?: number; workspace?: string } = {},
): Promise<GitHistoryResult> {
  const params = new URLSearchParams({ kind, name })
  if (opts.before) params.set('before', opts.before)
  if (opts.limit) params.set('limit', String(opts.limit))
  if (opts.workspace) params.set('workspace', opts.workspace)
  const res = await apiFetch(`/api/git/history?${params.toString()}`)
  return res.json()
}

export async function gitRestore(
  kind: GitKind,
  name: string,
  ref: string,
  workspace?: string,
): Promise<{ ok: boolean; message?: string }> {
  const res = await postJson('/api/git/restore', { kind, name, ref, workspace })
  const data = await res.json()
  announceGitSync()
  return data
}

// Merge a fetched page into the already-loaded revisions, dropping any shas
// we already have (pages can overlap if a commit lands mid-scroll).
export function appendRevisions(existing: GitRevision[], page: GitRevision[]): GitRevision[] {
  const seen = new Set(existing.map((r) => r.sha))
  return [...existing, ...page.filter((r) => !seen.has(r.sha))]
}
