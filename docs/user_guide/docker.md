# Docker

Every release publishes `ghcr.io/kolodkin/queryview` (`linux/amd64`,
`linux/arm64`), tagged `vX.Y.Z` and, for non-pre-releases, `latest`:

```bash
mkdir -p ~/.queryview
docker run -d --name queryview \
  -p 127.0.0.1:8312:8312 \
  -v ~/.queryview:/var/lib/queryview \
  ghcr.io/kolodkin/queryview:latest
```

- **State:** everything (`db.sqlite`, `encryption.key`, the workspaces' folders under `gitsync/`)
  lives in `/var/lib/queryview`, so the mount keeps it across restarts and
  upgrades. Without `-v` it is lost when the container is removed.
- **Shared with `uvx`:** `~/.queryview` is also where a local `uvx queryview`
  keeps its state. Don't run both at once.
- **Ownership:** the container runs as UID 1000. Create the directory first so
  Docker doesn't make it root-owned; if `id -u` isn't 1000, add
  `--user "$(id -u):$(id -g)"`. A named volume (`-v queryview-data:/var/lib/queryview`)
  avoids this but no longer shares state with `uvx`.
- **Port:** the container listens on 8312; remap the host side,
  `-p 127.0.0.1:9000:8312`. Keep `127.0.0.1` — QueryView has no login.

## Connecting to databases on your machine

Inside the container, `localhost` is the container itself. To reach a database:

- **On the host:** use `host.docker.internal` (on Linux, add
  `--add-host=host.docker.internal:host-gateway`).
- **In another container:** `docker network connect <net> queryview`, then use
  its container name as the host.
- **Host networking:** `--network host` makes `localhost` your machine (Linux,
  or Docker Desktop 4.34+ with host networking enabled); `-p` is then ignored.

## Git sync

The image ships `git`, and the mount above covers the clones. Give the
workspace an HTTPS remote carrying a scoped, expiring token —
[gitsync.md](./gitsync.md) has the URL form and what becomes of the credential.

SSH also works, but nothing in the container can answer a prompt: the key must
be passphrase-free and `known_hosts` must already list the host. Mount one
dedicated deploy key, not your whole `.ssh`, readable by UID 1000:

```bash
docker run -d --name queryview \
  -p 127.0.0.1:8312:8312 \
  -v ~/.queryview:/var/lib/queryview \
  -v ~/.ssh/queryview_deploy:/home/queryview/.ssh/id_ed25519:ro \
  -v ~/.ssh/known_hosts:/home/queryview/.ssh/known_hosts:ro \
  ghcr.io/kolodkin/queryview:latest
```

## Connections from the environment

Pass [environment connections](./connect.md#environment-connections) like any other
variable. A database on your machine is `host.docker.internal`, as above:

```bash
docker run ... \
  -e QV_CONNECTION_0_NAME=warehouse -e QV_CONNECTION_0_TYPE=clickhouse \
  -e QV_CONNECTION_0_HOST=host.docker.internal -e QV_CONNECTION_0_PORT=8123 \
  -e QV_CONNECTION_0_USERNAME=reader -e QV_CONNECTION_0_PASSWORD=... ...
```

A file written by [`queryview export-env`](./creds.md#exporting-connections) is not a
`--env-file`: its values are quoted.

## Hooks

A [hook](./hooks.md) reads none of the container's environment and fetches
from no host until you list them, comma-separated:

```bash
docker run ... -e HOOK_ENV_VARS=WATCH_API_TOKEN -e HOOK_FETCH_HOSTS=api.example.internal ...
```
