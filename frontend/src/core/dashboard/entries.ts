// A dashboard query entry is a SQL string, or a map `{connection, query,
// database?, on_error?, when?}` naming the connection it runs on. A dashboard is **federated**
// when its queries are maps or its `options_query` params carry `connection`,
// **unfederated** when neither does; the backend
// refuses a mix (backend/queryview/dashboard_entries.py). These accessors let
// the page read and edit either kind, and switch a whole dashboard between them.

export type QueryEntry =
  | string
  | {
      connection: string
      query: string
      database?: string
      // Fail alone instead of failing the run (docs/user_guide/dashboard_authoring.md).
      on_error?: 'report'
      // Run only while a line of the param's value is `has_line`.
      when?: { param: string; has_line: string }
    }

// One connection of a federated run's reply, in first-use order.
export type FederatedConnection = {
  name: string
  database: string | null
  status: 'ok' | 'failed' | 'locked' | 'unknown' | 'skipped'
  queries: string[]
  message?: string
}

type Queries = Record<string, QueryEntry>

export const entryQuery = (e: QueryEntry): string => (typeof e === 'string' ? e : e.query)

// An entry the session kept from before `sql` became `query`, under the new key.
function upgradeEntry(e: QueryEntry): QueryEntry {
  if (typeof e === 'string' || 'query' in e || !('sql' in e)) return e
  const { sql, ...rest } = e as { sql: string; connection: string; database?: string }
  return { ...rest, query: sql }
}

export const entryConnection = (e: QueryEntry): string | null =>
  typeof e === 'string' ? null : e.connection

// A string stays a string; a map keeps its connection and database.
export const withQuery = (e: QueryEntry, query: string): QueryEntry =>
  typeof e === 'string' ? query : { ...e, query }

// The database belongs to the connection: kept only when the name is unchanged.
export function withConnection(e: QueryEntry, connection: string): QueryEntry {
  if (typeof e !== 'string' && e.connection === connection) return e
  if (typeof e === 'string') return { connection, query: e }
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  const { database, ...rest } = e
  return { ...rest, connection }
}

const mapValues = (queries: Queries, f: (e: QueryEntry) => QueryEntry): Queries =>
  Object.fromEntries(Object.entries(queries).map(([n, e]) => [n, f(e)]))

export const upgradeQueries = (queries: Queries): Queries => mapValues(queries, upgradeEntry)

const hasOptionsQuery = (p: unknown): p is Record<string, unknown> =>
  !!p && typeof p === 'object' && 'options_query' in p

const paramConnections = (params: unknown[]): string[] =>
  params.flatMap((p) =>
    hasOptionsQuery(p) && typeof p.connection === 'string' ? [p.connection] : [],
  )

// A query map, or (with no query naming one) an `options_query` param's connection.
export const isFederated = (queries: Queries, params: unknown[] = []): boolean =>
  Object.values(queries).some((e) => typeof e !== 'string') || paramConnections(params).length > 0

// Every query and `options_query` param runs on `connection`.
export function federate(queries: Queries, params: unknown[], connection: string) {
  return {
    queries: mapValues(queries, (e) => withConnection(e, connection)),
    params: params.map((p) => (hasOptionsQuery(p) ? { ...p, connection } : p)),
  }
}

// Every query becomes its SQL; params drop `connection` and `database`.
export function unfederate(queries: Queries, params: unknown[]) {
  return {
    queries: mapValues(queries, entryQuery),
    params: params.map((p) => {
      if (!p || typeof p !== 'object') return p
      // eslint-disable-next-line @typescript-eslint/no-unused-vars
      const { connection, database, ...rest } = p as Record<string, unknown>
      return rest
    }),
  }
}

// The connections the queries name, in first-use order, each once.
export const connectionNames = (queries: Queries): string[] => [
  ...new Set(Object.values(queries).flatMap((e) => entryConnection(e) ?? [])),
]

// The federated pill's rows: every connection the dashboard names (its
// queries, a widget's included, then its `options_query` params), in first-use
// order; each as the run's `reply` reports it (one row per database), else
// the name alone. A run leaves widget queries out, so its reply alone may miss one.
export function federatedRows(
  queries: Queries,
  params: unknown[],
  reply?: FederatedConnection[],
): (FederatedConnection | string)[] {
  const names = new Set([...connectionNames(queries), ...paramConnections(params)])
  return [...names].flatMap((n): (FederatedConnection | string)[] => {
    const rows = reply?.filter((c) => c.name === n) ?? []
    return rows.length ? rows : [n]
  })
}
