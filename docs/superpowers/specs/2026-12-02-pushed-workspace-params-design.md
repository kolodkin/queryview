# Pushed workspace parameters — design

## Intent

Let a value from outside QueryView feed a dashboard, refreshed on a schedule
(e.g. read a table every 10 minutes). The code that fetches the value is the
user's own, pluggable, and lives outside QueryView.

## Goals

- An outside script sets a [workspace parameter](../../user_guide/dashboard.md#workspace-parameters)
  over REST; dashboards read it as `{workspace.<name>}` as today.
- A param can be declared read-only, so a pushed value is never overwritten by
  someone typing in the box.

## Non-goals

- No scheduler, plugin loader or plugin config inside QueryView: cron, a
  Kubernetes CronJob or any loop runs the script.
- No live push to open pages: they get the new value on their next open or
  re-run, as today.
- No new auth: the API has none, and anyone who can reach it can already
  create and delete workspaces.

## Anti-goals

- A pushed value silently replaced by a typed one (or the reverse) without the
  page saying so.

## Approaches

1. **Outside script pushes via REST (picked).** One endpoint calls the existing
   `workspaces.store_value`. Any language, any scheduler; a broken plugin
   cannot hang the server. Cost: the scheduler runs outside QueryView.
2. **In-process Python plugin.** Config names `module:function`, an interval,
   workspace and param; lifespan runs a loop per plugin. Self-contained, but
   needs a config format, loader, timeouts and error surfacing, and plugin code
   shares the server process.
3. **Declared `refresh_sql` + `every:`.** No code, but SQL sources only, which
   `options_sql` largely covers already.

Picked 1: least code in QueryView, no plugin code in its process.

## Design

**Endpoint.** `PUT /api/workspaces/{workspace}/values/{name}` with body
`{value}` — `name` without the `workspace.` prefix. Stores via
`store_value`. `{ok}`; a `name` that is not `letters, digits, _` or a
non-string / over-`MAX_TEXT_PARAM` value → `400`; unknown workspace → `404`.

**Declaration.** A workspace param may say `readonly: true`:

```yaml
params:
  - name: workspace.watchlist
    kind: text
    readonly: true
    default: alpha,beta
```

`readonly` on a non-workspace param is a malformed declaration.

**Run.** A run ignores any value it carries for a read-only param (app page,
widget, agent alike): it always takes the stored value, else the `default`.
Nothing but the endpoint stores it.

**Page.** The resolved param carries `readonly`, so `window.params` has it;
`<qv-param>` draws the text box disabled.

**Example plugin** (in the user guide):

```sh
# every 10 minutes
v=$(psql -Atc "SELECT string_agg(name, ',') FROM watch" "$DSN")
curl -X PUT -H 'Content-Type: application/json' \
  --data "$(jq -n --arg v "$v" '{value:$v}')" \
  http://queryview.example.internal:8000/api/workspaces/sales_reporting/values/watchlist
```

## Docs and tests to touch

- `docs/user_guide/dashboard.md` (workspace parameters: `readonly`, pushing a
  value, the example), `docs/architecture/api.md` (the endpoint row),
  `docs/designs/dashboards.md` (read-only row in the caller table).
- Backend tests: endpoint (store, 400s, 404), validation of `readonly`, run
  ignoring a carried read-only value. Frontend: `<qv-param>` disabled box.

## Left to the builder

- Whether `readonly` also needs to reach the viewer server's handling of
  workspace params (it treats them as plain text today).
