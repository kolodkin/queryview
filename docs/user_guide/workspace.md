# Workspaces

A **workspace** groups your dashboards, and each one can back up to its own git
remote ([gitsync.md](./gitsync.md)). Names are unique per workspace, so two
workspaces can each have a "daily revenue" dashboard. Connections are shared:
any workspace can use any connection. A workspace also keeps the values of its
[workspace parameters](./dashboard_authoring.md#workspace-parameters), shared by its
dashboards. To copy a workspace as a file instead, see
[export_import.md](./export_import.md).

- A `default` workspace exists from the start, with no remote and on branch `main`.
  <!-- req: workspace, default, exists -->
- New sessions, and a request that names none, use the oldest workspace, whatever its
  name. <!-- req: workspace, default, fallback -->

## Switch and manage workspaces

The header shows a workspace switcher: a dropdown, whose *Manage workspaces…* opens
the manage panel. The active workspace is session state (see
[session.md](./session.md)).

- A workspace lists its own dashboards only, and two can each hold one of the same name.
  <!-- req: workspace, switch, own dashboards -->
- Switching reloads the lists for the workspace picked.
  <!-- req: workspace, switch, reload -->
- **Create as new** adds a workspace under the typed name and switches to it.
  <!-- req: workspace, manage, create -->
- **Save** renames the active workspace, `default` included; its sessions stay on it.
  <!-- req: workspace, manage, rename -->
- A workspace name already taken is refused with the reason.
  <!-- req: workspace, manage, taken -->
- **Delete** asks, removes the active workspace, and moves its sessions to the fallback.
  <!-- req: workspace, delete, empty -->
- A workspace that still holds a dashboard, a hook or a script is not deleted.
  <!-- req: workspace, delete, not empty -->
- The last workspace can't be deleted. <!-- req: workspace, delete, last -->

## Set a git remote

You set a workspace's remote and branch in the manage panel.

- A token in the remote URL is never shown again: the panel shows the URL with the
  credential stripped (`https://host/org/repo.git`).
  <!-- req: workspace, manage, token -->

- Setting a remote that holds an unrelated history on a workspace that already has
  items asks before joining the two. Declined, the remote is not set and nothing
  changes. <!-- req: workspace, manage, remote, unrelated -->

A workspace without a remote has no **Sync**. Setting one on a workspace that already
has items keeps them: they are committed, merged with what the remote holds and
pushed ([gitsync.md](./gitsync.md#sync)). Changing or clearing the remote keeps the
workspace's files and history. Deleting a workspace removes the folder QueryView
keeps for it, never a folder of yours, and leaves the remote's history as it is.

## Keep a workspace in a folder of yours

A workspace's dashboards, hooks and scripts are files in a folder. QueryView
keeps its own unless you set one in the manage panel.

- **Local path** is an existing folder on the machine QueryView runs on, such as
  your project's git repo, and **Subfolder** is where in it `dashboards/`,
  `hooks/` and `scripts/` live. <!-- req: workspace, folder -->
- In a git repo, **Local path** is the repo's top folder; to use a folder inside it,
  set **Subfolder**. <!-- req: workspace, folder, path -->

A workspace has a remote or a local path, not both: in a folder of yours,
pulling and pushing are yours, with git.

The manage panel shows the folder in use under **Files**. You, your editor or your
agent can change the files there: QueryView reads them each time.

- A dashboard or hook whose files QueryView cannot read stays in its list with the
  reason. A script stays in its list too, and gives the reason when you open it.
  <!-- req: workspace, broken item -->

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
