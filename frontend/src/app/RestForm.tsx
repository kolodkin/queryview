// A REST endpoint's parameters (docs/user_guide/explorer.md, "REST endpoints").
// It keeps the values being typed to itself; `onRun` gets them on Run.

import { useId, useState } from 'react'

import { SearchPanel, useCopy, useDismiss } from '../core'
import { buildRequest, missing, type RestParam, type RestValues } from './restRequest'

export function RestForm({
  query,
  params,
  initial,
  busy,
  onRun,
}: {
  query: string
  params: RestParam[]
  initial: RestValues
  busy: boolean
  onRun: (values: RestValues) => void
}) {
  const required = params.filter((p) => p.required)
  const optional = params.filter((p) => !p.required)
  // Required ones first and always shown; `id` keeps a row's input as others go.
  const [rows, setRows] = useState(() => {
    const given = new Map(initial)
    const first: RestValues = required.map((p) => [p.name, given.get(p.name) ?? ''])
    const rest = initial.filter(([name]) => !required.some((p) => p.name === name))
    return [...first, ...rest].map(([name, value], id) => ({ id, name, value }))
  })
  const [adding, setAdding] = useState(false)
  const [copied, copy] = useCopy()
  const ref = useDismiss<HTMLDivElement>(adding, () => setAdding(false))

  const values: RestValues = rows.map((r) => [r.name, r.value])
  const unfilled = missing(params, values)
  const request = buildRequest(query, params, values)
  const left = optional.filter((p) => !rows.some((r) => r.name === p.name))

  function add(name: string) {
    setRows((rs) => [...rs, { id: Math.max(-1, ...rs.map((r) => r.id)) + 1, name, value: '' }])
    setAdding(false)
  }
  const change = (id: number, patch: { name?: string; value?: string }) =>
    setRows((rs) => rs.map((r) => (r.id === id ? { ...r, ...patch } : r)))

  // The parameter list has a form of its own for its search box, and forms do
  // not nest: these fields join theirs by id.
  const form = useId()
  const inputClass = 'glass-input px-2 py-1 text-xs'
  return (
    <div
      data-testid="rest-params"
      className="space-y-2 rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2"
    >
      <form
        id={form}
        onSubmit={(e) => {
          e.preventDefault()
          if (!unfilled.length && !busy) onRun(values)
        }}
      />
      <div className="flex flex-wrap items-center gap-2">
        {rows.map(({ id, name, value }) => {
          const p = params.find((q) => q.name === name)
          const field = {
            form,
            value,
            'aria-label': name || 'Value',
            'data-testid': 'rest-param-value',
            'data-param': name,
          }
          return (
            <span key={id} className="flex items-center gap-1 text-xs text-slate-200">
              {p ? (
                <span className="font-medium">
                  {name}
                  {p.required && <span className="text-amber-300"> *</span>}
                </span>
              ) : (
                <input
                  form={form}
                  value={name}
                  onChange={(e) => change(id, { name: e.target.value })}
                  placeholder="name"
                  aria-label="Parameter name"
                  data-testid="rest-param-name"
                  autoComplete="off"
                  spellCheck={false}
                  autoFocus={!name}
                  className={`${inputClass} w-28`}
                />
              )}
              {p?.options && !p.many ? (
                <select
                  {...field}
                  onChange={(e) => change(id, { value: e.target.value })}
                  className={inputClass}
                >
                  <option value="">—</option>
                  {/* A link may carry a value the schema does not list. */}
                  {[...new Set([...p.options, ...(value ? [value] : [])])].map((o) => (
                    <option key={o}>{o}</option>
                  ))}
                </select>
              ) : (
                <input
                  {...field}
                  list={p?.options ? `${form}${id}` : undefined}
                  onChange={(e) => change(id, { value: e.target.value })}
                  placeholder={p?.options?.join(', ') ?? p?.type ?? 'value'}
                  title={p?.many ? 'Separate several values with commas' : undefined}
                  autoComplete="off"
                  spellCheck={false}
                  className={`${inputClass} w-40`}
                />
              )}
              {p?.options && p.many && (
                <datalist id={`${form}${id}`}>
                  {p.options.map((o) => (
                    <option key={o} value={o} />
                  ))}
                </datalist>
              )}
              {!p?.required && (
                <button
                  type="button"
                  data-testid="rest-param-remove"
                  aria-label={`Remove ${name || 'parameter'}`}
                  onClick={() => setRows((rs) => rs.filter((r) => r.id !== id))}
                  className="text-slate-400 hover:text-red-400"
                >
                  ×
                </button>
              )}
            </span>
          )
        })}
        <div ref={ref} className="relative">
          <button
            type="button"
            data-testid="rest-add"
            disabled={optional.length > 0 && left.length === 0}
            onClick={() => (optional.length ? setAdding((a) => !a) : add(''))}
            className="glass-btn px-2.5 py-1 text-xs"
          >
            + Add parameter
          </button>
          {adding && (
            <SearchPanel
              items={left}
              nameOf={(p) => p.name}
              noun="parameters"
              testid="rest-add-panel"
              isSelected={() => false}
              onPick={(p) => add(p.name)}
              itemProps={(p) => ({ 'data-testid': 'rest-add-item', 'data-param': p.name })}
              className="left-0 w-72 max-h-80"
              renderItem={(p) => (
                <>
                  <span className="max-w-[60%] truncate text-slate-300">{p.name}</span>
                  <span className="min-w-0 flex-1 truncate text-right font-mono text-[10px] text-slate-500">
                    {p.type}
                  </span>
                </>
              )}
            />
          )}
        </div>
        <button
          type="submit"
          form={form}
          data-testid="rest-run"
          disabled={busy || unfilled.length > 0}
          title={unfilled.length ? `Fill in ${unfilled.join(', ')}` : undefined}
          className="glass-btn-primary px-3 py-1 text-xs"
        >
          Run
        </button>
      </div>
      <div className="flex items-center gap-2 text-xs text-slate-400">
        <code data-testid="rest-request" title={request} className="min-w-0 truncate">
          {request}
        </code>
        <button
          type="button"
          data-testid="rest-copy"
          onClick={() => void copy(request)}
          className="glass-btn shrink-0 px-2 py-0.5"
        >
          {copied ? 'Copied' : 'Copy'}
        </button>
      </div>
    </div>
  )
}
