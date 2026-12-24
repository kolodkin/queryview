# Workspaces

A **workspace** groups your dashboards, and each one can back up to its own git
remote ([gitsync.md](./gitsync.md)). Names are unique per workspace, so two
workspaces can each have a "daily revenue" dashboard. Connections are shared:
any workspace can use any connection. A workspace also keeps the values of its
[workspace parameters](./dashboard_authoring.md#workspace-parameters), shared by its
dashboards. To copy a workspace as a file instead, see
[export_import.md](./export_import.md).

- **workspace, default, exists:** a `default` workspace exists from the start, with no
  remote and on branch `main`.
- **workspace, default, fallback:** new sessions, and a request that names none, use the
  oldest workspace, whatever its name.

## Switch and manage workspaces

The header shows a workspace switcher: a dropdown, whose *Manage workspaces…* opens
the manage panel. The active workspace is session state (see
[session.md](./session.md)).

- **workspace, switch, own dashboards:** a workspace lists its own dashboards only, and
  two can each hold one of the same name.
- **workspace, switch, reload:** switching reloads the lists for the workspace picked.
- **workspace, manage, create:** **Create as new** adds a workspace under the typed name
  and switches to it.
- **workspace, manage, rename:** **Save** renames the active workspace, `default`
  included; its sessions stay on it.
- **workspace, manage, taken:** a name already taken is refused with the reason.
- **workspace, delete, empty:** **Delete** asks, removes the active workspace, and moves
  its sessions to the fallback.
- **workspace, delete, not empty:** a workspace that still holds a dashboard, a hook or
  a script is not deleted.
- **workspace, delete, last:** the last workspace can't be deleted.

## Set a git remote

You set a workspace's remote and branch in the manage panel; they are kept in
the app's database, not in environment variables.

- **workspace, manage, token:** a token in the remote URL is never shown again: the
  panel shows the URL with the credential stripped (`https://host/org/repo.git`).

A workspace without a remote is a plain namespace, and its git controls are
[disabled](./gitsync.md#back-up-and-restore-from-the-app). Deleting a workspace leaves
its git remote's history as it is.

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
