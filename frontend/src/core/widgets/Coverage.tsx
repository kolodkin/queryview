// `<qv-coverage>`: a bar, a percentage and `<value> of <total>`. Takes the two
// numbers (`value`, `total`), or row 1 of a dashboard query (`query`,
// `value-column`, `total-column`), read from `window.queries` like a
// data-qv-query element. Colours follow the text around it, so it reads in a
// table cell and on the page. See docs/user_guide/dashboard_authoring.md, "Widgets".

import { useEffect, useReducer } from 'react'

import type { DashboardResults } from '../dashboard/srcDoc'
import { coverage } from './coverageMath'
import { onParamsResults } from './frameChannel'

function bound(query: string, column: string | null): unknown {
  const queries = (window as Window & { queries?: DashboardResults }).queries
  const cols = queries && Object.hasOwn(queries, query) ? queries[query] : null
  return cols && column && Object.hasOwn(cols, column) ? (cols[column][0] ?? null) : null
}

export function Coverage({
  value,
  total,
  query,
  valueColumn,
  totalColumn,
  emptyText,
  color,
}: {
  value: string | null
  total: string | null
  query: string | null
  valueColumn: string | null
  totalColumn: string | null
  emptyText: string
  // Any CSS colour for the bar; the theme accent when absent.
  color: string | null
}) {
  // The prologue's listener was added first, so window.queries is already
  // updated when this one runs.
  const [, reread] = useReducer((n: number) => n + 1, 0)
  useEffect(() => (query ? onParamsResults(reread) : undefined), [query])

  const c = query
    ? coverage(bound(query, valueColumn), bound(query, totalColumn))
    : coverage(value, total)
  const over = c?.over ? c.label : null
  useEffect(() => {
    if (over) console.warn(`<qv-coverage>: value above total (${over})`)
  }, [over])

  if (!c) {
    return (
      <div data-testid="qv-coverage" className="text-right text-sm opacity-60">
        {emptyText}
      </div>
    )
  }
  return (
    <div
      data-testid="qv-coverage"
      role="img"
      title={c.label}
      aria-label={c.label}
      className="text-right text-sm whitespace-nowrap"
    >
      <div className="inline-flex items-center gap-2">
        <span className="inline-block h-[14px] w-[128px] overflow-hidden rounded-full bg-slate-500/25">
          <span
            data-testid="qv-coverage-bar"
            className="block h-full rounded-full bg-[var(--qv-accent)]"
            style={{ width: `${c.fill * 100}%`, background: color ?? undefined }}
          />
        </span>
        <b>{c.percent}</b>
      </div>
      <div className="font-mono text-xs opacity-60">{c.text}</div>
    </div>
  )
}
