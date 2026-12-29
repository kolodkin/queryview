// Client for /api/hooks and the Hooks page's pure helpers. A hook is a script
// QueryView runs on a schedule to set the workspace parameter of its name
// (docs/user_guide/hooks.md); the page shows the workspace's hooks.

import { apiFetch, postJson } from './api'

export type LastRun = { at: number; value?: string; error?: string }

export type Hook = {
  name: string
  script: string
  every: number
  env: string[]
  last_run?: LastRun
  // The files' content when read: sent with a save, which is refused when
  // they changed on disk since (docs/user_guide/gitsync.md, "Committing").
  rev?: string
  // In a list: why a broken hook cannot be read.
  error?: string | null
}

// What an agent's push_hook sends; `name` is '' for a new draft.
export type HookPush = { name: string; script: string; every: number; env: string[] }

export type HookResult = { ok: boolean; message?: string; value?: string; rev?: string }

export const MIN_EVERY = 60

export const NEW_HOOK: Hook = {
  name: '',
  script: 'async def hook():\n    return ""\n',
  every: 600,
  env: [],
}

// The names typed in the Env box: split on commas and whitespace, without
// empties or repeats, in the order typed.
export function parseEnv(text: string): string[] {
  return [...new Set(text.split(/[\s,]+/).filter(Boolean))]
}

// The interval typed in the Every box, or null when it is not a whole number
// of seconds of at least MIN_EVERY.
export function parseEvery(text: string): number | null {
  const t = text.trim()
  return /^\d+$/.test(t) && Number(t) >= MIN_EVERY ? Number(t) : null
}

const ws = (workspace: string) => `workspace=${encodeURIComponent(workspace)}`
const hookPath = (name: string) => `/api/hooks/${encodeURIComponent(name)}`

export async function listHooks(workspace: string): Promise<Hook[]> {
  const r = await (await apiFetch(`/api/hooks?${ws(workspace)}`)).json()
  return (r.hooks ?? []) as Hook[]
}

// Null when the hook is gone (404); a broken one throws its error.
export async function getHook(workspace: string, name: string): Promise<Hook | null> {
  const res = await apiFetch(`${hookPath(name)}?${ws(workspace)}`)
  if (res.status === 422) throw new Error(`Hook “${name}”: ${(await res.json()).message}`)
  return res.ok ? ((await res.json()) as Hook) : null
}

export async function saveHook(workspace: string, hook: Hook): Promise<HookResult> {
  const { name, script, every, env, rev } = hook
  return (await postJson('/api/hooks', { name, script, every, env, rev, workspace })).json()
}

export async function renameHook(
  workspace: string,
  name: string,
  newName: string,
): Promise<HookResult> {
  return (await postJson(`${hookPath(name)}/rename`, { new_name: newName, workspace })).json()
}

export async function deleteHook(workspace: string, name: string): Promise<HookResult> {
  return (await apiFetch(`${hookPath(name)}?${ws(workspace)}`, { method: 'DELETE' })).json()
}

export async function runHook(script: string, env: string[]): Promise<HookResult> {
  return (await postJson('/api/hooks/run', { script, env })).json()
}
