// The session client: attach/heartbeat/release, the in-memory mirror every view
// reads, and queued write-back. The server owns the state; this module keeps
// a local copy so the UI renders from it synchronously and a patch in flight is
// never something the user waits on. A reply that read the session before a
// switch finished is dropped, never adopted. See docs/user_guide/session.md.

import { apiFetch, postJson } from './api'
import { SESSION_KEY, TAB_KEY, tabRead, tabWrite } from './tabStorage'

export type SessionState = {
  id: string
  label: string
  pinned: boolean
  connection: string | null
  database: string | null
  workspace: string
  url: string
  ui: Record<string, Record<string, unknown>>
  // Set on a tab the agent opened: what it opened it for.
  tab: string | null
}

export type SessionSummary = {
  id: string
  label: string
  connection: string | null
  database: string | null
  held: boolean
  pinned: boolean
  deletable: boolean // false while held
}

// `table` is the Explorer's selection, remembered per connection server-side.
export type SessionPatch = { url?: string; workspace?: string; table?: string }

// Well inside the backend's 90s claim TTL, which also covers a hidden tab
// throttled to about one beat a minute. `npm run build:e2e` shortens it so
// tests that wait on a beat don't idle for the full interval.
const HEARTBEAT_MS = Number(import.meta.env.VITE_HEARTBEAT_MS) || 10_000
// Flushes queued view state after a pause in editing. A backstop, not the main
// mechanism — an editor flushes on focus-out and `pagehide` beacons what
// is still pending — so a tab that dies mid-edit loses at most what was typed
// since its last pause.
const IDLE_MS = 5_000

type PendingPatch = SessionPatch & { ui?: Record<string, Record<string, unknown>> }

let state: SessionState | null = null
// Another tab took this session: stop writing to it until the user picks one.
let taken = false
// The heartbeat in flight, if any, and the switches in flight that hold the
// next one off (withoutHeartbeat).
let beating: Promise<void> | null = null
let holds = 0
let pending: PendingPatch = {}
// Bumped by patchSession, renameSession and selectSession. A reply is adopted only if this
// hasn't moved since its request, so a late one can't roll back a newer change.
let localGen = 0
let timer: ReturnType<typeof setTimeout> | undefined
// Subscribers to every row the mirror adopts, whatever brought it.
const rowListeners = new Set<(row: SessionState) => void>()

// This page load, sent with attach and release: the server ignores a release
// from a load the tab has since replaced (docs/specs/session.md, "Claims and the heartbeat").
// Not randomUUID: plain HTTP has none, and this runs at import.
const PAGE = String(performance.timeOrigin)

function mintTabToken(): string {
  const minted = crypto.randomUUID()
  tabWrite(TAB_KEY, minted)
  return minted
}

function tabToken(): string {
  return tabRead(TAB_KEY) ?? mintTabToken()
}

// The session a link names: `/?session=<id>`, how a tab the agent opened
// starts. A tab that is not already on that session forgets the identity
// `window.open` copied from its opener (it must not reclaim the opener's
// session) and takes the named one; a tab re-opened onto its own session keeps
// its token, so its claim is simply refreshed. The parameter leaves the URL, so
// a reload is an ordinary reload. Null without one.
export function claimFromUrl(): string | null {
  const params = new URLSearchParams(window.location.search)
  const session = params.get('session')
  if (!session) return null
  if (tabRead(SESSION_KEY) !== session) {
    mintTabToken()
    tabWrite(SESSION_KEY, session)
  }
  params.delete('session')
  const search = params.toString()
  const { pathname, hash } = window.location
  history.replaceState(null, '', `${pathname}${search ? `?${search}` : ''}${hash}`)
  return session
}

export function currentSession(): SessionState | null {
  return state
}

export function sessionId(): string | null {
  return state?.id ?? null
}

// The workspace the attached session is on. Call sites that only need the name
// — scoping dashboards, export/import — read it here rather
// than threading it through props.
export function activeWorkspace(): string {
  // Empty before attach: the backend then uses its fallback workspace.
  return state?.workspace ?? ''
}

