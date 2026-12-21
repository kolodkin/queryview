"""A dashboard query entry: a SQL string, run on the viewer's connection, or a
map `{connection, query, database?}` naming a stored connection and, optionally,
its database. A dashboard is one kind: every entry and every `options_query`
param names a connection (federated), or none does; `MIXED` otherwise.

Two checks share the shape. `queries_error` is strict, for the agent tools,
import and git sync: it names what is malformed. `clean_queries` is lenient,
for Save and run requests: it keeps the entries that can run and drops the
rest. A string entry is never judged here beyond being a string.

`upgrade` reads a dashboard stored before the rename of `sql` to `query` (and
`options_sql` to `options_query`): every load from the store, git or a YAML
file passes through it."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

Entry = str | dict[str, str]

MIXED = "every query and options_query names a connection, or none does"

_KEYS = ("connection", "query", "database")


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def map_error(entry: dict[str, Any]) -> str | None:
    """Why a map entry is malformed, or None."""
    if "sql" in entry:  # a stored one is renamed before it gets here (upgrade)
        return "sql is now query"
    for key in entry:
        if key not in _KEYS:
            return f"unknown key {key!r}"
    for key in ("query", "connection"):
        if not _text(entry.get(key)):
            return f"{key} must be a non-empty string"
    if "database" in entry and not _text(entry["database"]):
        return "database must be a non-empty string"
    return None


def queries_error(raw: object) -> str | None:
    """Strict: why `raw` is not a {name: entry} map, or None. Strings pass whatever they hold."""
    if not isinstance(raw, dict):
        return "queries must be a {name: SQL} map"
    for name, entry in raw.items():
        if not isinstance(name, str) or not isinstance(entry, (str, dict)):
            return "queries must be a {name: SQL} map"
        if isinstance(entry, dict) and (why := map_error(entry)):
            return f"query {name!r}: {why}"
    return None


def _runnable(entry: object) -> bool:
    if isinstance(entry, str):
        return bool(entry.strip())
    return isinstance(entry, dict) and map_error(entry) is None


def clean_queries(raw: object) -> dict[str, Entry]:
    """Lenient: the entries of `raw` with a non-empty name that can run."""
    if not isinstance(raw, dict):
        return {}
    return {k: v for k, v in raw.items() if isinstance(k, str) and k and _runnable(v)}


def entry_query(entry: Entry) -> str:
    return entry if isinstance(entry, str) else entry["query"]


def entry_connection(entry: Entry) -> tuple[str, str | None] | None:
    """`(connection, database)` of a map entry, None for a string."""
    return None if isinstance(entry, str) else (entry["connection"], entry.get("database"))


def is_federated(queries: Mapping[str, Entry], params: object) -> bool:
    """Whether the dashboard names connections; ValueError(MIXED) when it only partly does.
    A param's `connection: ""` counts as none: validation, run first, refuses it."""
    named = [not isinstance(e, str) for e in queries.values()]
    if isinstance(params, list):
        named += [bool(p.get("connection")) for p in params if isinstance(p, dict) and p.get("options_query")]
    if any(named) and not all(named):
        raise ValueError(MIXED)
    return bool(named) and named[0]


def _renamed(d: dict[str, Any], old: str, new: str) -> dict[str, Any]:
    return {(new if k == old and new not in d else k): v for k, v in d.items()}


def upgrade(queries: Any, params: Any) -> tuple[Any, Any]:
    """`queries` and `params` with the legacy keys `sql` / `options_sql` renamed; other values pass as is."""
    if isinstance(queries, dict):
        queries = {k: _renamed(e, "sql", "query") if isinstance(e, dict) else e for k, e in queries.items()}
    if isinstance(params, list):
        params = [_renamed(p, "options_sql", "options_query") if isinstance(p, dict) else p for p in params]
    return queries, params
