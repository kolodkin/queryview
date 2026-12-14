// run_sql's tool result, as its MCP Apps view receives it: the structured
// result when the host passes one, else the JSON text block every client gets.

import type { Cell } from '../results/rows'

export type SqlResult =
  | { ok: true; columns: string[]; types: string[]; rows: Cell[][]; truncated: boolean }
  | { ok: false; message: string }

type ToolResult = { structuredContent?: unknown; content?: { type: string; text?: string }[] }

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
