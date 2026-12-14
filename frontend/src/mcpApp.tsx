// Entry of run_sql's MCP Apps view (vite.mcpapp.config.ts → mcp_app.js, which
// the backend inlines into ui://queryview/result.html). Runs in the chat
// client's sandboxed frame, never in the app: it speaks the MCP Apps
// postMessage protocol to the host, renders the tool result it is handed, and
// pages it by calling the server's tools through the host.
// See docs/architecture/mcp.md#result-view.

import { createRoot } from 'react-dom/client'

import css from './core/kernel.css?inline'
import { hostTheme, type Theme } from './core/mcpapp/hostContext'
import { ResultView } from './core/mcpapp/ResultView'
import pageCss from './core/mcpapp/theme.css?inline'
import { parseToolResult, type CallTool, type ToolResult } from './core/mcpapp/toolResult'

const INIT_ID = 1
let nextId = INIT_ID + 1
const pending = new Map<unknown, (r: ToolResult) => void>()
// The tool call's arguments: the SQL and target a page re-runs.
let args: Record<string, unknown> = {}
let shown = 0

function post(msg: Record<string, unknown>): void {
  window.parent.postMessage({ jsonrpc: '2.0', ...msg }, '*')
}

const style = document.createElement('style')
style.textContent = `${css}\n${pageCss}`
document.head.append(style)

function applyTheme(theme: Theme | null): void {
  if (theme) document.documentElement.dataset.theme = theme
}
// The system's theme until the host names one.
applyTheme(matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark')
const root = createRoot(document.getElementById('root')!)

const callTool: CallTool = (name, a) =>
  new Promise((resolve) => {
    const id = nextId++
    pending.set(id, resolve)
    post({ id, method: 'tools/call', params: { name, arguments: a } })
  })

// The frame can't size itself: the host is told the content's height.
new ResizeObserver(() =>
  post({
    method: 'ui/notifications/size-changed',
    params: { height: document.body.offsetHeight },
  }),
).observe(document.body)

window.addEventListener('message', (e) => {
  if (e.source !== window.parent) return
  const msg = e.data
  applyTheme(hostTheme(msg ?? {}))
  const reply = !msg?.method && pending.get(msg?.id)
  if (reply) {
    pending.delete(msg.id)
    reply(msg.error ? { structuredContent: { ok: false, message: msg.error.message } } : msg.result)
  } else if (msg?.id === INIT_ID && !msg.method) post({ method: 'ui/notifications/initialized' })
  else if (msg?.method === 'ui/notifications/tool-input') args = msg.params?.arguments ?? {}
  else if (msg?.method === 'ui/notifications/tool-result')
    // Keyed, so a new result starts a new grid.
    root.render(
      <ResultView
        key={++shown}
        result={parseToolResult(msg.params ?? {})}
        args={args}
        callTool={callTool}
      />,
    )
  // A host request (ping, teardown) needs an answer; there is nothing to do first.
  else if (msg?.method && msg.id !== undefined) post({ id: msg.id, result: {} })
})

post({
  id: INIT_ID,
  method: 'ui/initialize',
  params: {
    protocolVersion: '2026-01-26',
    appInfo: { name: 'queryview', version: '1' },
    appCapabilities: {},
  },
})
