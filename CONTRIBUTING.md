# Contributing to QueryView

QueryView is a **Python** backend (**FastAPI + SQLModel**) serving `/api/*`, a
**Vite + React + TypeScript** SPA with **Tailwind CSS**, and a
**[Playwright](https://playwright.dev)** end-to-end suite. This page covers
working on it; [README.md](README.md) covers running it.

## Layout

```
.
├── backend/         # Python FastAPI + SQLModel app exposing /api/* (queryview package)
├── frontend/        # Vite + React + TS + Tailwind v4 SPA (npm workspace)
├── e2e/             # Playwright (TypeScript) browser tests
├── docs/            # Docs: user_guide (requirements) and specs (architecture and design)
├── pyproject.toml   # Backend deps + console script + `test` group (uv)
└── package.json     # npm workspace root: dev orchestration, frontend build, e2e
```

## Design docs

The user guide is listed in [README.md](README.md#documentation); the
layers are described in [docs/AGENTS.md](docs/AGENTS.md).

### Specs

- [specs/overview.md](docs/specs/overview.md) — the components and the contracts between them.
- [specs/api.md](docs/specs/api.md) — the rules every endpoint shares, and the endpoint list.
- [specs/connect.md](docs/specs/connect.md) — how a connection is saved, checked, locked, kept read-only and held open.
- [specs/query.md](docs/specs/query.md) — cursor paging, sorting and time limits.
- [specs/explorer.md](docs/specs/explorer.md) — what each driver lists, DuckDB folders, and rows as a graph.
- [specs/workspace.md](docs/specs/workspace.md) — the workspace endpoints.
- [specs/export_import.md](docs/specs/export_import.md) — the YAML endpoints.
- [specs/storage.md](docs/specs/storage.md) — the data directory, migrations, connection table, encryption.
- [specs/mcp.md](docs/specs/mcp.md) — the MCP tools, what a locked connection refuses, and the channel a push travels to the tab.
- [specs/session.md](docs/specs/session.md) — how a session is stored and how a tab claims one.
- [specs/dashboard.md](docs/specs/dashboard.md) — running a dashboard's queries, which connection each uses, and how its HTML is isolated.
- [specs/scripts.md](docs/specs/scripts.md) — how the Scripts page and the server split a script alike.
- [specs/render.md](docs/specs/render.md) — how `queryview render` runs a query and builds its page.
- [specs/gitsync.md](docs/specs/gitsync.md) — the clone, commits and merges behind workspace git sync.
- [specs/hooks.md](docs/specs/hooks.md) — how a hook's script runs in a sandbox.
- [specs/neo4j.md](docs/specs/neo4j.md) — how the Neo4j driver turns a graph into rows.
- [specs/graphql.md](docs/specs/graphql.md) — how the GraphQL driver turns a response into rows and pages it.
- [specs/rest.md](docs/specs/rest.md) — how the REST driver runs a request line and finds its rows.

## Prerequisites

- [uv](https://docs.astral.sh/uv/) — runs the Python backend and its tests
  (it manages the Python toolchain and dependencies for you).
- [Node.js](https://nodejs.org) 20+ (with npm) — runs the root tasks, the Vite
  frontend and the Playwright e2e suite.

## Install

Install the backend's Python dependencies (uv reads the root `pyproject.toml`;
the package lives in `backend/queryview`):

```bash
uv sync
```

Install the JavaScript dependencies (the frontend workspace and Playwright) and
fetch the Playwright browser:

```bash
npm install
npx playwright install chromium
```

## Run dev servers

Run backend and frontend together:

```bash
npm run dev
```

Or individually:

```bash
npm run backend    # the API alone, reloading: `queryview --api-only --reload --host 127.0.0.1` on http://localhost:8312
npm run frontend   # http://localhost:5173
```

The Vite dev server proxies `/api/*` to the FastAPI backend, so the SPA can call the API on the same origin.

To serve everything from one backend on any port, run `PORT=<port> npm run debug`
(default 8312): the backend reloads on Python changes and `frontend/dist` is
rebuilt on save (refresh the browser to see frontend changes). It uses the same
`~/.queryview` state as an installed QueryView; set `DATA_DIR` for a throwaway one.

The repo's `.mcp.json` deliberately omits the queryview MCP server. In Claude
Code, `/debug <port>` runs `npm run debug` and registers the server in local
scope against that port.

## Build & preview production

```bash
npm run build      # produces frontend/dist/
npm run start      # `queryview`: FastAPI serves dist/ + /api on :8312
npm run preview    # build && start in one shot
```

In production there is no Vite — the FastAPI backend serves the bundled SPA from `frontend/dist/` and falls back to `index.html` for any unknown non-`/api` path so client-side routing works. Override the dist location with `STATIC_ROOT=/path/to/dist`.

## Tests

Backend tests live beside the code they test inside `backend/queryview`, and
ship in the wheel; the `vmodel_check` script's tests in `scripts/` do not:

```bash
uv run --group test pytest -n auto backend/queryview scripts
```

The e2e suite is [Playwright Test](https://playwright.dev/docs/intro) in
TypeScript (`e2e/*.spec.ts`, config in `playwright.config.ts`). Each worker
starts its own backend from `.venv` (so `uv sync` first) on a throwaway
`DATA_DIR`. `npm run e2e` builds the SPA (`build:e2e`, which shortens the
session heartbeat) and runs the suite; to skip the build, or pick tests:

```bash
npm run e2e
npx playwright test -g workspaces    # reuse the existing build
```

To test a server you started yourself (e.g. `npm run dev`, or a built preview),
point at it with `BASE_URL=http://localhost:5173 npx playwright test`; it then
runs on one worker. That server must run with `DATA_DIR` set to a scratch
folder: the suite writes dashboards, connections and sessions, and refuses a
backend on the default `~/.queryview`. Set its `AGENT_FILE_PATHS` to `qv-e2e-agent`
in the system temp folder, where the seeded files are.

CI splits the suite over shards by `e2e/shard-weights.txt`, a share of the tests per
shard. `test-py-nightly.yml` opens a PR with new weights when the shards have drifted
apart; changing the number of shards in `ci.yml` needs a weight for each.

The suite needs a real ClickHouse (`:8123`), Postgres (`:5432`), MySQL (`:3306`) and Neo4j
(Bolt on `:7687`, authentication off), the way CI
has them. The scripts under `claudeai/` install and run them locally (standalone
ClickHouse binary, a Postgres cluster, a MySQL 8.4 tarball and a Neo4j Community tarball, which
needs Java 21, under `.cache/`); they are written for
the Claude Code web container and refuse to run elsewhere unless you opt in:

```bash
CLAUDEAI_ALLOW_LOCAL=1 claudeai/run.sh --clickhouse --postgres --mysql --git-daemon   # install (first run) and start
CLAUDEAI_ALLOW_LOCAL=1 claudeai/run.sh      # no flags: lists the services
CLAUDEAI_ALLOW_LOCAL=1 claudeai/run.sh stop
```

## Lint & type-check

[pre-commit](https://pre-commit.com) runs ruff (lint + format) and pyright, the
same checks CI's `lint` job runs, and the vmodel check
(`scripts/vmodel_check.py`). A vmodel failure means a doc statement (marked
`<!-- req: tag 1, tag 2 -->`) with no proving test, malformed or duplicate tags, a test naming an unknown ID, or an untagged page or test file; the rules
are in the `devpowers:vmodel` skill and `.claude/skills/vmodel/SKILL.md`. Pyright resolves imports from the project's
`.venv`, so sync first:

```bash
uv sync --group dev
uv run pre-commit install    # once, to run on every commit
uv run pre-commit run --all-files
```

## Release to PyPI

The **Publish to PyPI** workflow (`.github/workflows/publish.yaml`, manual
dispatch with a `vX.Y.Z` tag input) builds the SPA into the wheel
(`queryview/static/`), then gates the release on the installed wheel: an HTTP
smoke test, the packaged backend test suite (`pytest --pyargs queryview`), and
the Playwright e2e suite driving the packaged server (skippable via the
`skip-e2e` input for emergencies). It then publishes
[`queryview`](https://pypi.org/project/queryview/) via PyPI trusted publishing,
pushes the tag, and creates the GitHub release. The package version comes
from the tag (no version bump in `pyproject.toml`).

[`CHANGELOG.md`](CHANGELOG.md) follows
[Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/): record each
notable change under **Unreleased** in the change that makes it. After merging
`main` into a branch, fix the changelog in the same merge: keep both sides'
entries, and move the branch's entries back under **Unreleased** when `main`
has released the section they were in. To release:

1. On a branch, rename **Unreleased** to
   `## [X.Y.Z] - YYYY-MM-DD`, add an empty **Unreleased** above it and update
   the compare links at the bottom.
2. Merge its pull request to `main`.
3. Run the workflow on `main` with the tag.

The workflow refuses any other branch, a tag that is not the changelog's
latest section, and a build whose `/api/health` reports another version. QueryView is still on `0.x.y`
versions: a breaking change bumps the minor version (`0.1.0` → `0.2.0`),
anything else the patch version (`0.1.0` → `0.1.1`).

An installed wheel serves the bundled UI by default — see the
[quick start](README.md#quick-start).
