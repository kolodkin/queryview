import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  BrowserRouter,
  Link,
  Navigate,
  Route,
  Routes,
  useLocation,
  useNavigate,
} from 'react-router-dom'

import { FederatedPill, Loading, SearchPanel, useDismiss, type FederatedConnection } from '../core'
import { PARENT, childFolders, folderLabel, fullPath, isFolderNav, parentFolder } from './folderNav'
import { MAX_ENTRIES } from './explorerSettings'
import { loadNumber } from './numberSetting'
import { QueryTimeoutChip } from './QueryTimeoutChip'
import {
  connectionKey,
  explorerUrl,
  isReady,
  useFreshDatabases,
  openSaved,
  selectDatabase,
  selectFolder,
  toConnection,
  unlockConnection,
  type Connection,
} from './connection'
import ScriptsView, { type ScriptPush } from './ScriptsView'
import ConnectView from './ConnectView'
import DashboardView, { type DashboardPush } from './DashboardView'
import HooksView from './HooksView'
import type { HookPush } from './hooks'
import ExplorerView, { type ExplorerPush } from './ExplorerView'
import { Toast } from './controls/Toast'
import { PassphrasePrompt } from './controls/PassphrasePrompt'
import { CopyName } from './controls/CopyName'
import WorkspaceSwitcher from './controls/WorkspaceSwitcher'
import SessionSwitcher from './controls/SessionSwitcher'
import {
  attachSession,
  claimFromUrl,
  currentSession,
  onSessionRow,
  patchSession,
  releaseSession,
  selectSession,
  sessionId,
  startHeartbeat,
  type SessionState,
} from './session'
import { apiFetch } from './api'
import { withConnection } from './urlState'
import { fetchConnections, type SavedConnection } from './savedConnections'
import { AgentBadge } from './controls/AgentBadge'

// Ends the connection; the last entry of the pill's menu.
function DisconnectButton({ onDisconnect }: { onDisconnect: () => void }) {
  return (
    <button
      type="button"
      data-testid="disconnect"
      onClick={onDisconnect}
      className="mt-1 w-full rounded border-t border-white/10 px-2 py-1.5 text-left text-rose-300 hover:bg-white/10"
    >
      Disconnect
    </button>
  )
}

// The pill menu's connection list: this session's own connections apart from
// the saved ones, so a switch to an agent-added server is visible.
function ConnectionList({
  connections,
  active,
  onOpen,
}: {
  connections: SavedConnection[]
  active: string
  onOpen: (name: string) => void
}) {
  const groups = [
    ['Session', connections.filter((c) => c.scope === 'session')],
    ['Saved', connections.filter((c) => c.scope !== 'session')],
  ] as const
  if (connections.length === 0) return null
  return (
    <div data-testid="pill-connections" className="mt-1 border-t border-white/10 pt-1">
      {groups.map(
        ([title, list]) =>
          list.length > 0 && (
            <div key={title}>
              <div className="px-2 pt-1 text-xs text-slate-500">{title}</div>
              {list.map((c) => (
                <button
                  key={c.name}
                  type="button"
                  data-testid="pill-conn"
                  data-conn={c.name}
                  data-active={c.name === active}
                  onClick={() => onOpen(c.name)}
                  className="flex w-full items-center gap-2 rounded px-2 py-1 text-left hover:bg-white/10"
                >
                  <span
                    className={`truncate ${c.name === active ? 'text-indigo-200' : 'text-slate-200'}`}
                  >
                    {c.name}
                  </span>
                  <AgentBadge conn={c} className="shrink-0 text-xs" />
                  {c.name === active && (
                    <span
                      className="ml-auto h-2 w-2 shrink-0 rounded-full bg-emerald-500"
                      aria-label="active connection"
                    />
                  )}
                </button>
              ))}
            </div>
          ),
      )}
    </div>
  )
}

