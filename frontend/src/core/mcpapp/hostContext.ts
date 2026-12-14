// The light/dark theme a host message names, for run_sql's MCP Apps view: the
// initialize result's hostContext, or a host-context-changed notification,
// which carries only the fields that changed.

export type Theme = 'light' | 'dark'

type HostMessage = { id?: unknown; method?: string; params?: unknown; result?: unknown }

export function hostTheme(msg: HostMessage): Theme | null {
  const ctx =
    msg.method === 'ui/notifications/host-context-changed'
      ? msg.params
      : msg.method === undefined
        ? (msg.result as { hostContext?: unknown } | undefined)?.hostContext
        : undefined
  const theme = (ctx as { theme?: unknown } | undefined)?.theme
  return theme === 'light' || theme === 'dark' ? theme : null
}
