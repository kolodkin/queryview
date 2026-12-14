// What run_sql's MCP Apps view shows for one tool result: the dashboard grid,
// paged through the server (see toolResult.ts), or the refusal's message.

import { useState } from 'react'

import { SelectView } from '../widgets/SelectView'
import { pageLimit, resultSource, type CallTool, type SqlResult } from './toolResult'

export function ResultView({
  result,
  args,
  callTool,
}: {
  result: SqlResult
  args: Record<string, unknown>
  callTool: CallTool
}) {
  // Built once: a new source would re-run page one.
  const [source] = useState(() => (result.ok ? resultSource(args, result, callTool) : null))
  if (!result.ok || !source) {
    return (
      <p data-testid="mcp-result-error" className="p-2 font-mono text-sm text-rose-300">
        {result.ok ? '' : result.message}
      </p>
    )
  }
  return <SelectView query="" limit={pageLimit(args)} source={source} />
}