// Every server row lands here — attach, heartbeat, a patch response, a switch.
function adopt(next: SessionState): SessionState {
  // Re-apply what is still queued: a beat or attach reply predates it.
  const ui = { ...(next.ui ?? {}) }
  for (const [view, changes] of Object.entries(pending.ui ?? {}))
    ui[view] = { ...ui[view], ...changes }
  state = { ...next, ui }
  tabWrite(SESSION_KEY, state.id)
  for (const f of rowListeners) f(state)
  return state
}

// Adopts a reply unless a local change since its request (`gen`) made it stale.
function adoptIfCurrent(gen: number, next: SessionState, what: string): SessionState {
  if (state && gen !== localGen) {
    console.debug(`session: dropped stale ${what} reply`)
    return state
  }
  return adopt(next)
}

// Run `f` on every row adopted from here on; returns the unsubscribe. The
// shell uses it to notice a connection or database switched elsewhere.
export function onSessionRow(f: (row: SessionState) => void): () => void {
  rowListeners.add(f)
  return () => void rowListeners.delete(f)
}

export class SessionTakenError extends Error {}

// `keep` is the heartbeat's form: a session another live tab now holds is
// reported (409) rather than swapped for a different one.
export async function attachSession(keep = false): Promise<SessionState> {
  const body: Record<string, unknown> = { tab: tabToken(), page: PAGE }
  const known = tabRead(SESSION_KEY)
  if (known) body.session_id = known
  if (keep) body.keep = true
  const gen = localGen
  const res = await postJson('/api/sessions/attach', body)
  if (keep && res.status === 409) throw new SessionTakenError()
  const data = await res.json()
  if (!data?.session) throw new Error('attach returned no session')
  const next = data.session as SessionState
  const first = !state
  // A different session always lands: the server replaced a deleted one.
  // withoutHeartbeat keeps switches from racing this.
  const row = next.id !== state?.id ? adopt(next) : adoptIfCurrent(gen, next, 'attach')
  if (!first || Object.keys(pending).length === 0) return row
  // What patchSession queued while there was no session goes out now.
  void patchSession(pending)
  return state ?? row
}

export function isTaken(): boolean {
  return taken
}

export type HeartbeatEvents = {
  // The server handed this tab a different session (its own was deleted).
  onChanged: (next: SessionState) => void
  // Another tab took this session; the tab stops beating and writing.
  onTaken: () => void
}

// Re-attaching is the heartbeat: it refreshes the claim without a second
// endpoint. It also beats when the tab becomes visible, since a hidden tab's
// timers are throttled and its claim may have lapsed meanwhile.
export function startHeartbeat(events: HeartbeatEvents): () => void {
  let last = Date.now()
  const run = async () => {
    const before = state?.id
    try {
      const next = await attachSession(true)
      if (next.id !== before) events.onChanged(next)
    } catch (e) {
      if (!(e instanceof SessionTakenError)) return
      taken = true
      pending = {}
      clearTimeout(timer)
      events.onTaken()
    }
  }
  const beat = async () => {
    if (taken || beating || holds > 0) return
    last = Date.now()
    beating = run().finally(() => {
      beating = null
    })
    await beating
  }
  const handle = setInterval(() => void beat(), HEARTBEAT_MS)
  // Only a beat overdue by the interval can have let the claim lapse.
  const onVisible = () => {
    if (document.visibilityState === 'visible' && Date.now() - last >= HEARTBEAT_MS) void beat()
  }
  document.addEventListener('visibilitychange', onVisible)
  return () => {
    clearInterval(handle)
    document.removeEventListener('visibilitychange', onVisible)
  }
}

// The closing tab's last word. It carries whatever is still queued, because
// `pagehide` also fires on a reload: a sidebar dragged or a query
// typed a moment ago must survive it. A beacon survives the page going away;
// the in-flight fetch a normal patch uses would be cancelled.
export function releaseSession(): void {
  const tab = tabRead(TAB_KEY)
  if (!tab) return
  clearTimeout(timer)
  const payload: Record<string, unknown> = { tab, page: PAGE, ...pending }
  // The URL goes along even when it isn't pending: a navigation's own PATCH
  // may still be in flight, and the unload cancels it.
  if (state?.id && !taken) Object.assign(payload, { session_id: state.id, url: state.url })
  pending = {}
  try {
    navigator.sendBeacon?.(
      '/api/sessions/release',
      new Blob([JSON.stringify(payload)], { type: 'application/json' }),
    )
  } catch {
    /* the claim TTL frees the session anyway */
  }
}

