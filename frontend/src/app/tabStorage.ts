// The app's only browser-storage touchpoint, for what belongs to one tab: its
// identity and the condition it ran. The server holds state. `sessionStorage`
// survives a refresh but never crosses to a new tab, which is exactly the
// distinction the session claim needs.
//
// Access can throw (private windows, blocked site data), so reads and writes
// fall back to a module-level map: the tab works for its lifetime, it just
// cannot re-attach after a refresh.

export const TAB_KEY = 'qv_tab'
export const SESSION_KEY = 'qv_session'
// The unlock token of the locked connection this tab is on (docs/user_guide/connect.md#locked-connections).
export const TOKEN_KEY = 'qv_token'
// The Where condition this tab last ran, so a reload runs it and a link's waits for Enter.
export const WHERE_KEY = 'qv_where'

const memory = new Map<string, string>()

export function tabRead(key: string): string | null {
  try {
    const stored = sessionStorage.getItem(key)
    if (stored !== null) return stored
  } catch {
    /* fall through to the in-memory copy */
  }
  return memory.get(key) ?? null
}

export function tabWrite(key: string, value: string): void {
  memory.set(key, value)
  try {
    sessionStorage.setItem(key, value)
  } catch {
    /* non-persistent contexts still work within the tab's lifetime */
  }
}
