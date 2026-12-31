// `<qv-param name multiline? limit?>`: the selector for one dashboard param, so a dashboard
// needn't draw its own. Reads `window.params` and asks for a re-run through
// `window.setParams`, the page's existing channel (see ../dashboard/srcDoc.ts).

import { type FocusEvent, useEffect, useState } from 'react'

import { isKept, MAX_TEXT_PARAM, type ResolvedParam } from '../dashboard/params'
import { DEFAULT_SUGGESTIONS } from '../dashboard/widgetChannel'
import { timeAgo } from '../timeAgo'
import { onParamsResults } from './frameChannel'
import { SearchSelect } from './SearchSelect'

type FrameWindow = Window & {
  params?: ResolvedParam[]
  setParams?: (values: Record<string, string | boolean>) => void
}

const frame = () => window as FrameWindow

export function ParamSelect({
  name,
  multiline,
  limit = DEFAULT_SUGGESTIONS,
}: {
  name: string
  multiline: boolean
  limit?: number
}) {
  const [params, setParams] = useState<ResolvedParam[]>(() => frame().params ?? [])

  // The prologue's listener was added first, so window.params is already
  // updated when this one runs.
  useEffect(() => onParamsResults(() => setParams([...(frame().params ?? [])])), [])

  const param = params.find((p) => p.name === name)
  // An `each` is a list nobody picks from: its queries run on every option.
  if (!param || param.kind === 'each') return null

  // Every selector's value goes along: the host re-defaults any it isn't sent.
  // Not a text's or a search's: the host keeps those, which this copy may predate.
  function choose(value: string | boolean) {
    const values: Record<string, string | boolean> = {}
    for (const p of params) {
      if (!isKept(p) && p.kind !== 'each')
        values[p.name] = p.kind === 'dimension' ? p.value !== '' : p.value
    }
    values[name] = value
    frame().setParams?.(values)
  }

  // Uncontrolled, keyed on the value: typing stays local until the box is left.
  const textBox = {
    'data-testid': 'qv-param',
    defaultValue: param.value,
    readOnly: param.readonly,
    maxLength: MAX_TEXT_PARAM,
    onBlur: (e: FocusEvent<HTMLInputElement | HTMLTextAreaElement>) => {
      // A textarea's value has every line break as \n.
      if (e.target.value !== param.value.replace(/\r\n?/g, '\n')) choose(e.target.value)
    },
    className: 'glass-input px-2 py-1 text-sm',
  }

  return (
    <label className="inline-flex flex-wrap items-center gap-2 rounded-lg bg-slate-900 px-2 py-1 text-sm text-slate-200">
      <span className="text-slate-400">{name}</span>
      {param.kind === 'text' && (multiline || /[\r\n]/.test(param.value)) ? (
        // Also for any value with line breaks, which a one-line box would drop.
        <textarea key={param.value} rows={3} {...textBox} />
      ) : param.kind === 'text' ? (
        <input
          type="text"
          key={param.value}
          {...textBox}
          onKeyDown={(e) => {
            // Not the Enter that accepts an IME candidate.
            if (e.key === 'Enter' && !e.nativeEvent.isComposing) e.currentTarget.blur()
          }}
        />
      ) : param.kind === 'dimension' ? (
        <input
          type="checkbox"
          data-testid="qv-param"
          checked={param.value !== ''}
          onChange={(e) => choose(e.target.checked)}
        />
      ) : param.search ? (
        <SearchSelect name={name} value={param.value} limit={limit} onPick={choose} />
      ) : (
        <select
          data-testid="qv-param"
          value={param.value}
          onChange={(e) => choose(e.target.value)}
          className="glass-input px-2 py-1 text-sm"
        >
          {param.value === '' && <option value="">Select…</option>}
          {param.options.map((o) => (
            <option key={o} value={o}>
              {o}
            </option>
          ))}
        </select>
      )}
      {/* The parameter's hook failed: the value shown is its last good one.
          The error is for the hook's author, so it sits in the tooltip. No link
          to the Hooks page: a new tab is a new session, maybe on another workspace. */}
      {param.hook_error && (
        <span
          data-testid="param-hook-error"
          role="alert"
          title={param.hook_error}
          className="basis-full text-xs text-amber-300"
        >
          {param.hook_value_at === undefined
            ? '⚠ Not updated; its hook is failing'
            : `⚠ Last updated ${timeAgo(param.hook_value_at)}; its hook is failing`}
        </span>
      )}
    </label>
  )
}
