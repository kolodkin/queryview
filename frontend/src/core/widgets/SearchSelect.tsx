// The box of a `search: true` param (./ParamSelect.tsx): type, see the top
// matches, pick one. Only the param's options_query runs while typing; the
// dashboard re-runs on a pick. The ARIA combobox pattern with a listbox popup:
// focus stays in the box, aria-activedescendant names the highlighted match.

import { type KeyboardEvent, useEffect, useRef, useState } from 'react'

import { MAX_TEXT_PARAM } from '../dashboard/params'
import { suggestions, type Suggestion, type WidgetReply } from '../dashboard/widgetChannel'
import { onParamsResults, requestHost } from './frameChannel'

const TYPING_PAUSE_MS = 250

type Found = { options: Suggestion[]; more: boolean; error?: string }
const NOTHING: Found = { options: [], more: false }

// Put the list by its box, in the top layer: a dashboard's panels each stack
// on their own, so one below would cover it.
function place(list: HTMLElement, box: HTMLElement) {
  const r = box.getBoundingClientRect()
  const below = window.innerHeight - r.bottom
  const up = below < 240 && r.top > below
  list.style.left = `${r.left}px`
  list.style.minWidth = `${r.width}px`
  list.style.maxHeight = `${Math.min(320, (up ? r.top : below) - 8)}px`
  list.style.bottom = up ? `${window.innerHeight - r.top + 4}px` : 'auto'
  list.style.top = up ? 'auto' : `${r.bottom + 4}px`
}

export function SearchSelect({
  name,
  value,
  limit,
  onPick,
}: {
  name: string
  value: string
  limit: number
  onPick: (value: string) => void
}) {
  // What is being typed; null while the list is closed.
  const [text, setText] = useState<string | null>(null)
  const [found, setFound] = useState<Found>(NOTHING)
  const [busy, setBusy] = useState(false)
  const [active, setActive] = useState(0)
  // The labels of the values picked here. One set by a script has none, so it shows as is.
  const [labels, setLabels] = useState<ReadonlyMap<string, string>>(new Map())
  // A pick whose re-run has not answered yet: `value` is still the one before.
  const [pending, setPending] = useState<string | null>(null)
  const box = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const timer = useRef(0)
  // Only the newest search lands.
  const newest = useRef(0)

  const open = text !== null
  const current = pending ?? value
  const shown = labels.get(current) ?? current

  function search(next: string, wait: number) {
    const ticket = ++newest.current
    setText(next)
    setBusy(true)
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(async () => {
      const reply = await requestHost<Extract<WidgetReply, { type: 'widget-result' }>>({
        type: 'widget-options',
        param: name,
        text: next,
        limit,
      })
      if (ticket !== newest.current) return
      setBusy(false)
      setActive(0)
      setFound(reply.ok ? suggestions(reply.data, limit) : { ...NOTHING, error: reply.message })
    }, wait)
  }

  function close() {
    newest.current++
    window.clearTimeout(timer.current)
    setText(null)
    setBusy(false)
    setFound(NOTHING)
  }

  function pick(o: Suggestion) {
    setLabels(new Map(labels).set(o.value, o.label))
    close()
    if (o.value === current) return
    setPending(o.value)
    onPick(o.value)
  }

  useEffect(() => () => window.clearTimeout(timer.current), [])

  useEffect(() => {
    if (!open) return
    const follow = () => place(list.current!, box.current!)
    follow()
    list.current!.showPopover()
    window.addEventListener('scroll', follow, true)
    window.addEventListener('resize', follow)
    return () => {
      window.removeEventListener('scroll', follow, true)
      window.removeEventListener('resize', follow)
    }
  }, [open])

  // A re-run answered: a param the options_query reads may have changed.
  useEffect(() =>
    onParamsResults((queries) => {
      setPending(null)
      // Not after an Execute of edited queries: no param changed.
      if (text !== null && !queries) search(text, 0)
    }),
  )

  // Closed with the focus still in it: whatever is typed or pasted next
  // replaces the label.
  useEffect(() => {
    if (!open && box.current!.matches(':focus')) box.current!.select()
  }, [open, shown])

  useEffect(() => {
    list.current?.querySelector('[aria-selected=true]')?.scrollIntoView({ block: 'nearest' })
  }, [active, found])

  function onKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (e.nativeEvent.isComposing) return
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      if (!open) search('', 0)
      else {
        const next = active + (e.key === 'ArrowDown' ? 1 : -1)
        setActive(Math.max(0, Math.min(found.options.length - 1, next)))
      }
    } else if (e.key === 'Enter') {
      // Not while newer matches are on their way: these are for an older text.
      if (open && !busy && found.options[active]) pick(found.options[active])
    } else if (e.key === 'Escape') {
      close()
    }
  }

  const note =
    found.error ??
    (found.more
      ? `First ${limit} shown. Type more to narrow.`
      : found.options.length
        ? ''
        : busy
          ? 'Searching…'
          : 'No matches.')

  return (
    <>
      <input
        ref={box}
        type="text"
        role="combobox"
        aria-label={name}
        aria-autocomplete="list"
        aria-expanded={open}
        aria-controls="qv-options"
        aria-activedescendant={open && found.options[active] ? `qv-option-${active}` : undefined}
        autoComplete="off"
        spellCheck={false}
        data-testid="qv-param"
        value={text ?? shown}
        placeholder={shown || 'Search…'}
        maxLength={MAX_TEXT_PARAM}
        onChange={(e) => search(e.target.value, TYPING_PAUSE_MS)}
        onClick={() => {
          if (!open) search('', 0)
        }}
        onFocus={(e) => e.currentTarget.select()}
        onKeyDown={onKeyDown}
        onBlur={close}
        className="glass-input px-2 py-1 text-sm"
      />
      {open && (
        <div
          ref={list}
          popover="manual"
          // Focus stays in the box, and the <label> around it all does not click it again.
          onMouseDown={(e) => e.preventDefault()}
          onClick={(e) => e.preventDefault()}
          className="glass-popover fixed inset-auto m-0 overflow-auto p-1 text-sm text-slate-200"
        >
          <ul
            id="qv-options"
            role="listbox"
            aria-label={name}
            aria-busy={busy}
            data-testid="qv-options"
            className={busy ? 'opacity-50' : ''}
          >
            {found.options.map((o, i) => (
              <li
                key={i}
                id={`qv-option-${i}`}
                role="option"
                aria-selected={i === active}
                onClick={() => pick(o)}
                className={`flex cursor-pointer justify-between gap-4 rounded px-2 py-1.5 hover:bg-white/10 ${i === active ? 'bg-[var(--qv-accent-soft)]' : ''}`}
              >
                <span>{o.label}</span>
                {o.repeated && <span className="text-slate-400">{o.value}</span>}
              </li>
            ))}
          </ul>
          <p
            role="status"
            data-testid="qv-options-note"
            className={`px-2 py-1 text-xs empty:hidden ${found.error ? 'text-red-300' : 'text-slate-400'}`}
          >
            {note}
          </p>
        </div>
      )}
    </>
  )
}
