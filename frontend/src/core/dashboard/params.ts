// Dashboard-level selectors, declared in a dashboard's `params` and substituted
// into its queries via `{name}` placeholders. The backend parses the
// declaration, resolves each selector's options and substitutes
// (backend/queryview/dashboard_params.py); this side only shapes the values it
// posts. See docs/user_guide/dashboard_authoring.md, "Dashboard parameters".

export type ParamKind = 'value' | 'identifier' | 'dimension' | 'text' | 'each'

// A selector with its option list resolved and a value chosen (or left empty) —
// what the page receives as `window.params`.
export type ResolvedParam = {
  name: string
  kind: ParamKind
  options: string[]
  value: string
  // A workspace param set only from outside: its box takes no typing.
  readonly?: boolean
  // Its box searches: `options` is empty and the value was not checked.
  search?: boolean
  // Why the last scheduled run of the workspace's hook of this name failed.
  hook_error?: string
  // When that hook's last good run stored the value (unix ms), if known.
  hook_value_at?: number
}

// What a search param's options_query calls the typed text.
export const SEARCH_TEXT = 'search_text'

// The longest text a page may send into a query.
export const MAX_TEXT_PARAM = 10_000

// The chosen values, by name: what a run posts.
export function valuesOf(resolved: ResolvedParam[]): Record<string, string> {
  return Object.fromEntries(resolved.map((p) => [p.name, p.value]))
}

// Typed text and a searched pick survive a change to another selector.
export const isKept = (p: ResolvedParam) => p.kind === 'text' || !!p.search

// A page's set-params values, plus each kept one it left out. Any other selector left out is not kept — it
// falls back to its default, as an option list may have changed under it.
export function withKeptText(
  values: Record<string, string>,
  resolved: ResolvedParam[],
): Record<string, string> {
  const kept = resolved.filter((p) => isKept(p) && !(p.name in values))
  return { ...values, ...valuesOf(kept) }
}

const WORKSPACE_PREFIX = 'workspace.'

// A workspace param (`workspace.<name>`) is stored by the app's run when the run
// carries it, so a value the page was merely given is left out: a page that is
// behind then reads the newer value instead of writing its old one back. See
// docs/specs/dashboard.md, "Workspace parameters".
export function withoutUnchangedWorkspace(
  values: Record<string, string>,
  resolved: ResolvedParam[],
): Record<string, string> {
  const given = valuesOf(resolved)
  return Object.fromEntries(
    Object.entries(values).filter(
      ([name, v]) => !name.startsWith(WORKSPACE_PREFIX) || v !== given[name],
    ),
  )
}

// The queries a run limited to `only` must run: all of them when the dashboard
// declares a workspace param, since the reply may bring a newer stored value
// and a block left alone would keep rows from the older one; and when it is
// federated, since the statuses and an `on_error: report` judge the whole run.
export function queriesToRun(
  only: string[] | null,
  resolved: ResolvedParam[],
  federated: boolean,
): string[] | null {
  return federated || resolved.some((p) => p.name.startsWith(WORKSPACE_PREFIX)) ? null : only
}

// A set-params message from the dashboard page: values only, never SQL — the
// SQL lives in the dashboard's queries and is substituted host-side.
export function parseParamsRequest(data: unknown): Record<string, string> | null {
  if (typeof data !== 'object' || data === null) return null
  const msg = data as Record<string, unknown>
  if (msg.type !== 'set-params') return null
  const values = msg.values
  if (typeof values !== 'object' || values === null || Array.isArray(values)) return null
  const out: Record<string, string> = {}
  for (const [k, v] of Object.entries(values as Record<string, unknown>)) {
    // Checkboxes arrive as booleans; '' (also from null) reads as unset / unchecked.
    out[k] = typeof v === 'boolean' ? (v ? 'on' : '') : String(v ?? '')
  }
  return out
}