// The menu behind the connection pill: the database list, the connections,
// then Disconnect.
// Long connections list hundreds of databases, so it carries the landing
// picker's filter; a picker-less driver gets just Disconnect. A DuckDB folder
// connection lists one level at a time: the current folder's subfolders plus
// `..`, under the folder's full path (docs/user_guide/explorer.md).
function DatabaseMenu({
  connection,
  connections,
  onSelect,
  onOpenConnection,
  onDisconnect,
}: {
  connection: Connection
  connections: SavedConnection[]
  onSelect: (database: string) => void
  onOpenConnection: (name: string) => void
  onDisconnect: () => void
}) {
  const footer = (
    <>
      <ConnectionList
        connections={connections}
        active={connection.name}
        onOpen={onOpenConnection}
      />
      <DisconnectButton onDisconnect={onDisconnect} />
    </>
  )
  if (connection.databases.length === 0) {
    return (
      <div
        data-testid="db-select"
        className="glass-popover absolute left-0 top-full z-10 mt-2 w-64 p-1 text-sm"
      >
        {footer}
      </div>
    )
  }
  const folders = isFolderNav(connection)
  const current = connection.database ?? '.'
  const parent = folders ? parentFolder(current) : null
  const items = folders
    ? [...(parent === null ? [] : [PARENT]), ...childFolders(connection.databases, current)]
    : connection.databases
  const label = (db: string) => (folders && db !== PARENT ? folderLabel(db, connection.root) : db)
  const path = fullPath(connection.root ?? '', current)
  return (
    <SearchPanel
      items={items}
      nameOf={label}
      noun={folders ? 'folders' : 'databases'}
      testid="db-select"
      isSelected={(db) => db === connection.database}
      onPick={(db) => onSelect(db === PARENT && parent !== null ? parent : db)}
      className="left-0 w-96 max-h-[75vh]"
      header={
        folders && (
          <div className="px-2 pt-1 text-xs">
            <div data-testid="db-select-path" title={path} className="truncate text-slate-400">
              {path}
            </div>
            {connection.foldersTruncated && (
              <div data-testid="db-select-truncated" className="text-amber-300">
                More than {loadNumber(MAX_ENTRIES)} folders: raise Max entries on the Explorer.
              </div>
            )}
          </div>
        )
      }
      renderItem={(db, selected) => (
        <span className={`truncate ${selected ? 'text-indigo-200' : 'text-slate-200'}`}>
          {label(db)}
        </span>
      )}
      itemAction={(db) => (db === PARENT ? null : <CopyName name={db} testid="db-copy" />)}
      footer={footer}
    />
  )
}

// The landing page of `/`. It reads the live URL: the router can still render `/`
// while a click made as the session was restored is in flight, and must not undo it.
function Landing({ to }: { to: string }) {
  const navigate = useNavigate()
  useEffect(() => {
    if (window.location.pathname === '/') navigate(to, { replace: true })
  }, [navigate, to])
  return null
}

