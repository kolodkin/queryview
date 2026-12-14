// Entry of run_sql's MCP Apps view (vite.mcpapp.config.ts → mcp_app.js, which
// the backend inlines into ui://queryview/result.html). Runs in the chat
// client's sandboxed frame, never in the app: it speaks the MCP Apps
// postMessage protocol to the host and renders the tool result it is handed.
// See docs/architecture/mcp.md#result-view.

import { createRoot } from 'react-dom/client'

import css from './core/kernel.css?inline'
import { ResultView } from './core/mcpapp/ResultView'
import { parseToolResult } from './core/mcpapp/toolResult'

const INIT_ID = 1

function post(msg: Record<string, unknown>): void {
  window.parent.postMessage({ jsonrpc: '2.0', ...msg }, '*')
}

const style = document.createElement('style')
style.textContent = `${css}\nhtml{color-scheme:dark;background:#0b1020}body{margin:0}`
document.head.append(style)
const root = createRoot(document.getElementById('root')!)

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
  if (msg?.id === INIT_ID && !msg.method) post({ method: 'ui/notifications/initialized' })
  else if (msg?.method === 'ui/notifications/tool-result')
    root.render(<ResultView result={parseToolResult(msg.params ?? {})} />)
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
