// What a page's URL carries of the session (docs/user_guide/session.md,
// "Links carry the connection"): `connection` and `db` on every page but
// Connect, and the Explorer's `field` / `order` choices. Pure, so the shell and
// the Explorer agree on one spelling.

import type { OrderCol } from '../core'

// `search` with `connection` and `db` set to `c` (dropped when absent), or
// null when it already says so — the caller then needn't navigate. A
// connection with one database or none has no choice to record: no `db`. A
// DuckDB folder (a `root`) always keeps its own: its list is only nearby folders.
export function withConnection(
  search: string,
  c: { name: string; database: string | null; databases: string[]; root?: string } | null,
): string | null {
  const params = new URLSearchParams(search)
  const db = c && (c.root !== undefined || c.databases.length > 1) ? c.database : null
  if (params.get('connection') === (c?.name ?? null) && params.get('db') === db) return null
  params.delete('connection')
  params.delete('db')
  if (c) params.set('connection', c.name)
  if (db) params.set('db', db)
  const next = params.toString()
  return next ? `?${next}` : ''
}

// `name:asc` / `name:desc`, split at the last colon so a name may hold one.
export function encodeOrder(order: OrderCol[]): string[] {
  return order.map((o) => `${o.name}:${o.dir.toLowerCase()}`)
}

// Entries with no valid direction are skipped.
export function decodeOrder(raw: string[]): OrderCol[] {
  return raw.flatMap((s) => {
    const at = s.lastIndexOf(':')
    const dir = s.slice(at + 1).toUpperCase()
    return at > 0 && (dir === 'ASC' || dir === 'DESC')
      ? [{ name: s.slice(0, at), dir: dir as OrderCol['dir'] }]
      : []
  })
}
