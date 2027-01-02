// What a page's URL carries of the session (docs/user_guide/session.md,
// "Links carry the connection"): `connection` and `db` on every page but
// Connect, and the Explorer's `field` / `order` / `where` / `view` / `row` /
// `aggregate` choices. Pure, so
// the shell and the Explorer agree on one spelling.

import { PAGE_VIEWS, type GraphMode, type OrderCol } from '../core'
import { DRIVERS } from './drivers'

// A `/connect?new=<type>&<field>=…` link's form (docs/user_guide/connect.md,
// "A link that fills the form"), or null without a known type. The secret and
// where it is sent (TYPED) are never read and come back blank: a link must
// not choose where the password the user types goes.
const TYPED = new Set(['password', 'host', 'url', 'token_url', 'schema_url', 'base_url'])

export function formFromLink(
  search: string,
): { type: string; values: Record<string, string> } | null {
  const params = new URLSearchParams(search)
  const type = params.get('new') ?? ''
  if (!Object.hasOwn(DRIVERS, type)) return null
  const values: Record<string, string> = {}
  for (const { key } of DRIVERS[type].fields) {
    if (TYPED.has(key)) values[key] = ''
    else if (params.has(key)) values[key] = params.get(key) ?? ''
  }
  return { type, values }
}

// `search` with `connection` and `db` set to `c` (dropped when absent), or
// null when it already says so — the caller then needn't navigate. `db` only
// where the user picks the database; a set **Database** or a file has none.
export function withConnection(
  search: string,
  c: { name: string; database: string | null; picksDatabase?: boolean } | null,
): string | null {
  const params = new URLSearchParams(search)
  const db = c?.picksDatabase ? c.database : null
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

// null for no view, or one the page does not have.
export const decodeView = (raw: string | null): GraphMode | null =>
  PAGE_VIEWS.find((v) => v === raw) ?? null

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