// App shell: routing, shared connection state, the connection pill + agent
// popover, and the armed/SSE remote-control channel. Pages: /connect,
// /scripts, /explorer, /dashboard.
function Shell() {
  const navigate = useNavigate()
  const location = useLocation()
  const [connection, setConnection] = useState<Connection | null>(null)
  const ready = isReady(connection)
  const [armed, setArmed] = useState(false)
  const [channelOpen, setChannelOpen] = useState(false)
  // The toast an icon click owes, shown once the channel reports ready.
  const armToast = useRef<string | null>(null)
  const [dashboardPush, setDashboardPush] = useState<DashboardPush | null>(null)
  const [hookPush, setHookPush] = useState<HookPush | null>(null)
  const [scriptPush, setScriptPush] = useState<ScriptPush | null>(null)
  const [explorerPush, setExplorerPush] = useState<ExplorerPush | null>(null)
  const explorerPushes = useRef(0)
  const [toast, setToast] = useState<string | null>(null)
  const [dbOpen, setDbOpen] = useState(false)
  // The open federated dashboard's connections: its pill replaces the
  // session's while set (docs/user_guide/queryview.md).
  const [federated, setFederated] = useState<(FederatedConnection | string)[] | null>(null)
  // The pill row whose Unlock is asking for a passphrase; a success bumps the nonce,
  // which re-runs the dashboard.
  const [unlocking, setUnlocking] = useState<string | null>(null)
  const [rerunNonce, setRerunNonce] = useState(0)
  // A prompt left open must not reopen on the next federated dashboard.
  const showFederated = useCallback((rows: (FederatedConnection | string)[] | null) => {
    setFederated(rows)
    if (!rows) setUnlocking(null)
  }, [])
  // The pill menu's connection list, refetched on open and on a `connections`
  // push; the nonce also refreshes Connect.
  const [connections, setConnections] = useState<SavedConnection[]>([])
  const [connectionsNonce, setConnectionsNonce] = useState(0)
  // Seeded from the session once it attaches.
  const [workspace, setWorkspace] = useState('')
  const [sessionLabel, setSessionLabel] = useState('Session')
  // Panels hydrate from the session at mount, so they must remount when the
  // session changes — not only when the workspace does. Every adoption bumps
  // it, even of the same id: a take-over brings back state another tab wrote.
  const [sessionKey, setSessionKey] = useState('')
  const adoptions = useRef(0)
  // Whether the initial /api/session probe has answered. The `/` route waits on
  // it: until the session is known it can't tell a connected visitor (who wants
  // the explorer) from a disconnected one (who wants the Connect page).
  const [sessionChecked, setSessionChecked] = useState(false)
  // Another tab took this tab's session; the page greys out until one is picked.
  const [taken, setTaken] = useState(false)

  const dbRef = useDismiss<HTMLDivElement>(dbOpen, () => setDbOpen(false))

  // The menu's list dates from the connect; re-list each time it opens (a
  // picker-less driver has no list to refresh).
  useFreshDatabases(dbOpen && !!connection && connection.databases.length > 0, setConnection)
  const [navOpen, setNavOpen] = useState(false)
  const navRef = useDismiss<HTMLDivElement>(navOpen, () => setNavOpen(false))

  useEffect(() => {
    if (!dbOpen) return
    let live = true
    fetchConnections()
      .then((list) => live && setConnections(list))
      .catch(() => {})
    return () => {
      live = false
    }
  }, [dbOpen, connectionsNonce])

  function switchWorkspace(name: string) {
    void patchSession({ workspace: name })
    setWorkspace(name)
  }

  // The ?connection=&db= link (docs/user_guide/session.md, "Links carry the
  // connection"), captured before the `/` landing redirect rewrites the URL.
  // `keepPage`: the link names a page (any but `/` and Connect) to stay on.
  const initialLink = useMemo(() => {
    const params = new URLSearchParams(window.location.search)
    const path = window.location.pathname
    return {
      connection: params.get('connection'),
      db: params.get('db'),
      keepPage: path !== '/' && path !== '/connect',
    }
  }, [])

  // A failed open just leaves us disconnected. Ready (a database selected, or
  // a picker-less driver) means tables to browse; otherwise Connect's picker.
  // `link` is a page link's own: its `db` is selected, and its page kept.
  async function openConnection(name: string, link?: { db: string | null; keepPage: boolean }) {
    const db = link?.db ?? undefined
    let r = await openSaved(name, db)
    // A database the connection refuses: its own, with a word why.
    if (!r.ok && db) {
      r = await openSaved(name)
      if (r.ok) setToast(`could not open database “${db}”`)
    }
    if (!r.ok) {
      setToast(r.message)
      navigate('/connect')
      return
    }
    const c = r.connection
    setConnection(c)
    if (!isReady(c)) navigate('/connect')
    else if (!link?.keepPage) navigate(explorerUrl(c))
  }

  // The live connection for the attached session. `/api/session` reads that
  // session's own row now, so this is a per-session question.
  async function refreshConnection() {
    try {
      const probe = await (await apiFetch('/api/session')).json()
      setConnection(probe.connected ? toConnection(probe) : null)
    } catch {
      /* leave the connection as-is */
    }
  }

  // Views follow the session. Every row the tab adopts (a heartbeat, a patch
  // response, a switch) is checked against the connection on screen, and one
  // that disagrees — a switch made elsewhere — brings it in line. The row has
  // the name and database; the same connection on another database needs no
  // probe, anything else does. The ref keeps the check off the effect deps.
  const connectionRef = useRef(connection)
  useEffect(() => {
    connectionRef.current = connection
  }, [connection])
  function followRow(row: SessionState) {
    // A rename from any source (this menu, the agent) lands on the header here.
    setSessionLabel(row.label)
    const c = connectionRef.current
    if (row.connection === (c?.name ?? null) && row.database === (c?.database ?? null)) return
    if (c && row.connection === c.name) setConnection({ ...c, database: row.database })
    else void refreshConnection()
  }

  // Make the whole shell match a session the tab just moved to: a switch, a
  // take-over, or one the server handed over because the old one is gone. Its
  // connection arrives through the row (followRow).
  function applySession(next: SessionState) {
    setTaken(false)
    setConnections([])
    setWorkspace(next.workspace)
    setSessionKey(`${next.id}:${++adoptions.current}`)
    navigate(next.url || '/connect')
  }

  // The session decides the landing page, the live connection and what the
  // query panel holds, so nothing renders until this resolves. Which session a
  // tab gets is the server's call — see attach() in backend/queryview/sessions.py.
  useEffect(() => {
    let stopHeartbeat = () => {}
    let stopRows = () => {}
    void (async () => {
      try {
        // A link naming a session (a tab the agent opened) takes that one, as
        // the switcher would; one held elsewhere or gone is reported, and the
        // tab attaches as any new tab does.
        const claim = claimFromUrl()
        const picked = claim ? await selectSession(claim) : null
        if (claim && !picked) setToast('That session is open in another tab or gone')
        const restored = picked ?? (await attachSession())
        setWorkspace(restored.workspace)
        setSessionLabel(restored.label)
        setSessionKey(restored.id)
        // Only `/` restores the remembered URL. A deep link is what the user
        // asked for, so it wins and is written into the session instead.
        if (window.location.pathname === '/' && restored.url) {
          navigate(restored.url, { replace: true })
        }
        // A link already on the session's connection and database (a
        // reload) re-opens nothing.
        const { connection: linked, db, keepPage } = initialLink
        if (
          linked &&
          (linked !== restored.connection || (db !== null && db !== restored.database))
        ) {
          await openConnection(linked, { db, keepPage })
        } else if (restored.connection) {
          await refreshConnection()
        }
        stopRows = onSessionRow(followRow)
        stopHeartbeat = startHeartbeat({
          onChanged: applySession,
          onTaken: () => setTaken(true),
        })
        // A tab the agent opened arms itself, once the connection is on
        // screen: the push queued for it lands on a page that needs it.
        if (restored.tab) setArmed(true)
      } catch {
        /* no session: the app still runs, it just remembers nothing */
      }
      setSessionChecked(true)
    })()
    window.addEventListener('pagehide', releaseSession)
    return () => {
      stopRows()
      stopHeartbeat()
      window.removeEventListener('pagehide', releaseSession)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // The window title: a tab the agent opened is named after itself.
  useEffect(() => {
    document.title = currentSession()?.tab ? `${sessionLabel} · QueryView` : 'QueryView'
  }, [sessionKey, sessionLabel])

  // The URL is session state: it is what a refresh and a session switch
  // restore. Immediate rather than queued — navigation is a discrete act,
  // and a refresh right after it must land on the new page.
  useEffect(() => {
    if (!sessionChecked) return
    const url = `${location.pathname}${location.search}`
    // Skip the no-op write on load, where this fires with the URL attach just
    // restored.
    if (url === currentSession()?.url) return
    void patchSession({ url })
  }, [sessionChecked, location.pathname, location.search])

  // Every page but Connect names the session's connection and database in its
  // URL, so the link reopens them. A replace: following the session is no
  // navigation of the user's. It reads the live URL: the router's location
  // can trail a navigation still in flight, and rewriting that would undo it.
  useEffect(() => {
    const { pathname, search: current, hash } = window.location
    if (!sessionChecked || pathname === '/' || pathname === '/connect') return
    const search = withConnection(current, connection)
    if (search !== null) navigate({ pathname, search, hash }, { replace: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionChecked, connection, location.pathname, location.search])

  // When armed, open an SSE channel: `ready` gives the session id; `query`,
  // `script`, `dashboard` and `explorer` events carry payloads that navigate to
  // the matching page.
  useEffect(() => {
    if (!armed) return
    // EventSource cannot send headers, so the session id travels in the query
    // string; the backend falls back to X-QV-Session for other callers.
    const es = new EventSource(
      `/api/remote/events?session=${encodeURIComponent(sessionId() ?? '')}`,
    )
    es.addEventListener('ready', () => {
      setChannelOpen(true)
      if (armToast.current) setToast(armToast.current)
      armToast.current = null
    })
    // A channel that fails before its first ready never armed; a later drop
    // is EventSource reconnecting.
    es.addEventListener('error', () => {
      if (!armToast.current) return
      armToast.current = null
      setArmed(false)
      setToast('Agent access failed: no connection to the server')
    })
    function on<T>(event: string, apply: (payload: T) => void) {
      es.addEventListener(event, (e) => {
        try {
          apply(JSON.parse((e as MessageEvent).data) as T)
        } catch {
          /* ignore malformed event */
        }
      })
    }
    on('connections', () => setConnectionsNonce((n) => n + 1))
    on<ScriptPush>('script', (payload) => {
      setScriptPush(payload)
      setToast('Agent updated the script')
      navigate('/scripts')
    })
    on<DashboardPush>('dashboard', (payload) => {
      setDashboardPush(payload)
      setToast('Agent updated the dashboard')
      // An unnamed draft has no `?name=`: the user names it on Save.
      navigate(payload.name ? `/dashboard?name=${encodeURIComponent(payload.name)}` : '/dashboard')
    })
    on<HookPush>('hook', (payload) => {
      setHookPush(payload)
      setToast('Agent updated the hook')
      navigate('/hooks')
    })
    on<Omit<ExplorerPush, 'on' | 'n'>>('explorer', (payload) => {
      const on = connectionKey(connectionRef.current)
      setExplorerPush({ ...payload, on, n: ++explorerPushes.current })
      setToast('Agent opened the Explorer')
      navigate(explorerUrl(payload))
    })
    return () => {
      es.close()
      setChannelOpen(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [armed])

  // Switch the active database (via the pill dropdown). A failed switch leaves
  // the connection as-is.
  async function switchDatabase(database: string) {
    setDbOpen(false)
    if (!connection || database === connection.database) return
    if (isFolderNav(connection)) {
      const listed = await selectFolder(database)
      if (listed) setConnection({ ...connection, database, ...listed })
    } else if (await selectDatabase(database)) setConnection({ ...connection, database })
  }

  // Drop the connection (saved connections survive) and go to the Connect
  // page, where a card reopens one.
  async function disconnect() {
    setDbOpen(false)
    try {
      await apiFetch('/api/db/disconnect', { method: 'POST' })
    } catch {
      /* a failed disconnect still clears the UI; the session is best-effort */
    }
    setConnection(null)
    navigate('/connect')
  }

  // The channel is keyed by this session, so the agent's id is the session's own.
  const remoteId = channelOpen ? sessionId() : null
  const agentCommand = `Use the queryview mcp to connect to session "${sessionId() ?? ''}" (${sessionLabel})`

  // The pages that query a database are Connect until there is one.
  const withDatabase = (page: React.ReactNode) =>
    isReady(connection) ? page : <Navigate to="/connect" replace />

  const navLinkClass = (path: string) =>
    `glass-toggle shrink-0 px-2 py-1.5 text-sm sm:px-3 ${
      location.pathname.startsWith(path) ? 'is-active' : ''
    }`

  return (
    <main className="relative flex min-h-screen items-center-safe justify-center-safe px-3 py-10 text-slate-100">
      {/* One row: labels truncate as the window narrows instead of the two
          groups overlapping. */}
      <header className="absolute inset-x-4 top-4 z-10 flex items-center gap-2">
        {(federated || (ready && connection)) && (
          <div className="flex min-w-0 items-center gap-2">
            {federated ? (
              <FederatedPill connections={federated} onUnlock={setUnlocking}>
                {unlocking && (
                  <PassphrasePrompt
                    title={`${unlocking} is locked`}
                    action="Unlock"
                    onSubmit={async (passphrase) => {
                      const r = await unlockConnection(unlocking, passphrase)
                      if (!r.ok) return r.message
                      setUnlocking(null)
                      setRerunNonce((n) => n + 1)
                      return null
                    }}
                    onCancel={() => setUnlocking(null)}
                  />
                )}
              </FederatedPill>
            ) : (
              ready &&
              connection && (
                <div ref={dbRef} className="relative min-w-0">
                  {/* The copy icon is a sibling of the toggle, not a child: a
                  button cannot nest a button. */}
                  <div className="glass-chip group flex max-w-full items-center text-sm font-medium">
                    <button
                      type="button"
                      data-testid="connection-status"
                      onClick={() => setDbOpen((o) => !o)}
                      aria-haspopup="listbox"
                      aria-expanded={dbOpen}
                      title={
                        isFolderNav(connection)
                          ? fullPath(connection.root ?? '', connection.database ?? '.')
                          : undefined
                      }
                      className={`flex min-w-0 items-center gap-2 py-1.5 pl-3 ${connection.database ? '' : 'pr-3'}`}
                    >
                      <span
                        className="inline-block h-2.5 w-2.5 shrink-0 rounded-full bg-emerald-500"
                        data-testid="connection-indicator"
                        aria-label="connected"
                      />
                      <span className="truncate">
                        {connection.database
                          ? `${connection.name} · ${isFolderNav(connection) ? folderLabel(connection.database, connection.root) : connection.database}`
                          : connection.name}
                      </span>
                      <span className="text-xs text-slate-400">▾</span>
                    </button>
                    {connection.database && (
                      <CopyName name={connection.database} testid="status-db-copy" />
                    )}
                  </div>
                  {dbOpen && (
                    <DatabaseMenu
                      connection={connection}
                      connections={connections}
                      onSelect={(db) => void switchDatabase(db)}
                      onOpenConnection={(name) => {
                        setDbOpen(false)
                        if (name !== connection.name) void openConnection(name)
                      }}
                      onDisconnect={() => void disconnect()}
                    />
                  )}
                </div>
              )
            )}
            <button
              type="button"
              data-testid="agent-toggle"
              // The session id once the channel is open: what an agent connects to.
              data-session-id={remoteId ?? undefined}
              onClick={async () => {
                if (armed) {
                  setArmed(false)
                  return setToast('Agent access disabled')
                }
                // Copy inside the click (the id is the session's own); the
                // toast waits for the channel. A blocked clipboard (insecure
                // context) shows the prompt instead, to copy by hand.
                try {
                  await navigator.clipboard.writeText(agentCommand)
                  armToast.current = 'Agent access enabled (prompt copied to clipboard)'
                } catch {
                  armToast.current = `Agent access enabled: ${agentCommand}`
                }
                setArmed(true)
              }}
              aria-label="Remote control"
              aria-pressed={armed}
              title={armed ? 'Disable agent access' : 'Enable agent access and copy the prompt'}
              className={`glass-toggle flex h-8 w-8 shrink-0 items-center justify-center ${armed ? 'is-active' : ''}`}
            >
              <svg
                viewBox="0 0 24 24"
                className="h-4 w-4"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <rect x="4" y="8" width="16" height="11" rx="2" />
                <path d="M12 8V4M9 3h6" />
                <circle cx="9" cy="13" r="1" />
                <circle cx="15" cy="13" r="1" />
              </svg>
            </button>
            <QueryTimeoutChip key={sessionKey} />
          </div>
        )}

        <nav ref={navRef} className="relative ml-auto min-w-0" data-testid="nav">
          <button
            type="button"
            data-testid="nav-menu"
            onClick={() => setNavOpen((o) => !o)}
            aria-expanded={navOpen}
            className="glass-toggle px-3 py-1.5 text-sm md:hidden"
          >
            ☰ {pageTitle(location.pathname)}
          </button>
          {/* One set of controls: an inline row from `md` up, a dropdown panel
              below it, so nothing renders twice. */}
          <div className={`${navOpen ? 'flex' : 'hidden'} ${NAV_PANEL} ${NAV_ROW}`}>
            <SessionSwitcher label={sessionLabel} onSwitch={applySession} />
            <Link
              to="/dashboard"
              data-testid="nav-dashboard"
              onClick={() => setNavOpen(false)}
              className={navLinkClass('/dashboard')}
            >
              Dashboards
            </Link>
            <Link
              to="/explorer"
              data-testid="nav-explorer"
              onClick={() => setNavOpen(false)}
              className={navLinkClass('/explorer')}
            >
              Explorer
            </Link>
            <Link
              to={ready ? '/scripts' : '/connect'}
              data-testid="nav-scripts"
              onClick={() => setNavOpen(false)}
              className={navLinkClass('/scripts')}
            >
              Scripts
            </Link>
            <Link
              to="/hooks"
              data-testid="nav-hooks"
              onClick={() => setNavOpen(false)}
              className={navLinkClass('/hooks')}
            >
              Hooks
            </Link>
            <Link
              to="/connect"
              data-testid="nav-connect"
              onClick={() => setNavOpen(false)}
              className={navLinkClass('/connect')}
            >
              Connect
            </Link>
            <WorkspaceSwitcher workspace={workspace} onSwitch={switchWorkspace} />
          </div>
        </nav>
      </header>

      {/* Every view hydrates from the session, so none may mount before the
          attach has answered. */}
      {sessionChecked ? (
        <Routes>
          {/* Keyed by the workspace and connection too: a switch remounts the
              page, which drops the rows on screen (they came from somewhere
              else now) and brings the text back from the session. */}
          <Route
            path="/scripts"
            element={withDatabase(
              <ScriptsView
                key={`${sessionKey}:${workspace}:${connectionKey(connection)}`}
                pushed={scriptPush}
                onPushConsumed={() => setScriptPush(null)}
                remoteId={remoteId}
                dialect={connection?.type ?? ''}
              />,
            )}
          />
          {/* Old URL, kept for bookmarks and sessions saved before the rename. */}
          <Route
            path="/queries"
            element={
              <Navigate
                to={{ pathname: '/scripts', search: location.search, hash: location.hash }}
                replace
              />
            }
          />
          <Route
            path="/connect"
            element={
              <ConnectView
                key={sessionKey}
                connection={connection}
                setConnection={setConnection}
                listNonce={connectionsNonce}
              />
            }
          />
          <Route
            path="/explorer"
            element={
              <ExplorerView
                connection={connection}
                pushed={explorerPush}
                onPushDone={() => setExplorerPush(null)}
                onSelectDatabase={(db) => void switchDatabase(db)}
              />
            }
          />
          <Route
            path="/dashboard"
            element={
              <DashboardView
                key={`${sessionKey}:${workspace}`}
                pushed={dashboardPush}
                onPushConsumed={() => setDashboardPush(null)}
                runOn={connectionKey(connection)}
                remoteId={remoteId}
                activeConnection={connection?.name ?? null}
                onFederated={showFederated}
                rerunNonce={rerunNonce}
              />
            }
          />
          <Route
            path="/hooks"
            element={
              <HooksView
                key={`${sessionKey}:${workspace}`}
                remoteId={remoteId}
                pushed={hookPush}
                onPushConsumed={() => setHookPush(null)}
              />
            }
          />
          {/* Only `/` picks a landing page. An unknown path is just a bad URL,
              not a landing question. */}
          <Route path="/" element={<Landing to={ready ? '/explorer' : '/connect'} />} />
          <Route path="*" element={<Navigate to="/connect" replace />} />
        </Routes>
      ) : (
        <Loading label="Restoring session…" testid="session-loading" />
      )}
      <Toast message={toast} onDone={() => setToast(null)} />
      {connection?.unlocked === false && (
        <PassphrasePrompt
          title={`${connection.name} is locked`}
          action="Unlock"
          cancelLabel="Disconnect"
          onSubmit={async (passphrase) => {
            const r = await unlockConnection(connection.name, passphrase)
            if (!r.ok) return r.message
            await refreshConnection()
            // Remount the views: what they fetched while locked was refused.
            setSessionKey(`${sessionId()}:${++adoptions.current}`)
            return null
          }}
          onCancel={() => void disconnect()}
        />
      )}
      {taken && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Session open in another tab"
          data-testid="session-taken"
          className="fixed inset-0 z-30 flex items-center justify-center bg-black/50 p-6 backdrop-blur-sm backdrop-grayscale"
        >
          <div className="glass-popover w-80 space-y-3 p-5 text-sm">
            <p className="font-medium text-slate-100">{sessionLabel} is open in another tab.</p>
            <p className="text-slate-400">
              This tab is paused so the two don't overwrite each other.
            </p>
            <div className="flex gap-2">
              <button
                type="button"
                data-testid="session-take-over"
                onClick={() =>
                  void selectSession(sessionId(), true).then((n) => n && applySession(n))
                }
                className="glass-btn-primary px-3 py-1.5"
              >
                Use it here
              </button>
              <button
                type="button"
                data-testid="session-taken-new"
                onClick={() => void selectSession(null).then((n) => n && applySession(n))}
                className="glass-btn px-3 py-1.5"
              >
                New session
              </button>
            </div>
          </div>
        </div>
      )}
    </main>
  )
}

// The right-hand controls: a popover panel below `md`, stripped back to a plain
// row from `md` up.
const NAV_PANEL = 'glass-popover absolute right-0 top-full mt-2 w-56 flex-col gap-2 p-2'
const NAV_ROW =
  'md:static md:mt-0 md:flex md:w-auto md:min-w-0 md:flex-row md:border-0 md:bg-transparent md:p-0 md:shadow-none md:backdrop-filter-none'

function pageTitle(path: string): string {
  if (path.startsWith('/scripts')) return 'Scripts'
  if (path.startsWith('/explorer')) return 'Explorer'
  if (path.startsWith('/dashboard')) return 'Dashboards'
  if (path.startsWith('/hooks')) return 'Hooks'
  return 'Connect'
}

function App() {
  return (
    <BrowserRouter>
      <Shell />
    </BrowserRouter>
  )
}

export default App
