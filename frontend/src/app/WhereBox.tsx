// The Explorer's Where box (docs/user_guide/explorer.md, "Browsing behavior").
// It keeps the text being typed to itself, so a keystroke does not redraw the
// page's rows; `onApply` gets the condition on Enter, or '' once emptied.

import { useState } from 'react'

export function WhereBox({
  initial,
  waits,
  placeholder,
  onApply,
}: {
  initial: string
  // A link filled the box, and Enter has not run it yet.
  waits: boolean
  placeholder: string
  onApply: (condition: string) => void
}) {
  const [text, setText] = useState(initial)
  return (
    <>
      <form
        className="min-w-72 flex-1"
        onSubmit={(e) => {
          e.preventDefault()
          onApply(text.trim())
        }}
      >
        <label className="flex items-center gap-2 text-xs font-medium text-slate-200">
          Where
          <input
            type="search"
            value={text}
            onChange={(e) => {
              setText(e.target.value)
              // Emptying the box (its × too) clears the filter without Enter.
              if (!e.target.value) onApply('')
            }}
            placeholder={placeholder}
            data-testid="explorer-where"
            autoComplete="off"
            spellCheck={false}
            className="glass-input min-w-0 flex-1 px-2 py-1 font-mono"
          />
        </label>
      </form>
      {waits && (
        <span role="status" data-testid="explorer-where-waits" className="text-xs text-amber-300">
          From the link, not applied: press Enter to filter
        </span>
      )}
    </>
  )
}
