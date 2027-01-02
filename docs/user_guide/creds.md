# Credentials

**Give QueryView only read-only, least-privilege database credentials — never
production write credentials.** It is a local, agent-driven analytic tool, so
treat anything it can reach as readable by the agent.

Where credentials live and why neither the agent nor a stray error reads them
back. Creating and locking connections: [connect.md](./connect.md); the agent's
tools: [mcp.md](./mcp.md).

## Credentials at rest

A saved connection's config — host, port, username, password — is stored
encrypted, never in the clear, with a key kept in `encryption.key` in the data
directory (`~/.queryview` by default) or supplied as `DB_ENCRYPTION_KEY`. Keep
that file as private as the credentials: whoever reads it can decrypt them. The
cipher and what happens when the key changes are in
[specs/storage.md](../specs/storage.md#config-encryption).

A GraphQL or REST connection's **Secret** is stored the same way. The access token an
OAuth sign-in returns is never stored: it is kept in memory and fetched again
after a restart ([specs/graphql.md](../specs/graphql.md#connection)).

## Exporting connections

`queryview export-env <file>`, run on the machine that holds the data directory, writes
the saved connections to a new file as the
[environment variables](./connect.md#environment-connections) the server reads.
<!-- req: connect, env, export -->

```
queryview export-env connections.env
```

- **Passwords are in the file in plain text.** It is created readable by you alone, and
  an existing file is never overwritten.
- A [locked](./connect.md#locked-connections) connection is left out, and so is one with
  a value such a file would change (one holding `${`). The command names each one skipped.
- The saved connections stay. Delete them on the Connect page before starting with the
  file, or each name clashes.
- Use the file as the `.env` in the folder the server starts in. It is not a Docker
  `--env-file` or a shell script: values are quoted, and one may span lines.
- The database you picked on a connection that lists them all is not in the file: set
  `DATABASE` on it if a hook or dashboard relies on that pick.

**Why a command:** QueryView has no login, so a button or agent tool would hand every
password to whoever reaches the port. Whoever runs the command already holds the data
directory and its key.

## The agent never reads credentials

- The agent's tools return a connection's name, type, scope, creator and settings, never
  its host, username or password. <!-- req: connect, agent, metadata -->

A saved password never leaves the server: the edit form shows it blank.

## Locked connections

A saved connection can be locked behind a passphrase, which hides it from the
agent's tools and refuses its queries until a tab unlocks it
([connect.md](./connect.md#locked-connections) says what a REST caller still
sees).

Only the passphrase's scrypt hash is stored, never the passphrase.

- After a wrong passphrase each further attempt on the connection waits, longer each
  time. <!-- req: connect, lock, guesses -->

## Why

Each dilemma, how neighbouring tools resolve it, and the choice taken.

- **Hide connections or restrict statements?** Database MCP servers restrict
  statements: [mcp-clickhouse](https://github.com/ClickHouse/mcp-clickhouse)
  runs with `readonly=1` unless `CLICKHOUSE_ALLOW_WRITE_ACCESS` is set;
  [Postgres MCP Pro](https://github.com/crystaldba/postgres-mcp) has
  `--access-mode=restricted`. IDEs pick per connection:
  [DBeaver](https://dbeaver.com/docs/dbeaver/Model-Context-Protocol-Server/)
  exposes only connections with **Enable MCP access to this connection**
  ticked; [DataGrip](https://www.jetbrains.com/help/datagrip/mcp-server.html)
  lists every data source, with no read-only switch. QueryView follows the
  IDEs: the lock hides the connections you choose; on the rest the agent runs
  anything the credentials allow, writes included, unless the connection is
  [read-only](./connect.md#read-only-connections). The lock protects
  connections, not tables. Avoid giving QueryView privileged user
  credentials, since it has write capability.
- **Who enforces read-only?** The database user, per every vendor. DataGrip:
  "use a database user with properly restricted (read-only) privileges".
  mcp-clickhouse: its statement check "is not a security boundary. The
  security boundary is the ClickHouse user's grants." QueryView adds no
  statement filter and relies on the same rule.
- **REST API or MCP only?** DBeaver and DataGrip serve MCP alone, DBeaver
  bound to localhost. QueryView also serves REST, so a tab, script, or curl
  can drive it; lock and metadata-only rules apply on both surfaces.
- **Is a startup token protection?** [Jupyter](https://jupyter-server.readthedocs.io/en/latest/operators/security.html)
  gates its server with a token printed at startup. That keeps other hosts
  out, not the agent: a process on the same machine reads the token from the
  server's runtime files. QueryView binds to localhost with no login instead.
- **What is real protection?** Not a local setup: the agent shares the
  machine with the credentials. A hosted service with user authentication in
  front, where credentials stay on the server and the agent holds only a
  scoped user login.

## Errors never echo passwords

Driver auth is sent out of band — ClickHouse in an HTTP `Authorization`
header, Postgres as a discrete connect argument — never in a query string. A
failure surfaces the exception text, which can name the host, port, and
username, but the password is never interpolated into a message.

## Disk-access connections

DuckDB and SQLite read local files, unlike the network drivers. Which files the
agent may use is in [connect.md](./connect.md#agent-file-paths). How far their
SQL reaches into the filesystem differs by driver, below.

## DuckDB

- A query on a DuckDB file or `:memory:` connection reads and writes no other file:
  external file access is off, which blocks `read_text`, `read_csv`, `glob`, `ATTACH`
  and `COPY`. <!-- req: query, files, duckdb -->
- A script cannot turn external file access back on: DuckDB refuses that at runtime.
  <!-- req: scripts, files, no reach, locked -->

- A query on a DuckDB folder inside [`AGENT_FILE_PATHS`](./connect.md#agent-file-paths)
  reads that folder's files, by full path, and no other: a `..` path, a symlink that
  leads outside and a glob that matches one are refused.
  <!-- req: query, files, duckdb, folder -->

Any other folder connection can read every local file. That is not a driver
defect: QueryView is a local, single-user tool whose driving agent may already
have the user's filesystem read, `encryption.key` included — no in-tool setting
makes a local file private from it.

So protection is operational: with read-only, least-privilege connections a
stolen config, or the key itself, is worth little.

## SQLite

- A query on a SQLite connection cannot reach another file: the file is opened
  read-only, with `ATTACH` and `VACUUM INTO` disabled.
  <!-- req: query, files, sqlite -->

SQLite has no `read_text`-style function, so there is nothing to read an
arbitrary file with. The Scripts page opens the file read-write so a script's
own statements can write; `ATTACH` is available there.
