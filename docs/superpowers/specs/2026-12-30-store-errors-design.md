# One error family for the workspace folder

Status: waiting for approval.

## Intent

The stores (`dashboards`, `hooks`, `saved_scripts`, over `itemfiles`) raise
`KeyError`, `ValueError` and `OSError`, and each caller turns them into a
status of its own. The same fault then answers differently by route, and a
caller that forgets one answers a bare 500. Seen on a running app:

| Fault | Route | Today | Proposed |
|---|---|---|---|
| Broken files | open an item | `422` | `422` |
| Broken files | export | `409` | **`422`** |
| Broken files | restore a broken revision | `502` | **`422`** |
| The disk refuses a write | save | `409` with the reason | `409` with the reason |
| The disk refuses a write | import | `500`, no reason | **`409`** with the reason |

An error should carry its status from where it is raised, and be turned into a
response once.

## Goals

- One fault, one status, on every route.
- One place turns an error into a response.
- No store fault reaches the user as a bare 500.

## Non-goals

- The `404 {error: "not found"}` of the three open routes, and the body checks
  that answer `400` before a store is called.
- Driver, connection and session errors.
- An import that fails partway: items written before the fault stay, as today.

## Constraints

- MCP tools keep answering `{ok: false, message}`; they have no status.
- The page shows a broken item's reason only on a `422`, and reads no other
  status changed here.

## Approaches

1. **Errors that carry their status, under one base class.** *(Recommended.)*
   `GitSyncError`, `WorkspaceError` and `YamlIOError` already work this way;
   the stores join them. One exception handler answers for all of them.
2. One function that maps `KeyError` to 404, `ValueError` to 409 and so on,
   called by every route. A smaller change, but a `KeyError` from a bug would
   read as "not found", and a route can still forget to call it.
3. Approach 1, keeping `409` for export and `502` for restore. No documented
   status changes, but both routes keep a translation of their own, which is
   what this removes.

## Design

### The errors

A new module, `errors.py`, holds the base class: a message and a status.
`GitSyncError` (502), `WorkspaceError` (400), `YamlIOError` (400),
`ReservedLabelError` (400) and `ItemError` (422) extend it, each with its
default status. `ItemError` stays a `ValueError` too, since the readers of an
agent's folder catch that.

The stores raise `ItemError` for every fault:

| Fault | Status |
|---|---|
| The files cannot be read as an item | 422 |
| No such item, on a rename or delete | 404 |
| A name taken, a case twin, or no folder name | 409 |
| Text holding git's conflict markers | 409 |
| The disk refuses a write, rename or delete | 409 |
| A dashboard name too long for a folder | 400 |

Two faults of the workspace itself become a `WorkspaceError`: a local path
that is gone (409, as now), and a workspace deleted while a request was
running (404; today it reads as `hook 7 not found`, with the workspace's id).

### Where they are handled

- `create_app` registers one handler for the base class. The routes lose their
  `try`/`except` around these errors, and `_resolve_workspace` raises instead
  of returning a response, so its 22 `isinstance` checks go.
- Three routes keep a catch, because their answer is more than a message: the
  two that offer `join: true`, and the workspace create that reports
  `sync_error`.
- `gitsync._store` goes: there is nothing left to translate.
- The MCP git tools catch the base class, or a store's error in a restore
  would escape them.
- `gitsync` keeps catching `GitSyncError` where it means "git failed".

### The dashboard-only name check

With a status on the error, the length check moves into `itemfiles` beside the
case-twin check. `save` and `rename` then need no `if kind is DASHBOARD`. The
import keeps its own check of a document's names against each other.

### Docs

- `export_import.md`: exporting a broken item is a `422`.
- `gitsync.md`: new statement, restoring a broken revision is a `422` and
  writes nothing.
- `storage.md`: "a save, rename or delete the disk refuses" also names an
  import.
- `future.md`: its "Workspace folder code" section goes.
- `CHANGELOG.md`: the two changed statuses as **Breaking**, the import under
  Fixed. This spec is deleted when the work ships.

### Tests

- The table under Intent, one test per row that changes, each failing first.
- A restore of a broken revision over MCP answers `{ok: false, message}`.
- A workspace deleted mid-request is a `404` naming the workspace.
- Store tests that expect `KeyError` or `ValueError` expect `ItemError` and its
  status. The route tests pass unchanged, except the export of a broken item.

## Calls made while writing this up

Each is open to correction.

- Broken files are a `422` everywhere, since the page already relies on it.
- The two status changes are marked breaking, so the next release is `0.3.0`.
- `_resolve_workspace` is part of this: it is the most repeated translation.
- One `ItemError` with a status, not a class per fault: nothing needs to tell
  them apart by type.

## Left to the builder

- How `itemfiles` learns the item's label for its messages.
- Whether it lands as one commit or two (the errors, then the routes).
