// The mark of a row that has linked rows: three nodes joined by two
// relationships, in the first node colours GraphView draws with
// (docs/user_guide/explorer.md, "Postgres rows as a graph").
export function GraphIcon({ label, testid }: { label: string; testid: string }) {
  return (
    <svg role="img" aria-label={label} data-testid={testid} viewBox="0 0 24 24" className="h-4 w-4">
      <title>{label}</title>
      <path
        d="M7.5 7.6 16.2 6M6.6 9.4l4.2 6.4"
        stroke="#94a3b8"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      <circle cx="5.5" cy="7" r="3.2" fill="#a78bfa" />
      <circle cx="18.5" cy="5.6" r="2.8" fill="#60a5fa" />
      <circle cx="12" cy="18" r="3" fill="#34d399" />
    </svg>
  )
}
