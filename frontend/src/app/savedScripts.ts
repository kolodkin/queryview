// Client for /api/scripts: the Scripts page's saved scripts, kept by name per
// workspace (docs/user_guide/scripts.md, "Save a script").

import { apiFetch, postJson } from './api'

export type SavedScript = { name: string; sql: string }

export type ScriptResult = { ok: boolean; message?: string }

const ws = (workspace: string) => `workspace=${encodeURIComponent(workspace)}`
const scriptPath = (name: string) => `/api/scripts/${encodeURIComponent(name)}`

export async function listScripts(workspace: string): Promise<string[]> {
  const r = await (await apiFetch(`/api/scripts?${ws(workspace)}`)).json()
  return ((r.scripts ?? []) as { name: string }[]).map((s) => s.name)
}

export async function getScript(workspace: string, name: string): Promise<SavedScript | null> {
  const res = await apiFetch(`${scriptPath(name)}?${ws(workspace)}`)
  if (!res.ok) return null
  const { sql } = (await res.json()) as SavedScript
  return { name, sql }
}

export async function saveScript(workspace: string, script: SavedScript): Promise<ScriptResult> {
  return (await postJson('/api/scripts', { ...script, workspace })).json()
}

export async function renameScript(
  workspace: string,
  name: string,
  newName: string,
): Promise<ScriptResult> {
  return (await postJson(`${scriptPath(name)}/rename`, { new_name: newName, workspace })).json()
}

export async function deleteScript(workspace: string, name: string): Promise<ScriptResult> {
  return (await apiFetch(`${scriptPath(name)}?${ws(workspace)}`, { method: 'DELETE' })).json()
}
