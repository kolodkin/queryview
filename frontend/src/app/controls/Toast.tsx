import { useEffect, useState } from 'react'

// Transient bottom-right notice. Renders nothing when message is null; gone
// after 3 seconds or on its close button; the pointer over it holds it open.
export function Toast({ message, onDone }: { message: string | null; onDone: () => void }) {
  const [held, setHeld] = useState(false)
  useEffect(() => {
    if (!message || held) return
    const t = window.setTimeout(onDone, 3000)
    return () => window.clearTimeout(t)
  }, [message, held, onDone])
  if (!message) return null
  return (
    <div
      data-testid="agent-toast"
      role="status"
      onMouseEnter={() => setHeld(true)}
      onMouseLeave={() => setHeld(false)}
      className="fixed bottom-4 right-4 flex items-center gap-3 rounded-md bg-slate-800/90 px-4 py-2 text-sm text-slate-100 shadow-lg ring-1 ring-white/10"
    >
      {message}
      <button
        type="button"
        data-testid="toast-close"
        aria-label="Dismiss"
        onClick={() => {
          setHeld(false) // unmounting under the pointer fires no mouseleave
          onDone()
        }}
        className="text-slate-400 hover:text-slate-100"
      >
        ✕
      </button>
    </div>
  )
}
