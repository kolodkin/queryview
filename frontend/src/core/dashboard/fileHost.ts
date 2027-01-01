// The host of a page `queryview render` wrote (docs/specs/render.md, "The
// page"): it answers the widgets as a dashboard's host does (./frameHost.ts),
// from the rows in the page instead of a server.

import { cellText, type Cell, type QueryRows } from '../results/rows'
import type { OrderCol } from '../presentation/FieldPickers'
import { answerWidget, type WidgetPost } from './frameHost'
import { parseWidgetRequest, rejectedWidgetReply } from './widgetChannel'

const order = <T>(a: T, b: T) => (a < b ? -1 : a > b ? 1 : 0)
const decimal = (v: Cell) => /^(-?\d+)(?:\.(\d+))?$/.exec(cellText(v))

// A value as a number, null when it is none. Infinities, NaN and integers past
// 2^53 are text in the data.
function number(v: Cell): number | null {
  if (typeof v === 'number') return v
  if (typeof v !== 'string' || v.trim() === '') return null
  const special = /^([+-]?)(inf(?:inity)?|nan)$/i.exec(v)
  if (special) {
    if (special[2].toLowerCase() === 'nan') return NaN
    return special[1] === '-' ? -Infinity : Infinity
  }
  return Number.isNaN(Number(v)) ? null : Number(v)
}

// NaN is the largest, as in Postgres. Two long integers or decimals can be equal
// as numbers, so their digits decide, as integers of one scale.
function byNumber(a: Cell, b: Cell): number {
  const [x, y] = [number(a)!, number(b)!]
  const c = Number(Number.isNaN(x)) - Number(Number.isNaN(y)) || order(x, y)
  const [p, q] = [decimal(a), decimal(b)]
  if (c || !p || !q) return c
  const scale = Math.max(p[2]?.length ?? 0, q[2]?.length ?? 0)
  const digits = (m: RegExpExecArray) => BigInt(m[1] + (m[2] ?? '').padEnd(scale, '0'))
  return order(digits(p), digits(q))
}
const byText = (a: Cell, b: Cell) => order(cellText(a), cellText(b))

// The rows in `orderBy`'s order, nulls last in either direction.
export function sortRows({ meta, data }: QueryRows, orderBy: OrderCol[]): Cell[][] {
  const keys = orderBy.flatMap(({ name, dir }) => {
    const at = meta.findIndex((c) => c.name === name)
    if (at < 0) return []
    // One rule for the whole column: mixing them pair by pair would not be an order.
    const numeric = data.every((row) => row[at] === null || number(row[at]) !== null)
    return [{ at, compare: numeric ? byNumber : byText, sign: dir === 'DESC' ? -1 : 1 }]
  })
  return [...data].sort((x, y) => {
    for (const { at, compare, sign } of keys) {
      const [a, b] = [x[at], y[at]]
      const c =
        a === null || b === null ? Number(a === null) - Number(b === null) : sign * compare(a, b)
      if (c) return c
    }
    return 0
  })
}

export function toCsv(columns: string[], rows: Cell[][]): string {
  const cell = (v: Cell) => {
    const text = cellText(v)
    return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text
  }
  return [columns, ...rows].map((row) => row.map(cell).join(',')).join('\n')
}

// What the query endpoints would reply, read from the page's `results`.
export function filePost(results: Record<string, QueryRows>): WidgetPost {
  return async (_kind, req) => {
    const result = 'query' in req ? results[req.query] : undefined
    if (!result) return { ok: false, message: 'not in this file' }
    if (req.type === 'widget-describe') return { ok: true, fields: result.meta }
    if (req.type === 'widget-options') return { ok: false, message: 'not in this file' }
    const end = req.offset + req.limit
    const data = sortRows(result, req.orderBy).slice(req.offset, end)
    if (req.type === 'widget-csv') {
      const columns = result.meta.map((c) => c.name)
      return { ok: true, output: toCsv(columns, data) }
    }
    return { ok: true, meta: result.meta, data, last: end >= result.data.length }
  }
}

// Host this page's own widgets when it is a rendered file. Runs before the
// widgets are defined, so its listener is the first.
export function hostFile(): void {
  const el = document.querySelector('script[type="application/json"]#qv-rendered')
  if (!el) return
  const post = filePost(JSON.parse(el.textContent ?? '{}'))
  // The widgets talk to `window.parent`. In a frame that is someone else's page.
  Object.defineProperty(window, 'parent', { value: window })
  window.addEventListener('message', (e) => {
    if (e.source !== window) return
    const req = parseWidgetRequest(e.data)
    const rejected = req ? null : rejectedWidgetReply(e.data)
    if (!req && !rejected) return
    // The widget listens on this window too: it would take its request for the reply.
    e.stopImmediatePropagation()
    if (!req) return window.postMessage(rejected, '*')
    void answerWidget(req, post, console.error).then((r) => r && window.postMessage(r, '*'))
  })
}
