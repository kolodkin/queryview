// Client for /api/scripts: the Scripts page's saved scripts, kept by name per
// workspace (docs/user_guide/scripts.md, "Save a script").

import { apiFetch, postJson } from './api'

// `rev`: the file's content when read, sent with a save, which is refused when
// it changed on disk since (docs/user_guide/gitsync.md, "Committing").
export type SavedScript = { name: string; script: string; rev?: string }

export type ScriptResult = { ok: boolean; message?: string; rev?: string }

const ws = (workspace: string) => `workspace=${encodeURIComponent(workspace)}`
const scriptPath = (name: string) => `/api/scripts/${encodeURIComponent(name)}`

export async function listScripts(workspace: string): Promise<string[]> {
  const r = await (await apiFetch(`/api/scripts?${ws(workspace)}`)).json()
  return ((r.scripts ?? []) as { name: string }[]).map((s) => s.name)
}

// Null when the script is gone (404); a broken one or any other failure throws.
export async function getScript(workspace: string, name: string): Promise<SavedScript | null> {
  const res = await apiFetch(`${scriptPath(name)}?${ws(workspace)}`)
  if (res.status === 404) return null
  if (res.status === 422) throw new Error(`Script “${name}”: ${(await res.json()).message}`)
  if (!res.ok) throw new Error(`Could not open script “${name}” (HTTP ${res.status}).`)
  const { script, rev } = (await res.json()) as SavedScript
  return { name, script, rev }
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
