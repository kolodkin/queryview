# Workspaces

A **workspace** groups your dashboards, and each one can back up to its own git
remote ([Git sync](#git-sync--backup--restore)). Names are unique per workspace, so two
workspaces can each have a "daily revenue" dashboard. Connections are shared:
any workspace can use any connection. A workspace also keeps the values of its
[workspace parameters](./dashboard.md#workspace-parameters), shared by its
dashboards. To copy a workspace as a file instead, see
[YAML export & import](#yaml-export--import).

A `default` workspace exists from the start, with no remote and on branch
`main`; you can rename it like any other. The **fallback** workspace, used for
new sessions and when a request names none, is the oldest one, whatever its
name. Renaming a workspace keeps its sessions on it; deleting one moves them to
the fallback, and the last workspace can't be deleted.

## Switch and manage workspaces

<!-- req: switcher -->
The header shows a workspace switcher (dropdown + manage panel for
create/rename/remote/branch/delete). The active workspace is session state
(see [session.md](./session.md)); switching reloads the query and dashboard
lists.

## Set a git remote

You set a workspace's remote and branch in the manage panel; they are kept in
the app's database, not in environment variables. A token in the remote URL is
stored encrypted and never shown again: the panel shows the URL with the
credential stripped (`https://host/org/repo.git`, or an SSH URL as is). A
workspace without a remote is a plain namespace, and its git controls are
disabled.

You can delete a workspace only once it is empty; the git remote keeps its
history either way.

## Workspaces and your agent

Your agent never picks a workspace: it has no workspace parameter and no
workspace tools. It works in the workspace of the session you invited it into
([mcp.md](./mcp.md#arming-a-session)), and `list_dashboards` and the `git_*`
tools use the fallback when given no session. Creating and configuring
workspaces stays in the app, since a remote can carry a secret.

## Why

Connections are shared across workspaces rather than owned by one: a workspace
is then a cheap namespace for one team's dashboards, with no connection to
re-enter per workspace.

## Git sync — backup & restore

Back your dashboards up to a git repository (e.g. GitHub) and restore any past
revision, from the dashboard page (`/dashboard`) and the workspace manage
panel. Each [workspace](#workspaces) has its own remote; to copy dashboards
as a file instead, see [YAML export & import](#yaml-export--import). Connections are
never written to the repo (their config holds credentials).

### Back up a workspace to git

<!-- req: workspace-git -->
You can back a workspace up to a git remote and restore a dashboard from it.

- Each save of a dashboard is a commit on the workspace's remote.
- A dashboard changed outside git is marked as such.
- The dashboard's revisions are listed; restoring one brings that version back
  and clears the mark.

### Configuration

Each workspace (see [workspace.md](#workspaces)) carries its own remote URL
and branch, managed in the UI/API and encrypted at rest. There is no
environment-variable fallback: without a remote, git sync is disabled. New
workspaces start on branch `main`.

Clones live at `{data dir}/gitsync/{workspace id}/`; the layout inside each
clone is unchanged by workspaces.

### Credentials

A remote URL may embed a credential (`https://x-access-token:<token>@host/...`).
Git would copy it verbatim into the clone's `.git/config`, so it is split off
before any URL reaches git: the clone records the credential-free URL, and each
network call gets the credential through its environment — out of both the repo
and our argv. Only `http(s)` userinfo counts; the `git@` in `git@host:path` is
an SSH login, not a secret.

Git never runs interactively: stdin is closed, prompts are disabled, SSH runs in
batch mode, and each invocation is capped at two minutes. A missing credential,
a key passphrase or an unknown host fails instead of blocking a request — which
is why a container wants a token rather than a key it cannot unlock. Mounting
for that case is in [docker.md](./docker.md#git-sync).

### Repository layout

```
dashboards/{name}/dashboard.html   # the HTML, verbatim
dashboards/{name}/queries.yaml     # {query_name: SQL or {connection, sql, database?}}
dashboards/{name}/meta.yaml        # params, only when declared
```

The folder is the dashboard's name, percent-encoded where needed; a `name`
key in `meta.yaml` is ignored. A dashboard needs `dashboard.html` and
`queries.yaml` (either may be empty): a dir missing one is a hand edit, so
**Restore** returns 404 naming the file and a sync skips it. A sync also
skips a folder the encoding would not write, such as `a%41` for `aA`, with a
warning in the server log.

`queries.yaml` holds each entry as written: a SQL string, or a
[federated](./dashboard.md#federated-dashboards) map, so an untouched
repo produces no diff. A folder mixing the two is refused with
`malformed dashboard file: every query and options_sql names a connection, or none does`.

Every QueryView on one repo, [viewer servers](./viewer_server.md)
included, must read this layout: one that expects the name in `meta.yaml`
skips these folders.

A name new to the workspace must fit that folder, with or without a remote:

- over 255 bytes once encoded, it is refused as too long;
- differing only by letter case from another dashboard's name, or from a
  folder the repo holds, it is refused: the two would share a folder on a
  case-insensitive disk.

### Merge-in

A sync fetches the repo and merges its head into the workspace. It runs:

- when a remote is saved (re-entering the same URL counts);
- on **Save**, **Rename**, **Delete**, **Restore**, and opening an entity's revision list;
- on **Sync** in the workspace panel (header dropdown → *Manage workspaces…*),
  to pick up what was committed elsewhere.

Opening or refreshing the app never syncs.

The merge only adds, never overwrites:

- in the repo, not here → **imported**, unless it was removed here since the
  last agreement and the repo's copy hasn't changed since;
- the same on both sides → nothing to do;
- different, and the repo's copy changed since this workspace last agreed with
  it → a **conflict**: the local copy is kept and the entity is listed under a
  ⚠ next to the workspace switcher until you **Save** (push yours) or
  **Restore** (take the repo's);
- different, but only because you edited it locally → just an uncommitted
  change, not a conflict.

A sync never removes a row, and ignores anything in the repo outside
`dashboards/`. "Last agreed" is the repo object id each entity had when it
was imported, committed, restored or found identical, kept with the conflict
list in `{data dir}/gitsync/{workspace id}.sync.json`.
Changing a workspace's remote or branch drops its clone and that file.

### Versioning

Git commits are the versions — each [action of yours](#committing) makes exactly one commit touching
one entity, so an entity's history is `git log -- <its path>`. Restore reads
files at a chosen commit (`git show`) and overwrites the local DB row; HEAD
never moves and history is append-only.

Each dashboard row records `commit_sha`: the last commit that touched its
folder and holds exactly the row's content. **Save**, **Rename**, **Restore**
and a merge-in import or match set it. It is `NULL` in a workspace without a
remote, and a YAML import clears it, since no commit holds that content.

### Committing

Only your action on the [dashboard page](./dashboard.md#the-page-dashboard)
commits; agent pushes, Import and Restore never do. In a workspace with a
remote, each is one commit and push:

| Action | Commit |
| --- | --- |
| **Save** | `store dashboard <name>`: the dashboard as saved |
| **Rename** | `rename dashboard <old> → <new>`: `git mv` of its folder |
| **Delete** | `delete dashboard <name>`: `git rm` of its folder |

The local change happens only once the push succeeds. An unreachable remote,
or a failed commit or push, leaves the workspace as it was and shows the error:
nothing is saved locally until the remote takes the commit. A push rejected because
another instance pushed first is retried from the new head, up to five times.
Rename and Delete of a dashboard the repo doesn't hold make no commit; a
Rename onto a name the repo already holds is refused. Without a remote, the
three only change the workspace.

### Back up and restore from the app

<!-- req: restore-ui -->
**Restore**, next to the dashboard page's **Save**, opens the entity's
revision list (newest first, 10 at a time, scroll for more) and overwrites the
local copy with the picked revision after confirmation. An arrow marks the
revision the local copy holds; none is marked while it is `not in git`. It is
disabled when the active workspace has no remote configured.

<!-- req: not-in-git -->
With a remote, the dashboard picker marks a dashboard no commit holds
(`commit_sha` is `NULL`) as `<name> · not in git`. A row whose content
matches the repo but has no `commit_sha` recorded yet gets one on the next
[merge-in](#merge-in), e.g. **Sync**.

## YAML export & import

Export a dashboard, or a whole workspace, as a plain YAML file and import it
back, from the dashboard page (`/dashboard`) or the workspace manage panel.
Unlike [git sync](#git-sync--backup--restore) this needs no git remote: it is a file you
share or use to copy dashboards between workspaces and instances. Connections
are never exported, since their config holds credentials.

### Move a dashboard as YAML

<!-- req: yaml-export-import -->
You can move a dashboard between instances as YAML.

- Export downloads the dashboard as a YAML file.
- Importing that file saves the dashboard as it was exported, over any copy of
  the same name.

### Export and import

<!-- req: ui -->
Next to the dashboard page's **Restore** button: **Export** downloads the saved DB state as a YAML file;
**Import** picks a YAML file and upserts whatever its `kind` declares. The
workspace manage panel (header dropdown → *Manage workspaces…*) has the same
pair for the whole active workspace.

### The file format

Every exported file says what it holds in a top-level `kind`; import goes by
the file's content, never its name.

```yaml
# kind: dashboard — one dashboard
kind: dashboard
name: sales
html: |
  <html>...</html>
queries:
  panel1: SELECT ...
params: # optional selectors, see dashboard.md#dashboard-parameters
  - { name: region, options: [eu, us] }
```

```yaml
# kind: workspace — everything a workspace owns
kind: workspace
dashboards: # list of dashboard entries (as above, minus kind)
  - { name: ..., html: ..., queries: {} }
```

Import overwrites dashboards of the same name in the workspace you import into
(as a git-sync restore does) and checks the whole file before writing
anything, so a malformed file changes nothing. A `kind: query` file, or a
bundle carrying a non-empty `queries` list, is refused with
`saved queries are no longer supported`. A bundle names no workspace, so it
imports into whichever one you choose.

A query entry is written as stored: a SQL string, or a
[federated](./dashboard.md#federated-dashboards) map
`{connection, sql, database?}`. A dashboard mixing the two is refused with
`every query and options_sql names a connection, or none does`.

## Related docs

- [dashboard.md](./dashboard.md) — dashboards.
- [mcp.md](./mcp.md) — connecting an agent and arming a session.
- [api.md](../architecture/app.md#api) — backend JSON API.
- [future.md](../future.md) — planned follow-ups to git sync.
