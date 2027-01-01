// The widget half of the dashboard frame channel (docs/user_guide/dashboard_authoring.md, "Widgets").
// A `<qv-select-view>` in the frame names one of the dashboard's queries and
// sends values only; the host substitutes and runs the dashboard's own SQL. A
// searching `<qv-param>` names its param and sends the typed text.

import type { Field, OrderCol } from '../presentation/FieldPickers'
import { cellText, type Cell, type ColumnMeta } from '../results/rows'
import { MAX_TEXT_PARAM } from './params'

export type WidgetRequest =
  | {
      type: 'widget-query'
      id: string
      query: string
      limit: number
      offset: number
      orderBy: OrderCol[]
    }
  | { type: 'widget-describe'; id: string; query: string }
  | { type: 'widget-csv'; query: string; limit: number; offset: number; orderBy: OrderCol[] }
  | { type: 'widget-options'; id: string; param: string; text: string; limit: number }

export type WidgetReply =
  | {
      type: 'widget-result'
      id: string
      ok: true
      meta: ColumnMeta[]
      data: Cell[][]
      // No rows follow. Only a rendered file (./fileHost.ts) knows; a server has no total.
      last?: boolean
    }
  | { type: 'widget-result'; id: string; ok: false; message: string }
  | { type: 'widget-fields'; id: string; ok: true; fields: Field[] }
  | { type: 'widget-fields'; id: string; ok: false; message: string }

// The largest page a widget asks for. The backend clamps to this too;
// rejecting here keeps a forged message from reaching it at all.
export const MAX_LIMIT = 1000

// How many matches a searching `<qv-param>` lists, and the most its `limit` may
// ask for. The host asks for one more, which tells whether there are more.
export const DEFAULT_SUGGESTIONS = 10
export const MAX_SUGGESTIONS = 100

export type Suggestion = {
  value: string
  label: string
  // Another match has the same label, so the value is shown beside it.
  repeated: boolean
}

// An options_query's rows as matches: column 1 the value, column 2 its label.
// A NULL or empty value cannot be picked; a missing or empty label is the value.
export function suggestions(
  rows: Cell[][],
  limit: number,
): { options: Suggestion[]; more: boolean } {
  const options = rows
    .slice(0, limit)
    .map(([value, label]) => ({
      value: cellText(value ?? null),
      label: cellText(label ?? null) || cellText(value ?? null),
    }))
    .filter((o) => o.value !== '')
  return {
    options: options.map((o) => ({
      ...o,
      repeated: options.filter((other) => other.label === o.label).length > 1,
    })),
    more: rows.length > limit,
  }
}

function parseOrderBy(raw: unknown): OrderCol[] | null {
  if (!Array.isArray(raw)) return null
  const out: OrderCol[] = []
  for (const o of raw) {
    if (!o || typeof o !== 'object') return null
    const { name, dir } = o as Record<string, unknown>
    if (typeof name !== 'string' || name === '') return null
    if (dir !== 'ASC' && dir !== 'DESC') return null
    out.push({ name, dir })
  }
  return out
}

// A widget message from the frame, or null for anything else or anything
// malformed. Never carries SQL: `query` and `param` are names the host looks up.
export function parseWidgetRequest(data: unknown): WidgetRequest | null {
  if (typeof data !== 'object' || data === null) return null
  const m = data as Record<string, unknown>
  if (m.type === 'widget-options') {
    const { id, param, text, limit } = m
    return typeof id === 'string' &&
      typeof param === 'string' &&
      typeof text === 'string' &&
      text.length <= MAX_TEXT_PARAM &&
      Number.isInteger(limit) &&
      (limit as number) >= 1 &&
      (limit as number) <= MAX_SUGGESTIONS
      ? { type: m.type, id, param, text, limit: limit as number }
      : null
  }
  if (typeof m.query !== 'string' || m.query === '') return null
  if (m.type === 'widget-describe') {
    return typeof m.id === 'string' ? { type: m.type, id: m.id, query: m.query } : null
  }
  if (m.type !== 'widget-query' && m.type !== 'widget-csv') return null
  const { limit, offset } = m
  if (!Number.isInteger(limit) || (limit as number) < 1 || (limit as number) > MAX_LIMIT)
    return null
  if (!Number.isInteger(offset) || (offset as number) < 0) return null
  const orderBy = parseOrderBy(m.order_by)
  if (!orderBy) return null
  const page = { query: m.query, limit: limit as number, offset: offset as number, orderBy }
  if (m.type === 'widget-csv') return { type: m.type, ...page }
  return typeof m.id === 'string' ? { type: m.type, id: m.id, ...page } : null
}

// The answer to a widget message that failed parseWidgetRequest, so the widget
// waiting on that id shows an error instead of hanging; null when the message
// isn't an identifiable widget request.
export function rejectedWidgetReply(data: unknown): WidgetReply | null {
  if (typeof data !== 'object' || data === null) return null
  const { type, id } = data as Record<string, unknown>
  if (typeof id !== 'string') return null
  if (type !== 'widget-query' && type !== 'widget-describe' && type !== 'widget-options')
    return null
  return failureReply(type, id, 'Bad request')
}

// The failed answer to a widget request that expects one.
export function failureReply(
  type: 'widget-query' | 'widget-describe' | 'widget-options',
  id: string,
  message: string,
): WidgetReply {
  return {
    type: type === 'widget-describe' ? 'widget-fields' : 'widget-result',
    id,
    ok: false,
    message,
  }
}

// The queries `<qv-select-view>` tags own, distinct and in order. The host
// leaves these out of the up-front run: each runs for its widget alone.
export function widgetQueryNames(html: string): string[] {
  const names = new Set<string>()
  // The lookbehind keeps `data-query=` from reading as `query=`.
  const tag = /<qv-select-view\b[^>]*?(?<![-\w])query\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/gi
  for (const m of html.matchAll(tag)) {
    const name = m[1] ?? m[2] ?? m[3]
    if (name) names.add(name)
  }
  return [...names]
}

// `order-by="day desc, name"`: comma-separated columns, ASC unless `desc`.
export function parseOrderByAttr(attr: string | null): OrderCol[] {
  return parseFieldsAttr(attr).map((part) => {
    const m = /^(.*?)(?:\s+(asc|desc))?$/i.exec(part)!
    return { name: m[1], dir: m[2]?.toUpperCase() === 'DESC' ? 'DESC' : 'ASC' }
  })
}

// `fields="day, revenue"`: the columns shown at first.
export function parseFieldsAttr(attr: string | null): string[] {
  return (attr ?? '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)
}