function schedule(): void {
  clearTimeout(timer)
  timer = setTimeout(() => void flushPatches(), IDLE_MS)
}

// One PATCH of the tab's session; a non-JSON error page reads as its status.
async function sendPatch(
  sid: string,
  body: object,
): Promise<{ message?: string; session?: SessionState }> {
  const res = await postJson(`/api/sessions/${encodeURIComponent(sid)}`, body, 'PATCH')
  return res.json().catch(() => ({ message: `HTTP ${res.status}` }))
}

// Patches are fire-and-forget and last-write-wins: a failed one loses a
// remembered preference, never the user's work in the live tab. The response
// carries the updated session, so server-derived values land back in the mirror.
export async function flushPatches(): Promise<void> {
  clearTimeout(timer)
  const sid = state?.id
  const body = pending
  pending = {}
  if (!sid || taken || Object.keys(body).length === 0) return
  const gen = localGen
  try {
    const data = await sendPatch(sid, body)
    if (data.session) adoptIfCurrent(gen, data.session, 'patch')
  } catch {
    /* a lost patch costs a remembered preference, never live work */
  }
}

// Runs a switch of session, connection or database with no heartbeat
// overlapping it: the beat in flight lands first, none starts until `f`
// settles. A beat straddling the switch would adopt the row from before it —
// claiming the old session back, or handing the shell the old database. A
// patch reply sent before the switch ends is dropped for the same reason.
export async function withoutHeartbeat<T>(f: () => Promise<T>): Promise<T> {
  holds++
  try {
    await beating
    return await f()
  } finally {
    localGen++
    holds--
  }
}

export function viewState(view: string): Record<string, unknown> {
  return state?.ui?.[view] ?? {}
}

// Queues a view's change for the idle backstop, or for an earlier flushPatches()
// from a view that knows when the user is done.
export function patchView(view: string, changes: Record<string, unknown>): void {
  if (!state) return
  state.ui = { ...state.ui, [view]: { ...(state.ui[view] ?? {}), ...changes } }
  pending.ui = { ...pending.ui, [view]: { ...(pending.ui?.[view] ?? {}), ...changes } }
  schedule()
}

// Row fields are discrete acts — a navigation, a workspace switch —
// so they flush at once rather than queueing.
export function patchSession(changes: SessionPatch): Promise<void> {
  if (!state) {
    // Before attach answers (a workspace picked while the page loads): kept for it.
    pending = { ...pending, ...changes }
    return Promise.resolve()
  }
  state = { ...state, ...changes } as SessionState
  pending = { ...pending, ...changes }
  localGen++
  return flushPatches()
}

export async function listSessions(): Promise<SessionSummary[]> {
  const r = await (await apiFetch('/api/sessions')).json()
  return (r.sessions ?? []) as SessionSummary[]
}

// id === null asks for a brand-new session. Returns null when the target is
// open in another tab, which the switcher reports rather than stealing it —
// unless `force` takes it over (the other tab then finds it taken).
export function selectSession(id: string | null, force = false): Promise<SessionState | null> {
  return withoutHeartbeat(async () => {
    await flushPatches()
    const res = await postJson('/api/sessions/select', { tab: tabToken(), id, force })
    const data = await res.json()
    if (!data.ok) return null
    taken = false
    localGen++
    return adopt(data.session as SessionState)
  })
}

export async function removeSession(id: string): Promise<{ ok: boolean; message?: string }> {
  const res = await apiFetch(`/api/sessions/${encodeURIComponent(id)}`, { method: 'DELETE' })
  return res.json()
}

// Returns the label the server settled on (clearing the name unpins); throws
// the server's reason when it refuses the name. A PATCH of its own, so a
// refusal does not take queued changes down with it.
export async function renameSession(label: string): Promise<string> {
  await flushPatches()
  const sid = state?.id
  // A taken tab stops writing: the session belongs to another tab now.
  if (!sid || taken) throw new Error('This session is open in another tab.')
  const gen = ++localGen
  const data = await sendPatch(sid, { label })
  if (!data.session) throw new Error(data.message ?? 'rename failed')
  adoptIfCurrent(gen, data.session, 'rename')
  // The reply's label even when a newer local change made the row stale.
  return data.session.label
}
