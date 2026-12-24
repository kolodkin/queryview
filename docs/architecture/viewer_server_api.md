# Viewer server API

The [viewer server](../user_guide/viewer_server.md) (`queryview-server`) is a separate app with
its own, smaller API. No session header.

- **viewer, display only, api, routes:** none of the app's [routes](api.md) exist on it.
- **viewer, api, page:** `/` serves the viewer page and `/widgets.js` its bundle, and no
  other page.
- **viewer, api, health:** `/api/health` reports `version`, as [the app's](api.md) does.
- **viewer, api, lists:** the lists hold names, and a connection's type; never a config.
- **viewer, display only, no sql, replies:** a dashboard's reply names its queries and
  carries no SQL, nor does a run's.
- **viewer, api, not found:** a body names a `dashboard` and, for an unfederated one, a
  `connection`, never SQL; an unknown dashboard, query or connection is a `404`
  `{ok:false, message}`.
- **viewer, api, bad body:** a body of the wrong shape is a `400` or a `404`, never a
  `500`.

| Method | Path                     | Body                                             | Description |
| ------ | ------------------------ | ------------------------------------------------ | ----------- |
| GET    | `/api/health`            | —                                                | `{status, service, version}`. |
| GET    | `/api/connections`       | —                                                | `[{name, type}]`, in config order; never a config. |
| GET    | `/api/dashboards`        | —                                                | `[{name}]`, the dashboards at the repo's head. |
| GET    | `/api/dashboards/{name}` | —                                                | `{name, html, queries:[name], connections?:[name]}`: names only, no SQL. |
| POST   | `/api/run`               | `{connection?, dashboard, queries?:[name], values?}` | Run the dashboard's own queries, picked by name (all when omitted), with its selectors resolved from `values`: `{ok, results, params}`, plus `connections`, each connection's status, when federated. The SQL and connections come from the dashboard as stored in the server's git checkout, never the body; `connection` is the viewer's pick and is used only for an unfederated dashboard. |
| POST   | `/api/query`             | `{connection?, dashboard, query, values?, limit?, offset?, order_by?, format?}` | One page of a dashboard query, as the app's `/api/db/query`: `{ok, meta, data}`, or `{ok, output}` for `format:"csv"`. A query waiting on a choice → `400`. |
| POST   | `/api/describe`          | `{connection?, dashboard, query, values?}`        | The query's output columns: `{ok, fields}`. |

## Running

- **viewer, api, run:** `/api/run` runs the dashboard's own queries, or only the named
  ones, and returns its resolved `params`.
- **viewer, api, run, failed:** a failing query is a `400` with the driver's message and
  still returns `params`; the server and its other connections keep working.
- **viewer, api, page of rows:** `/api/query` pages and sorts one query, `limit` and
  `offset` clamped, or returns it all as CSV; `/api/describe` names its columns.
- **viewer, api, page of rows, sort:** sorting by a name that is no output column is
  refused.
- **viewer, api, page of rows, options:** only the `options_query` of the params the query
  uses run.
- **viewer, api, waiting:** a query waiting on a choice is left out of a run, and is a
  `400` when asked for alone.

A federated dashboard's body needs no `connection`; one sent is ignored.
`/api/run` also returns `connections: [{name, database, status, queries,
message?}]`, `status` being `ok`, `failed` or `unknown`.

- **viewer, federated, run:** a query entry that names a `connection` runs on that
  connection of the server's config, and so does its widget.
- **viewer, federated, unknown:** a name the config lacks fails its query as
  `orders: unknown connection "nope"` (`400`).
- **viewer, federated, listed:** `connections` on `GET /api/dashboards/{name}` lists the
  names its queries, then its `options_query` params, use, each once.
- **viewer, federated, mixed:** a dashboard mixing named and unnamed queries is not
  served.

## Values

Every POST resolves the selectors first.

- **viewer, values, options:** a value outside a param's options falls back to its default
  and never reaches the SQL.
- **viewer, values, text:** a `text` value reaches the SQL only as a quoted string.
- **viewer, values, malformed:** a value that is no text, or can't be encoded, is dropped
  for the default.

[Why a value is matched as the page's text](./mcp.md#why-a-param-value-is-matched-as-the-pages-text).

## Sync

The server fetches the branch on a timer and reads the dashboards at its head.

- **viewer, sync, head:** it serves each dashboard as the branch's last commit has it:
  added, edited or gone.
- **viewer, sync, failed fetch:** a failed fetch or sync keeps the last good copy serving,
  and the next one is still tried.
- **viewer, sync, first clone:** the first clone must succeed, or the server does not
  start; a clone left by another remote is replaced.
- **viewer, sync, malformed:** a dashboard whose files don't parse is skipped; the others
  still show.
- **viewer, sync, folder name:** a dashboard is named by its folder, so a copied folder is
  its own dashboard.
- **viewer, sync, hooks:** hooks in the repo are ignored.
- **viewer, sync, token:** a git error never shows the remote's token.

## The config file

- **viewer, config, read:** `QV_CONFIG` names the file, `/etc/queryview/server.yaml`
  when unset; `branch` is `main` and
  `sync_interval` 60 seconds unless set.
- **viewer, config, refused:** a malformed file, a duplicate name, an unknown type or a
  driver's own check stops the start, naming the connection.
- **viewer, config, database:** a driver with a database picker needs a `database`.
- **viewer, config, duckdb folder:** a DuckDB connection on a folder is refused; one on a
  file is not.
- **viewer, config, passwords:** an error never echoes a password or the file's text.
