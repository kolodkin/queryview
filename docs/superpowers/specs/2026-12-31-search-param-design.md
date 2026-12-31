# Search selector: design

**Why:** a dashboard over 160,000 names needs one box that suggests while you
type, not a text box plus a dropdown.

**Approach:** `search: true` on a `value` param. `<qv-param>` sends the param's
name and the typed text over the widget channel; the page runs that param's own
`options_query` through `/api/db/query`, the text substituted as the `text`
param `search_text`.

**Not chosen:** a new endpoint (repeats the substitution and lookup of
`/api/db/query`); two params in one widget (typing would re-run the dashboard).

- 250 ms after the last key; an answer to an older text is ignored.
- Column 1 is the value, column 2 the label; a value shows beside a repeated label.
- The first 20 matches, no loading on scroll. The app asks for 21, so the note
  shows only when the SQL has no `LIMIT 20` of its own.
- Opens empty, as `default: none`. A sent value is used unchecked, and is kept
  when another selector changes.
- `search` needs kind `value` and an `options_query` with `{search_text}`; no
  param may then be named `search_text`.

Non-goals: labels on plain dropdowns, cancelling a search already running.
