// The pager's label on a cursor-paged result (docs/user_guide/explorer.md,
// "Cursor paging"): cursors are long and opaque, and their start repeats from
// page to page, so only the end is shown.
export function cursorLabel(cursor: string | null): string {
  return cursor ? `cursor …${cursor.slice(-5)}` : 'cursor'
}
