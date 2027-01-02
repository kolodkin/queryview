// Frontend driver registry: drives the Connect page's "new connection" cards,
// the badge on each saved card, and the connection form.
export type DriverField = {
  key: string
  label: string
  testid: string
  type: 'text' | 'password' | 'textarea'
  default: string
  placeholder?: string
  // The key of a field that hides this one while it is filled.
  hiddenWith?: string
}

export type DriverMeta = {
  type: string
  label: string
  // One line under the driver's name on its "new connection" card.
  blurb: string
  // Two-letter monogram and its tint, shared by the new and saved cards.
  mark: string
  accent: string
  fields: DriverField[]
  formTestid: string
  testTestid: string
  connectTestid: string
  resultTestid: string
}

export const DRIVERS: Record<string, DriverMeta> = {
  clickhouse: {
    type: 'clickhouse',
    label: 'ClickHouse',
    blurb: 'Columnar analytics over HTTP',
    mark: 'CH',
    accent: 'bg-amber-400/15 text-amber-200 ring-amber-300/30',
    formTestid: 'clickhouse-form',
    testTestid: 'ch-test',
    connectTestid: 'ch-connect',
    resultTestid: 'ch-result',
    fields: [
      { key: 'name', label: 'Name', testid: 'ch-name', type: 'text', default: 'clickhouse' },
      { key: 'host', label: 'Host', testid: 'ch-host', type: 'text', default: 'localhost' },
      { key: 'port', label: 'Port', testid: 'ch-port', type: 'text', default: '8123' },
      {
        key: 'username',
        label: 'Username',
        testid: 'ch-username',
        type: 'text',
        default: 'default',
      },
      { key: 'password', label: 'Password', testid: 'ch-password', type: 'password', default: '' },
      { key: 'database', label: 'Database', testid: 'ch-database', type: 'text', default: '' },
    ],
  },
  postgres: {
    type: 'postgres',
    label: 'Postgres',
    blurb: 'Relational database server',
    mark: 'PG',
    accent: 'bg-sky-400/15 text-sky-200 ring-sky-300/30',
    formTestid: 'postgres-form',
    testTestid: 'pg-test',
    connectTestid: 'pg-connect',
    resultTestid: 'pg-result',
    fields: [
      { key: 'name', label: 'Name', testid: 'pg-name', type: 'text', default: 'postgres' },
      { key: 'host', label: 'Host', testid: 'pg-host', type: 'text', default: 'localhost' },
      { key: 'port', label: 'Port', testid: 'pg-port', type: 'text', default: '5432' },
      {
        key: 'username',
        label: 'Username',
        testid: 'pg-username',
        type: 'text',
        default: 'postgres',
      },
      { key: 'password', label: 'Password', testid: 'pg-password', type: 'password', default: '' },
      { key: 'database', label: 'Database', testid: 'pg-database', type: 'text', default: '' },
    ],
  },
  mysql: {
    type: 'mysql',
    label: 'MySQL',
    blurb: 'Open-source SQL server',
    mark: 'MY',
    accent: 'bg-teal-400/15 text-teal-200 ring-teal-300/30',
    formTestid: 'mysql-form',
    testTestid: 'my-test',
    connectTestid: 'my-connect',
    resultTestid: 'my-result',
    fields: [
      { key: 'name', label: 'Name', testid: 'my-name', type: 'text', default: 'mysql' },
      { key: 'host', label: 'Host', testid: 'my-host', type: 'text', default: 'localhost' },
      { key: 'port', label: 'Port', testid: 'my-port', type: 'text', default: '3306' },
      { key: 'username', label: 'Username', testid: 'my-username', type: 'text', default: 'root' },
      { key: 'password', label: 'Password', testid: 'my-password', type: 'password', default: '' },
      { key: 'database', label: 'Database', testid: 'my-database', type: 'text', default: '' },
    ],
  },
  neo4j: {
    type: 'neo4j',
    label: 'Neo4j',
    blurb: 'Graph database over Bolt',
    mark: 'N4',
    accent: 'bg-rose-400/15 text-rose-200 ring-rose-300/30',
    formTestid: 'neo4j-form',
    testTestid: 'neo-test',
    connectTestid: 'neo-connect',
    resultTestid: 'neo-result',
    fields: [
      { key: 'name', label: 'Name', testid: 'neo-name', type: 'text', default: 'neo4j' },
      { key: 'host', label: 'Host', testid: 'neo-host', type: 'text', default: 'localhost' },
      { key: 'port', label: 'Port', testid: 'neo-port', type: 'text', default: '7687' },
      {
        key: 'username',
        label: 'Username',
        testid: 'neo-username',
        type: 'text',
        default: 'neo4j',
      },
      { key: 'password', label: 'Password', testid: 'neo-password', type: 'password', default: '' },
      { key: 'database', label: 'Database', testid: 'neo-database', type: 'text', default: '' },
    ],
  },
  graphql: {
    type: 'graphql',
    label: 'GraphQL',
    blurb: 'API over HTTP',
    mark: 'GQ',
    accent: 'bg-fuchsia-400/15 text-fuchsia-200 ring-fuchsia-300/30',
    formTestid: 'graphql-form',
    testTestid: 'gql-test',
    connectTestid: 'gql-connect',
    resultTestid: 'gql-result',
    // Secret is the header's value, or the client secret once Token URL is filled.
    fields: [
      { key: 'name', label: 'Name', testid: 'gql-name', type: 'text', default: 'graphql' },
      { key: 'url', label: 'URL', testid: 'gql-url', type: 'text', default: '' },
      {
        key: 'header',
        label: 'Header',
        testid: 'gql-header',
        type: 'text',
        default: 'Authorization',
      },
      { key: 'password', label: 'Secret', testid: 'gql-password', type: 'password', default: '' },
      { key: 'token_url', label: 'Token URL', testid: 'gql-token_url', type: 'text', default: '' },
      { key: 'client_id', label: 'Client ID', testid: 'gql-client_id', type: 'text', default: '' },
      { key: 'scope', label: 'Scope', testid: 'gql-scope', type: 'text', default: '' },
      { key: 'audience', label: 'Audience', testid: 'gql-audience', type: 'text', default: '' },
    ],
  },
  rest: {
    type: 'rest',
    label: 'REST API',
    blurb: 'Endpoints as tables',
    mark: 'RS',
    accent: 'bg-lime-400/15 text-lime-200 ring-lime-300/30',
    formTestid: 'rest-form',
    testTestid: 'rest-test',
    connectTestid: 'rest-connect',
    resultTestid: 'rest-result',
    // Secret is used as on GraphQL.
    fields: [
      { key: 'name', label: 'Name', testid: 'rest-name', type: 'text', default: 'rest' },
      {
        key: 'schema_url',
        label: 'Schema URL',
        testid: 'rest-schema_url',
        type: 'text',
        default: '',
        placeholder: 'OpenAPI or Swagger, JSON or YAML',
      },
      {
        key: 'base_url',
        label: 'Base URL',
        testid: 'rest-base_url',
        type: 'text',
        default: '',
        placeholder: 'only without a schema, or when asked for',
      },
      {
        key: 'endpoints',
        label: 'Endpoints',
        testid: 'rest-endpoints',
        type: 'textarea',
        default: '',
        placeholder: '/orders?page=$page&per_page=$limit\n/orders/{id}',
        hiddenWith: 'schema_url',
      },
      {
        key: 'header',
        label: 'Header',
        testid: 'rest-header',
        type: 'text',
        default: 'Authorization',
      },
      { key: 'password', label: 'Secret', testid: 'rest-password', type: 'password', default: '' },
      { key: 'token_url', label: 'Token URL', testid: 'rest-token_url', type: 'text', default: '' },
      { key: 'client_id', label: 'Client ID', testid: 'rest-client_id', type: 'text', default: '' },
      { key: 'scope', label: 'Scope', testid: 'rest-scope', type: 'text', default: '' },
      { key: 'audience', label: 'Audience', testid: 'rest-audience', type: 'text', default: '' },
    ],
  },
  duckdb: {
    type: 'duckdb',
    label: 'DuckDB',
    blurb: 'Local file or in-memory',
    mark: 'DK',
    accent: 'bg-lime-400/15 text-lime-200 ring-lime-300/30',
    formTestid: 'duckdb-form',
    testTestid: 'duck-test',
    connectTestid: 'duck-connect',
    resultTestid: 'duck-result',
    fields: [
      { key: 'name', label: 'Name', testid: 'duck-name', type: 'text', default: 'duckdb' },
      { key: 'path', label: 'Path', testid: 'duck-path', type: 'text', default: ':memory:' },
    ],
  },
  sqlite: {
    type: 'sqlite',
    label: 'SQLite',
    blurb: 'Local database file',
    mark: 'SQ',
    accent: 'bg-violet-400/15 text-violet-200 ring-violet-300/30',
    formTestid: 'sqlite-form',
    testTestid: 'sq-test',
    connectTestid: 'sq-connect',
    resultTestid: 'sq-result',
    fields: [
      { key: 'name', label: 'Name', testid: 'sq-name', type: 'text', default: 'sqlite' },
      { key: 'path', label: 'Path', testid: 'sq-path', type: 'text', default: '' },
    ],
  },
}
