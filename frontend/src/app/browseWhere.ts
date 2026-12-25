// The Explorer's Where box (docs/user_guide/explorer.md, "Browsing behavior"):
// `query`, the browse query the server built, with the typed condition in it.
// SQL ends at its FROM, so the condition goes last; Cypher takes it before the
// final RETURN. The closing bracket shares the condition's line, so a comment is a
// syntax error: the box joins pasted lines, and one would hide those after it.

export function withWhere(query: string, condition: string, cypher: boolean): string {
  if (!condition) return query
  const clause = ` WHERE (${condition})`
  if (!cypher) return query + clause
  const at = query.lastIndexOf(' RETURN ')
  return query.slice(0, at) + clause + query.slice(at)
}
