# Viewer server API

The [viewer server](../user_guide/viewer_server.md) (`queryview-server`) is a separate app with
its own, smaller API. No session header.

- None of the app's [routes](./api.md) exist on the viewer server.
  <!-- req: viewer, display only, api, routes -->
- `/` serves the viewer page and `/widgets.js` its bundle, and no other page.
  <!-- req: viewer, api, page -->
- `/api/health` reports `version`, as [the app's](./api.md) does.
  <!-- req: viewer, api, health -->
- The viewer server's lists hold names, and a connection's type; never a config.
  <!-- req: viewer, api, lists -->
- A dashboard's reply names its queries and carries no SQL, nor does a run's.
  <!-- req: viewer, display only, no sql, replies -->
- A request body names a `dashboard`, its queries and, for an unfederated one, a
  `connection`; SQL sent in a query's place is an unknown name.
  <!-- req: viewer, api, names only -->
- An unknown dashboard, query or connection is a `404` `{ok:false, message}`.
  <!-- req: viewer, api, not found -->
- A request body of the wrong shape is a `400` or a `404`, never a `500`.
  <!-- req: viewer, api, bad body -->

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

- `/api/run` runs the dashboard's own queries, or only the named ones, and returns its
  resolved `params`. <!-- req: viewer, api, run -->
- A failing query is a `400` with the driver's message and still returns `params`.
  <!-- req: viewer, api, run, failed -->
- A failing connection leaves the server and its other connections working.
  <!-- req: viewer, api, run, isolated -->
- `/api/query` pages and sorts one query, `limit` and `offset` clamped.
  <!-- req: viewer, api, page of rows -->
- `/api/query` with `format: "csv"` returns the query as CSV.
  <!-- req: viewer, api, csv -->
- `/api/describe` names a query's columns. <!-- req: viewer, api, describe -->
- Sorting by a name that is no output column is refused.
  <!-- req: viewer, api, page of rows, sort -->
- Only the `options_query` of the params the query uses run.
  <!-- req: viewer, api, page of rows, options -->
- A query waiting on a choice is left out of a run, and is a `400` when asked for alone.
  <!-- req: viewer, api, waiting -->

A federated dashboard's body needs no `connection`; one sent is ignored.
`/api/run` also returns `connections: [{name, database, status, queries,
message?}]`, `status` being `ok`, `failed` or `unknown`.

- A query entry that names a `connection` runs on that connection of the server's
  config, and so does its widget. <!-- req: viewer, federated, run -->
- A name the config lacks fails its query as `orders: unknown connection "nope"`
  (`400`). <!-- req: viewer, federated, unknown -->
- `connections` on `GET /api/dashboards/{name}` lists the names its queries, then its
  `options_query` params, use, each once. <!-- req: viewer, federated, listed -->
- A dashboard mixing named and unnamed queries is not served.
  <!-- req: viewer, federated, mixed -->

## Values

Every POST resolves the selectors first.

- A value outside a param's options falls back to its default and never reaches the SQL.
  <!-- req: viewer, values, options -->
- A `text` value reaches the SQL only as a quoted string.
  <!-- req: viewer, values, text -->
- A value that is no text, or can't be encoded, is dropped for the default.
  <!-- req: viewer, values, malformed -->

[Why a value is matched as the page's text](./mcp.md#why-a-param-value-is-matched-as-the-pages-text).

## Sync

The server fetches the branch on a timer and reads the dashboards at its head.

- The viewer server serves each dashboard as the branch's last commit has it: added,
  edited or gone. <!-- req: viewer, sync, head -->
- A failed fetch or sync keeps the last good copy serving, and the next one is still
  tried. <!-- req: viewer, sync, failed fetch -->
- The first clone must succeed, or the server does not start.
  <!-- req: viewer, sync, first clone -->
- A clone left by another remote is replaced at start.
  <!-- req: viewer, sync, other remote -->
- A dashboard whose files don't parse is skipped; the others still show.
  <!-- req: viewer, sync, malformed -->
- A dashboard is named by its folder, so a copied folder is its own dashboard.
  <!-- req: viewer, sync, folder name -->
- Hooks in the repo are ignored. <!-- req: viewer, sync, hooks -->
- A git error never shows the remote's token. <!-- req: viewer, sync, token -->

## The config file

- `QV_CONFIG` names the config file, `/etc/queryview/server.yaml` when unset.
  <!-- req: viewer, config, read -->
- `branch` is `main` and `sync_interval` 60 seconds unless set.
  <!-- req: viewer, config, defaults -->
- With `git.subfolder`, the server shows the dashboards under that folder of the repo
  and nothing outside it. <!-- req: viewer, config, subfolder -->
- A `git.subfolder` that is not a relative path inside the repo stops the start.
  <!-- req: viewer, config, subfolder, refused -->
- A malformed file, a duplicate name, an unknown type or a driver's own check stops the
  start, naming the connection. <!-- req: viewer, config, refused -->
- A driver with a database picker needs a `database`.
  <!-- req: viewer, config, database -->
- A DuckDB connection on a folder is refused; one on a file is not.
  <!-- req: viewer, config, duckdb folder -->
- An error never echoes a password or the file's text.
  <!-- req: viewer, config, passwords -->
