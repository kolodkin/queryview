// Client for /api/workspaces. The active workspace is session state — see
// activeWorkspace() in session.ts; an omitted workspace param means the
// backend's fallback (the oldest workspace). See docs/user_guide/workspace.md.

import { apiFetch, postJson } from './api'

// `remote` is the URL without any embedded credential; the token never comes back.
export type Workspace = {
  name: string
  branch: string
  configured: boolean
  remote: string | null
  local_path: string | null
  subfolder: string | null
}

// `sync_error`: saved, but syncing with the newly attached remote failed.
// `workspace`: after a delete, where the sessions on it moved.
// `join`: not saved, the remote holds an unrelated history: send again with `join`.
export type WorkspaceResult = {
  ok: boolean
  message?: string
  join?: boolean
  sync_error?: string
  workspace?: string
}

export async function listWorkspaces(): Promise<Workspace[]> {
  const r = await (await apiFetch('/api/workspaces')).json()
  return (r.workspaces ?? []) as Workspace[]
}

export async function createWorkspace(
  name: string,
  settings: { remote?: string; branch?: string; local_path?: string; subfolder?: string } = {},
): Promise<WorkspaceResult> {
  const res = await postJson('/api/workspaces', {
    name,
    remote: settings.remote || null,
    branch: settings.branch || null,
    local_path: settings.local_path || null,
    subfolder: settings.subfolder || null,
  })
  return res.json()
}

export type WorkspaceChanges = {
  join?: boolean
  name?: string
  remote?: string | null
  branch?: string
  local_path?: string | null
  subfolder?: string | null
}

export async function updateWorkspace(
  name: string,
  changes: WorkspaceChanges,
): Promise<WorkspaceResult> {
  const res = await postJson(`/api/workspaces/${encodeURIComponent(name)}`, changes, 'PATCH')
  return res.json()
}

export async function deleteWorkspace(name: string): Promise<WorkspaceResult> {
  const res = await apiFetch(`/api/workspaces/${encodeURIComponent(name)}`, {
    method: 'DELETE',
  })
  return res.json()
}
