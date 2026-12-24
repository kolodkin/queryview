# Connecting

Add the databases you want to query, open one, and pick a database, all from
the Connect page (`/connect`, laid out in [queryview.md](./queryview.md)). A
connection has two halves: a **type** (the driver, e.g. `clickhouse`) and a
**name** (your label, e.g. `clickhouse`, `prod-ch`). Create one from a **New
connection** card and reopen it from its saved card; your session reconnects
whichever one it was last on. How credentials are kept is in
[creds.md](./creds.md).

## Add a connection

You can save a connection to a ClickHouse, Postgres, MySQL, Neo4j, DuckDB or
SQLite database, or to a GraphQL API.

- **connect, add, form:** each of the seven drivers has a new-connection form: host,
  port and credentials, a URL for GraphQL, or a file path for DuckDB and SQLite.
- **connect, add, saved:** connecting saves the connection under the name given; it
  is listed among the saved connections when you come back.
- **connect, add, replace:** a new connection under a name already saved asks before
  it replaces that one.
- **connect, add, back:** **← Connections** goes back to the cards without saving.

A **New connection** card shows its driver's form in place of the cards
(ClickHouse below).

| Field    | Default     | Notes                                          |
| -------- | ----------- | ---------------------------------------------- |
| Name     | `clickhouse`| Label for the connection (unique key in storage). |
| Host     | `localhost` | ClickHouse host.                               |
| Port     | `8123`      | ClickHouse HTTP interface port.                |
| Username | `default`   | ClickHouse user.                               |
| Password | *(empty)*   | ClickHouse password.                           |
| Show all | on          | Checked while **Database** is blank; checking it clears it. |
| Database | *(empty)*   | The only database listed, opened on connect.   |
| Read-only| off         | Scripts cannot write: see [Read-only connections](#read-only-connections). |

- **connect, add, test:** **Test connection** shows a pass or fail message inline
  and saves nothing.
- **connect, add, named database:** a named **Database** is the only one listed, and
  connecting opens on it.

## A link that fills the form

An [agent](./mcp.md) opens this link for you when you would rather type the
password yourself.

- **connect, link, fills:** `/connect?new=<type>` opens that driver's new-connection
  form, filled from the link's other parameters, each named after a field:
  `name`, `port`, `username`, `database`, or `path` for a file.
- **connect, link, host:** **Host** and **Password** are never read from a link and
  start blank, so a link cannot choose the host the password you type is sent
  to.
- **connect, link, spent:** opening the link removes its parameters from the
  address, so a reload shows the cards.

```
/connect?new=postgres&name=sales_reporting&port=5432&username=reporting
```

## Open a database

- **connect, open, pick:** opening a connection to a server lists its databases to
  pick from, narrowed by typing.
- **connect, open, ready:** picking a database opens its tables and shows `🟢
  <connection> · <database>` in the top-left corner.
- **connect, open, again:** opening the app again reconnects to the same connection
  and database.
- **connect, open, active:** the connection in use is marked on its card, which
  reopens it on the same database.
- **connect, open, switch:** the database can be switched from any page, in the
  pill's menu.
- **connect, open, relist:** the picker and the menu list the databases afresh when
  opened, so one created since the connect appears.
- **connect, open, copy:** a database name copies from its row, without selecting it,
  and from the pill.
- **connect, open, back:** **← Connections** on the picker returns to the cards,
  leaving the connection open.
- **connect, open, parameter:** `/?connection=<name>` opens that connection, as its
  card does.
- **connect, open, failed:** a saved card that fails to open shows the error under the
  cards.

The picker highlights the last database used. In both lists the filter matches any
part of a name, **Enter** selects the first match left, and no match says so.
Picking a database makes the [Scripts](./scripts.md) page available and lands on
the explorer ([queryview.md](./queryview.md#landing-page)). Every page's URL keeps
the connection and database, so a copied link reopens them
([session.md](./session.md#links-carry-the-connection)).

## Drivers

ClickHouse, Postgres and MySQL take host/port/username/password and present
a database picker — for ClickHouse and MySQL the picker lists
`SHOW DATABASES`, for Postgres it lists real databases (`pg_database`); the
chosen one is where queries run.
Neo4j takes the same fields and speaks Bolt (port 7687 by default), without
TLS; a blank username connects to a server with authentication off. Its picker
lists the server's databases but `system`. Its queries are Cypher
([query.md](./query.md#cypher-on-neo4j)).

QueryView supports the Neo4j versions that still get hotfixes, as listed on
[Neo4j Supported Versions](https://support.neo4j.com/s/article/115013134648-Neo4j-Supported-Versions):
today 5.26 LTS (until June 2028) and the latest calendar release (2026.11).

GraphQL takes the API's **URL**. Its queries are GraphQL
([query.md](./query.md#graphql)).

- **connect, graphql, no picker:** connecting to a GraphQL API goes straight to the
  explorer: there is no database to pick.
- **connect, graphql, header:** a **Secret** is sent as the value of the **Header**
  named, e.g. `Authorization` and `Bearer …`, or `X-Api-Key` and the key.
- **connect, graphql, oauth:** with a **Token URL** and **Client ID**, QueryView
  exchanges the client ID and the **Secret** for an access token (OAuth client
  credentials), with **Scope** and **Audience** when filled, and sends that
  instead.

DuckDB takes a **path** (or `:memory:`) and SQLite a **path** to an existing file.

- **connect, drivers, file:** a `.duckdb` or SQLite file has no picker: connecting
  goes straight to the explorer.
- **connect, drivers, sqlite:** SQLite refuses `:memory:`, since every request opens a
  fresh connection, and never creates a missing file.

When QueryView runs in a container and a connect to `localhost` or `127.0.0.1`
fails, the error suggests `host.docker.internal`
([docker.md](./docker.md#connecting-to-databases-on-your-machine)).

Schema-qualify tables in DuckDB SQL as needed. A DuckDB **folder** gets the folder
picker instead: its subfolders are the "databases" and its data files the tables
([explorer.md](./explorer.md#duckdb-folder-mode)). Every page but the script run
opens a SQLite file read-only. Windows network (UNC) paths like
`\\fileserver\share\reports.db` don't open; map the share to a drive letter
instead.

## Editing and deleting

Each saved card has **✎** and **✕**; a session connection has **💾** and **✕**.

- **connect, edit, form:** **✎** reopens the driver form on the saved values, with the
  name fixed.
- **connect, edit, saved:** saving the form replaces the connection under its name
  and opens it.
- **connect, edit, blank password:** the form shows no password, and a blank one
  keeps the saved one, so a host or user can change alone.
- **connect, delete, confirm:** **✕** deletes the connection after a confirm.
- **connect, delete, sessions:** deleting a connection disconnects every session on
  it.

## From the cards to a database

```
cards -- "New connection" card --> connection form
                                     |
                     +-- Test -------+   (inline pass/fail, stays here)
                     |               |
                     +-- Connect ----+--> database picker
                                              |
                              pick a database |
                                              v
                              (o) <connection> - <database>  (explorer)

cards -- saved card --> opens <name>, activates it --> last visited database
                                                     (else the picker --> pick)
```

## Read-only connections

- **connect, read only, saved:** every driver's form has a **Read-only** checkbox, off
  by default and saved with the connection.
- **connect, read only, refused:** on a read-only connection a
  [Scripts](./scripts.md) run is refused its writes, and the error shows on the
  statement.
- **connect, read only, open tabs:** ticking or unticking it reaches every tab
  already on the connection.
- **connect, read only, agent:** an agent's script on it is refused its writes too.

Every other page reads only, so the whole connection is then read-only. It
guards against slips (a script run on the wrong connection, an agent's script
that writes by mistake) and is no substitute for a read-only login: anyone
who can edit the connection can untick it.

A script on such a connection runs differently: each statement gets its own
connection and at most 60 seconds, so `SET`, `USE`, `BEGIN … COMMIT` and
temporary tables do not carry from one statement to the next, and a statement
the agent's `run_query` would refuse is refused. The
[architecture page](../architecture/overview.md#read-only-connections) lists them.

## Session connections

A **session connection** lives only in memory: gone when its session is deleted or
the backend restarts (the session then reads as disconnected).

- **connect, session only, add:** **Session only — don't save** on the new-connection
  form adds one for this session, which no other session sees.
- **connect, session only, save:** **💾** on its card makes it a saved connection of
  yours, under the same name.

A name is unique across the saved connections and every session's own.

A cooperating agent stays in a lane of its own
([MCP tools](../architecture/mcp.md#tools)):

- **connect, agent, add:** a connection the agent adds is never saved: every tab lists
  it until it is removed or the backend restarts.
- **connect, agent, badge:** a connection the agent added has an `agent` badge on its
  card; yours have none.
- **connect, agent, use:** the agent opens tabs on, and queries, any unlocked
  connection it can [reach](#agent-file-paths), without switching yours.
- **connect, agent, remove:** the agent removes only connections it added; saving one
  makes it yours.
- **connect, agent, refresh:** when the agent adds or removes a connection, an armed
  tab's lists refresh.

This is not a security boundary. For one, lock the connection, and give a
connection the agent may use a login without file privileges
([scripts.md](./scripts.md#file-writes)).

## Agent file paths

DuckDB and SQLite read local files. The agent opens one only inside the
folders and files you list in `AGENT_FILE_PATHS`.

- **connect, files, paths:** the agent adds, opens and queries a DuckDB or SQLite file
  inside those paths like any other connection, and is refused one outside them;
  unset, it is refused all.
- **connect, files, attach:** a SQLite file inside them refuses `ATTACH` in your
  scripts too.

The list limits the connections the agent names. Arming a session that is on such a
file hands the agent that file too, wherever it lies.

Separate entries with `:` (`;` on Windows).
[MCP tools](../architecture/mcp.md#agent-file-paths) states what counts.

```sh
AGENT_FILE_PATHS=/home/user/analytics:/data/sales_reporting.duckdb queryview
```

## Locked connections

- **connect, lock, card:** the lock on a saved connection's card asks for a passphrase
  and locks it.
- **connect, lock, agent:** on a locked connection every MCP tool that reads or writes
  data answers `connection is locked`, and `session_info` gives no name, type,
  database or tables.
- **connect, lock, hidden:** the agent's connection lists leave a locked connection
  out, even while a tab has it unlocked.
- **connect, lock, rest:** a REST call without the tab's unlock token is refused too
  (`403`).
- **connect, lock, tab:** the locking tab keeps working, and a reload keeps it
  unlocked.
- **connect, lock, asks:** a tab without the token is asked for the passphrase before
  it can use the connection; a wrong one is refused.
- **connect, lock, edit:** editing a locked connection asks for the passphrase first.
- **connect, lock, delete:** deleting a locked connection takes its passphrase.
- **connect, lock, remove:** removing the lock takes the passphrase and lets the agent
  back in.

The lock is the connection's stored state, an unlock only that tab's. Session
connections are never locked. A lock holds against the API only: an agent's
script on an unlocked SQLite connection or DuckDB folder can reach every file
QueryView can, a locked connection's file and `db.sqlite` included
([scripts.md](./scripts.md#file-writes)). A
[federated dashboard](./dashboard_authoring.md#federated-dashboards) naming a
locked connection runs its queries only from an unlocked tab; the
[federated pill](./queryview.md#whats-on-the-page) marks it 🔒 with **Unlock**.

Cancelling the prompt disconnects. Closing the tab, or a restart, drops its unlock,
so the next use asks again. There is no reset for a forgotten passphrase.

Not covered: typing the passphrase where the agent can read it, or handing the
agent the browser tab that holds the token. Nor a caller that makes its own
REST calls with the session id: `GET /api/session` and the connection list
still give a locked connection's name, type and database list, because a tab
needs them to ask for the passphrase.

## Sessions & reconnecting

Each **session** has one active connection, so two tabs can sit on two
different connections and databases at once. Saved connections themselves are
shared. How the session's row records its connection is in
[sessions.md](../architecture/sessions.md#how-it-is-stored).

- On a failed reconnect (server down, bad credentials) the app falls back to
  Connect; the saved connection is left in place to retry.
- If the connection was since deleted, or its config no longer decrypts, the
  session reads as disconnected; it is not repaired or repointed.

A session with no connection is disconnected, and stays that way across
restarts.
