# Commit Guideline

1. Avoid `Co-Authored-By: Claude` (and similar Claude/AI attribution) trailers in
   commit messages and PR bodies.

# Changelog and versioning

1. Record each notable change under **Unreleased** in `CHANGELOG.md`, in the
   change that makes it, following
   [Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/).
2. After merging `main` into a branch, fix `CHANGELOG.md` in the same merge:
   keep both sides' entries, and move this branch's entries back under
   **Unreleased** when `main` has released the section they were in.
3. QueryView is on `0.x.y` versions: a breaking change bumps the minor version
   (`0.1.0` → `0.2.0`), anything else the patch version (`0.1.0` → `0.1.1`).
   See `CONTRIBUTING.md`, "Release to PyPI".

# Data Privacy

1. **Never commit tenant data.** Real customer, tenant, or environment
   identifiers (database and table names, hostnames, account or user names,
   query results, screenshots of live data) must not appear in code, tests,
   fixtures, docs, or commit messages.
2. **Always anonymize.** When an example needs realistic-looking data, invent
   generic names (e.g. `sales_reporting`, `example.internal`). Rewrite any
   pasted samples before using them.
3. If tenant data slips into history, rewrite the commits to remove it and
   force-push the branch rather than adding a follow-up commit.

# Operational Guidelines

1. Use `uv run` (e.g. `uv run pytest`, `uv run python ...`), not `python -m` or a
   manually activated virtualenv.

# Tests

Before a change that alters behavior, and before adding, changing or running a
test, load the project `vmodel` skill and the `devpowers:vmodel` skill it extends: it ties each test to the doc statement
it proves, and says which layer a test belongs in, where it lives, and which
fixtures to reuse.

Don't run a full suite (backend, frontend or browser) locally: run lint, types
and the test files your change touches, push, and wait for CI to run the rest.
This overrides the full runs in the `vmodel` skill's "Go up" step.

# Conventions

## Docs

`docs/AGENTS.md` covers `docs/`; `frontend/AGENTS.md` covers `frontend/`.

## Python

- **Imports at the top of the file.** No imports inside functions or tests;
  break an import cycle by moving the code that needs both modules, not by
  importing lazily.
- **Avoid `__all__`.** Don't declare `__all__` in modules or packages. Keep the
  public surface implicit: import a name where it's defined (e.g.
  `from queryview.drivers.base import DriverConfig`) rather than re-exporting it
  through a package `__init__` and listing it in `__all__`. A package `__init__`
  may still import names it genuinely uses (e.g. building a registry), but it
  should not maintain an explicit export list.
