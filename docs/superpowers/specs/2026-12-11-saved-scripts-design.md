# Saved scripts — design

## Intent

The Scripts page (`/scripts`) holds one unnamed text per session. The next
script, or an agent's `push_script`, overwrites it, so a script worth keeping
has no home. Its only way out is **Open in Dashboard**, which carries just the
last `SELECT` into a dashboard draft: a copy-paste, and not what a
multi-statement script is for.

Scripts get a name and a **Save**, as dashboards and hooks have: stored per
workspace, committed to the workspace's git remote. **Open in Dashboard** goes.

## Goals

- Save the textbox's script under a name in the workspace; open, rename and
  delete saved scripts from the Scripts page.
- A saved script is backed up by git sync and by YAML export, as a hook is.
- Remove **Open in Dashboard**.

## Non-goals

- Parameters, scheduling, or a run history for a script.
- A revision list or **Restore** for scripts (hooks have none either).
- A driver or connection recorded on a script: every script lists for every
  connection, as dashboards do today (`docs/future.md`, "Driver scope").
- MCP tools that list, read or save scripts. `run_script` and `push_script`
  keep their arguments.

## Anti-goals

- **Opening a script never runs it.** A saved script may hold `DROP` or
  `DELETE`; only **Run** and **Run all** send anything.
- **An agent never changes a saved script.** A push is a draft; only the
  user's **Save** stores and commits.
- **No unsaved text is lost silently** when the user picks another script.

## Approaches

1. **Mirror hooks** (picked). A `scripts` table and store module shaped like
   `hooks.py`, the same three git actions in `gitsync.py`, the same header
   controls as `HooksView`. Most code to write, none of it new in kind, and
   hooks stay untouched.
2. **One generic "named text" store** shared by hooks and scripts. Less
   duplication, but it rewrites working hook code (its schedule, env and
   name-as-parameter rules do not apply to scripts) for one new caller.
3. **Named scripts kept in the session only.** Cheapest, but a script would
   not reach another session, the git remote, or an export: not "saved as
   dashboards and hooks are".

Within 1, git is hook-grade (commit on Save, Rename, Delete; a sync imports
what the workspace lacks) and not dashboard-grade (revisions, **Restore**,
conflicts, `not in git` marks). The second is several times the work and can
be added later without changing the layout.

## Design

### The page

```
+------------------------------------------------------------------+
|  Scripts  [New script v] [Save] [Rename] [Delete] [Export][Import] |
|                                        [Min] [S] [M] [L] [XL]    |
| +--------------------------------------------------------------+ |
| | DELETE FROM staging_orders;                                  | |
| | INSERT INTO staging_orders SELECT * FROM orders              | |
| +--------------------------------------------------------------+ |
| [> Run] [>> Run all]                                             |
| 2 statements - INSERT 0 40 - 12 ms                               |
+------------------------------------------------------------------+
```

- The header row copies the Hooks page: a select of **New script** and the
  saved names, then **Save** (**Saved** and disabled while the text equals
  the stored one), **Rename**, **Delete**, **Export**, **Import**.
- The session keeps the name of the script shown beside the text
  (`scripts: {sql, name}`); no name is the scratchpad, today's page. The URL
  stays `/scripts`, unlike `/hooks?name=`: the text is already session state,
  and a URL naming one script over another script's unsaved text would have
  to drop one of them.
- **Save** on the scratchpad prompts for a name; a name already taken is
  refused. Empty text cannot be saved.
- Picking a script (or **New script**) replaces the textbox with it and clears
  the status line and table. When the text shown is unsaved and not empty,
  a confirm comes first.
- A reload, or leaving the page and coming back, shows the same script with
  its unsaved edits; **Save** then reads **Save**, not **Saved**.
- An agent's `push_script` switches the page to the scratchpad (clears the
  name) and replaces the text, so a later **Save** cannot overwrite a saved
  script with pushed text. As today, the edit lock refuses a push only while
  the user types: a push to an unfocused page replaces unsaved text, the
  scratchpad's or a saved script's.
- **Import** overwrites the saved script of the file's name, as it does a
  hook. The textbox is left alone: importing the script shown makes its text
  read as unsaved.

### Rules for a script

- Name: letters, digits and `_`, the hook rule (`hook_name_error`'s pattern).
  It is the git folder as written, with no encoding or case rule to add.
- Text: required, at most 100,000 characters.
- Unique per workspace.

### Store and API

- Table `scripts`: `id`, `workspace_id`, `name`, `sql`, `updated_at`; unique
  on (`workspace_id`, `name`). One migration.
- Routes, mirroring `/api/hooks` (same errors, same `_gitsync_json` replies):

  | Route | Does |
  | --- | --- |
  | `GET /api/scripts` | names and `updated_at` |
  | `GET /api/scripts/{name}` | one script, 404 when missing |
  | `POST /api/scripts` | Save `{name, sql}` |
  | `POST /api/scripts/{name}/rename` | Rename `{new_name}` |
  | `DELETE /api/scripts/{name}` | Delete |

### Git

```
scripts/{name}/script.sql   # the text, verbatim
```

A folder, though it holds one file, so the hook code's folder walk applies
and a later `meta.yaml` needs no move. **Save**, **Rename** and **Delete**
commit as a hook's do (`store script <name>`, `rename script <old> → <new>`,
`delete script <name>`), and nothing is saved locally until the push
succeeds. A sync imports a script the workspace lacks and skips a folder
breaking the rules; a script the workspace has is never overwritten and never
a conflict. A script only the workspace holds (saved before the remote was
set, or imported from YAML) reaches git on its next **Save**, which needs an
edit first; hooks have the same limit. An older QueryView, or a viewer server, on the same repo ignores
`scripts/`.

### YAML export and import

`kind: script` (`name`, `sql`) from the page's **Export** / **Import**, and a
`scripts:` list in a workspace document, present only when the workspace has
any. Without this a workspace export would silently drop scripts.

### Removing Open in Dashboard

The button, its `location.state.sql` intake in `DashboardView` (nothing else
sends it), its `e2e/scripts.spec.ts` assertions, and its lines in
`docs/user_guide/scripts.md`. The 100-row cap's advice becomes: page with
your own `LIMIT`/`OFFSET`, or paste the statement into a dashboard's
**New query**.

## Docs and tests

| Statement | Page | Proved in |
| --- | --- | --- |
| save, open, rename, delete; opening never runs; confirm before unsaved text is replaced; a push lands on the scratchpad | `user_guide/scripts.md` | `e2e/scripts.spec.ts` |
| scripts in git | `user_guide/gitsync.md` | `e2e/scripts.spec.ts`, as `e2e/hooks.spec.ts` does for hooks |
| `kind: script` | `user_guide/export-import.md` | `e2e/scripts.spec.ts` |
| the `scripts` table | `architecture/storage.md` | `test_scripts.py` store tests |
| the routes | `architecture/api.md` | `test_api_scripts.py` |

`user_guide/session.md` and `mcp.md` get a line each where they describe the
Scripts text and `push_script`.

## My calls, for review

Each is mine, not something agreed:

- hook-grade git, no **Restore**;
- the hook name rule (no spaces or dashes in a script's name);
- the 100,000-character limit;
- YAML export/import included;
- no new MCP tools, and a push always lands on the scratchpad, replacing
  unsaved text as it does today;
- a confirm before the user's pick replaces unsaved text (the Hooks page has
  none);
- the shown script's name lives in the session, not in the URL, so a saved
  script has no link of its own;
- a script not yet in git gets there only on its next **Save**.

## Left to the builder

Module and component names, whether the header controls are shared with
`HooksView` or copied, and the migration's number.
