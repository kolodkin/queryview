# YAML export and import

Dashboards, hooks and scripts can be downloaded as self-describing YAML
documents and imported back — one at a time or a whole workspace at once. See
[export_import.md](../user_guide/export_import.md) for the document shapes.

- An exported dashboard imports unchanged, params and federated entries included, under
  a filename of its name and kind. <!-- req: export, dashboard, round trip -->
- An exported hook imports unchanged. <!-- req: export, hook, round trip -->
- An exported script imports unchanged. <!-- req: export, script, round trip -->
- A workspace document holds its dashboards, hooks and scripts, names no workspace, and
  imports into another. <!-- req: export, workspace, round trip -->
- A bad argument is a `400`, an unknown entity or workspace a `404`.
  <!-- req: export, api, export refused -->
- Exporting a broken item is a `422` with the reason, and so is a workspace holding
  one, naming the item.
  <!-- req: export, broken, refused -->
- An export reads the items' files, and an import writes them.
  <!-- req: export, files -->
- An empty body, invalid YAML or an unknown `kind` is a `400`.
  <!-- req: export, api, import refused -->
- An import waits its turn behind a save or sync of the workspace, and while a merge
  is open in its folder it is a `409` that writes nothing.
  <!-- req: export, api, import, open merge -->
- An import checks every entry, a hook's and a script's rules included, before it writes
  any. <!-- req: export, format, checked -->
- An entry without a required field is refused; a workspace document may be empty.
  <!-- req: export, format, required -->
- `kind: query`, or a non-empty `queries` list in a workspace document, is refused.
  <!-- req: export, format, saved queries, refused -->
- A new name too long for a folder, or a case twin of a saved dashboard or of another
  entry, is refused. <!-- req: export, format, new name, checked -->

| Method | Path          | Body / params                              | Description |
| ------ | ------------- | ------------------------------------------ | ----------- |
| GET    | `/api/export` | `?kind=&name=&workspace=`                  | Download one dashboard (`kind=dashboard`, `name`), one hook (`kind=hook`, `name`), one saved script (`kind=script`, `name`) or the whole workspace (`kind=workspace`) as YAML, with a `Content-Disposition` filename (`{name}.dashboard.yaml` / `{name}.hook.yaml` / `{name}.script.yaml` / `{workspace}.workspace.yaml`). `400` bad args, `404` unknown entity/workspace, `422` a broken item. |
| POST   | `/api/import` | raw YAML body, `?workspace=`               | Import a document into a workspace, upserting by name; the document's `kind` decides what is written. `{ok, kind, dashboards, hooks, scripts}`, the counts upserted. `400` malformed document (a hook or script breaking its rules included), missing arguments, one carrying saved queries, a dashboard mixing named and unnamed queries, or a new name that is too long; `404` unknown workspace; `409` a new name that is a case twin of a saved dashboard or of an earlier entry, or a write the disk refuses. |
