// A page's Save: reads Saving… while the save runs and Saved while the page
// holds nothing new; both, and `disabled`, grey it out.
export function SaveButton(props: {
  testid: string
  saving: boolean
  saved: boolean
  disabled?: boolean
  onClick: () => void
}) {
  const { testid, saving, saved, disabled, onClick } = props
  return (
    <button
      type="button"
      data-testid={testid}
      onClick={onClick}
      disabled={disabled || saving || saved}
      className="glass-btn min-w-[5rem] px-3 py-2 text-center text-sm font-medium"
    >
      {saving ? 'Saving…' : saved ? 'Saved' : 'Save'}
    </button>
  )
}
