# Connections from environment variables: design

## Intent

Connections come today only from the app database (saved) or from a tab or the
agent (session). An operator also wants to hand QueryView its connections
through the environment, so a deployment needs no clicking and keeps its
passwords out of the app's data directory.

## Goals

- Define connections with numbered environment variables, one variable per field.
- Same validation and messages as the Connect form.
- Nothing about them is written to disk.

Non-goals: deleting saved connections on export; the viewer server (it keeps its YAML file); reloading variables
without a restart; locking an environment connection.

## Approaches

1. **In memory, next to the agent's connections (picked).** Smallest change;
   the password stays only in the environment.
2. Copied into the database at startup. Puts the password on disk, leaves the
   connection behind when the variable goes, undoes page edits on restart.
3. A new read-only kind everywhere. Cleanest to explain, most code.

The user picked 1, then tightened it: an environment connection cannot be
deleted.

## Design

**Variables** (decided by the user):

```
QV_CONNECTION_0_NAME=warehouse
QV_CONNECTION_0_TYPE=clickhouse
QV_CONNECTION_0_HOST=db.example.internal
QV_CONNECTION_0_PORT=8443
QV_CONNECTION_0_PASSWORD=...
```

- The prefix is `QV_CONNECTION_`: `QV_` matches the viewer server's
  `QV_CONFIG`, and `CONNECTION` is spelled out as the Connect page has it.
- `<n>` numbers the connections; gaps are allowed.
- `NAME` and `TYPE` are fixed. `TYPE` picks the driver, and every other field
  (lowercased) goes to that driver's parser as its config, password included.
- `READ_ONLY` takes `true` or `false`; it is the one value converted from text.

**Startup.** Variables are read once, when the app starts. Each group becomes a
dict and goes through `parse_driver_config`, the way the viewer server's YAML
connections do (`backend/queryview/server/config.py`).

- A missing name, unknown type, invalid or unknown field, or a name used twice
  stops the server with a message naming the variable, never its value.
- No connection test: a database that is down does not stop the server.
- A name already used by a saved connection: the environment one is skipped
  and the saved one stays. The skip is logged and shown on the Connect page
  (decided by the user: a log line alone is not enough).

**Where it lives.** In memory, in the process-wide group the agent's
connections use, with `created_by: "env"`. Every tab and the agent see it and
can query it.

**What it cannot do** (decided by the user: no delete; the rest follows):

- Not deleted, from the Connect page or by the agent's `remove_connection`.
  Removing one means unsetting its variables and restarting.
- Not saved or edited: saving would move it into the database.
- Not locked: the lock is a column on the saved row, which it does not have.
  `lock_connection` already refuses it.

**Connect page.** The card shows an "env" badge where the agent badge goes
(decided by the user: the badge is enough, no separate icon), and
no delete, save, edit or lock control.

A saved connection whose name made an environment one be skipped shows a
warning icon on its card. Its tooltip says which variable was skipped, e.g.
"QV_CONNECTION_2_NAME has this name and was skipped; rename or delete
one of them and restart". The icon stays until a restart finds no clash.
Where the icon sits and its wording are the builder's call.

## Export to an env file

Requested by the user: a way to dump the saved connections to an env file.

```
queryview export-env connections.env
```

- A command run on the server machine, not a page button or an agent tool
  (decided with the user). The app has no login and listens on every interface
  by default, so a download would hand every password to whoever reaches the
  port; the agent never sees a password today. The command needs the data
  folder and its key, which already allow decrypting everything.
- Writes the `QV_CONNECTION_<n>_<FIELD>` lines the server reads, quoted so the
  file loads as the `.env` the app already reads from its working folder.
- The file is created with mode 600; an existing file is not overwritten.
- Passwords are plain text; the command says so when it finishes.
- Saved connections only. Session, agent and environment ones live in the
  running server's memory.
- Locked connections are skipped entirely (decided by the user): nothing about
  them is in the file. The command prints the names it skipped, so the operator
  knows the export is partial (the builder's call; names already show on the
  Connect page).
- The saved copies stay. Restarting with the file clashes on every name until
  the saved ones are deleted; the command says this too.

## Left to the builder

- Where the reader lives and how the startup error surfaces.
- Pages to update: `docs/user_guide/connect.md`, `docs/user_guide/creds.md`,
  `docs/user_guide/workspace.md` (it says connections are not in environment
  variables), the matching spec pages, the agent's `list_connections` doc
  (`created_by` gains `"env"`), `CHANGELOG.md`.
- Tests per the `vmodel` skill.
