// The API sends an object that repeats in a reply once, in `shared`, and
// `{"$ref": i}` in its places (docs/specs/neo4j.md, "On the wire"). This puts
// the objects back, each place holding the same one; the backend's shared.py
// writes them.

// `body` with its references replaced; as it is when it has no `shared` list.
export function expandShared<T>(body: T): T {
  const shared = (body as { shared?: unknown } | null)?.shared
  if (!Array.isArray(shared)) return body
  const visit = (v: unknown): unknown => {
    if (typeof v !== 'object' || v === null) return v
    if (Array.isArray(v)) return v.map(visit)
    const ref = (v as { $ref?: unknown }).$ref
    if (typeof ref === 'number') return shared[ref]
    return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, visit(x)]))
  }
  const rest = Object.entries(body as object).filter(([key]) => key !== 'shared')
  return visit(Object.fromEntries(rest)) as T
}
