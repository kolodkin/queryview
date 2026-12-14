// run_sql's tool result, as its MCP Apps view receives it: the structured
// result when the host passes one, else the JSON text block every client gets.
// resultSource turns it into the grid's pages.

import { MAX_LIMIT } from '../dashboard/widgetChannel'
import type { Cell } from '../results/rows'
import type { PageSource } from '../widgets/SelectView'

export type SqlResult =
  | { ok: true; columns: string[]; types: string[]; rows: Cell[][]; truncated: boolean }
  | { ok: false; message: string }

export type ToolResult = {
  structuredContent?: unknown
  content?: { type: string; text?: string }[]
}

// tools/call through the host; a refused call resolves as an {ok: false} result.
export type CallTool = (name: string, args: Record<string, unknown>) => Promise<ToolResult>

export function parseToolResult(result: ToolResult): SqlResult {
  let r = result.structuredContent as Record<string, unknown> | undefined
  if (!r) {
    try {
      r = JSON.parse(result.content?.find((c) => c.type === 'text')?.text ?? '')
    } catch {
      r = undefined
    }
  }
  if (r?.ok === false) return { ok: false, message: String(r.message) }
  if (!r?.ok) return { ok: false, message: 'no result' }
  // A statement without a result set has null columns.
  return {
    ok: true,
    columns: (r.columns as string[] | null) ?? [],
    types: (r.types as string[] | null) ?? [],
    rows: (r.rows as Cell[][] | null) ?? [],
    truncated: r.truncated === true,
  }
}

// The grid's page size: run_sql's limit, within what the grid pages by.
export function pageLimit(args: Record<string, unknown>): number {
  const n = Math.trunc(Number(args.limit ?? 1000))
  return Number.isFinite(n) ? Math.min(MAX_LIMIT, Math.max(1, n)) : MAX_LIMIT
}

const fieldsOf = (r: { columns: string[]; types: string[] }) =>
  r.columns.map((name, i) => ({ name, type: r.types[i] ?? '' }))

function asRows(r: SqlResult) {
  return r.ok ? { ok: true as const, meta: fieldsOf(r), data: r.rows } : r
}

// Page one is the result in hand; the others re-run run_sql's SQL, on the same
// target, through the app-only run_sql_page.
export function resultSource(
  args: Record<string, unknown>,
  result: Extract<SqlResult, { ok: true }>,
  callTool: CallTool,
): PageSource {
  return {
    first: asRows({ ...result, rows: result.rows.slice(0, pageLimit(args)) }),
    run: async (p) =>
      asRows(
        parseToolResult(
          await callTool('run_sql_page', {
            session_id: args.session_id,
            sql: args.sql,
            connection: args.connection,
            database: args.database,
            limit: p.limit,
            offset: p.offset,
            order_by: p.orderBy,
          }),
        ),
      ),
    describe: async () => ({ ok: true, fields: fieldsOf(result) }),
  }
}
