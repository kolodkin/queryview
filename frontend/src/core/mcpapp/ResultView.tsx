// What run_sql's MCP Apps view shows for one tool result: the results grid,
// capped in height so a long result scrolls inside the chat's frame, over a
// row count; or the refusal's message.

import { ResultsTable } from '../results/ResultsTable'
import type { SqlResult } from './toolResult'

export function ResultView({ result }: { result: SqlResult }) {
  if (!result.ok) {
    return (
      <p data-testid="mcp-result-error" className="p-2 font-mono text-sm text-rose-300">
        {result.message}
      </p>
    )
  }
  const { columns, types, rows, truncated } = result
  return (
    <div className="flex flex-col gap-1 p-1">
      <ResultsTable
        testid="mcp-result"
        columns={columns}
        types={Object.fromEntries(columns.map((c, i) => [c, types[i]]))}
        rows={rows}
        shownIdx={columns.map((_, i) => i)}
        className="max-h-[30rem]"
      />
      <p data-testid="mcp-result-count" className="px-1 text-xs text-slate-400">
        {rows.length} {rows.length === 1 ? 'row' : 'rows'}
        {truncated && ' (truncated)'}
      </p>
    </div>
  )
}
