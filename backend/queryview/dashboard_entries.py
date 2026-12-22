"""A dashboard query entry: a SQL string, run on the viewer's connection, or a
map `{connection, query, database?}` naming a stored connection and, optionally,
its database. A dashboard is one kind: every entry and every `options_query`
param names a connection (federated), or none does; `MIXED` otherwise.

Two checks share the shape. `queries_error` is strict, for the agent tools,
import and git sync: it names what is malformed. `clean_queries` is lenient,
for Save and run requests: it keeps the entries that can run and drops the
rest. A string entry is never judged here beyond being a string.

`upgrade` reads a dashboard stored before the rename of `sql` to `query` (and
`options_sql` to `options_query`): a load from the store or the git-sync repo and a
browser's body pass through it. A YAML import and an agent's arguments take the
new names only."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import Field

from .strict import Strict, Text, refusal

Entry = str | dict[str, Any]

MIXED = "every query and options_query names a connection, or none does"


class When(Strict):
    """`when: {param, has_line}`: the entry runs only while `has_line` holds."""

    param: Text
    has_line: Text


class QueryEntry(Strict):
    """A map entry. A stored `sql` is renamed before it gets here (upgrade).
    `on_error: report` fails the entry alone; `when` skips it by a param."""

    renamed = {"sql": "query"}

    query: Text
    connection: Text
    database: Text = Field(default=None)  # type: ignore[assignment]  # optional, but not null
    on_error: Literal["report"] = Field(default=None)  # type: ignore[assignment]
    when: When = Field(default=None)  # type: ignore[assignment]


def has_line(value: str, text: str) -> bool:
    """Whether a line of `value` is `text`, trimmed and ignoring case; a blank line is none."""
    want = text.strip().casefold()
    return bool(want) and any(line.strip().casefold() == want for line in value.splitlines())


def when_holds(when: Mapping[str, str] | None, values: Mapping[str, Any]) -> bool:
    """Whether an entry with this `when` runs for the param `values`; always without one."""
    return not when or has_line(str(values.get(when["param"]) or ""), when["has_line"])


def _undeclared(entry: dict[str, Any], params: object) -> str | None:
    """The param a map entry's `when` names that `params` does not declare."""
    when = entry.get("when")
    if not isinstance(when, dict):
        return None
    # A list: `params` is not validated yet, so a name may be unhashable.
    names = [p.get("name") for p in params if isinstance(p, dict)] if isinstance(params, list) else []
    return None if when.get("param") in names else str(when.get("param"))


def queries_error(raw: object, params: object = None) -> str | None:
    """Strict: why `raw` is not a {name: entry} map, or None. Strings pass whatever
    they hold. A `when` must name a param of `params`."""
    if not isinstance(raw, dict):
        return "queries must be a {name: SQL} map"
    for name, entry in raw.items():
        if not isinstance(name, str) or not isinstance(entry, (str, dict)):
            return "queries must be a {name: SQL} map"
        if isinstance(entry, dict) and (why := refusal(QueryEntry, entry)):
            return f"query {name!r}: {why}"
    return when_error(raw, params)


def when_error(raw: object, params: object) -> str | None:
    """The first map entry of `raw` whose `when` names a param `params` does not
    declare, worded; None. Save checks it alone: its other checks are lenient."""
    for name, entry in raw.items() if isinstance(raw, dict) else ():
        if isinstance(entry, dict) and (missing := _undeclared(entry, params)):
            return f"query {name!r}: when names undeclared param {missing!r}"
    return None


def _runnable(entry: object, params: object) -> bool:
    if isinstance(entry, str):
        return bool(entry.strip())
    return isinstance(entry, dict) and refusal(QueryEntry, entry) is None and _undeclared(entry, params) is None


def clean_queries(raw: object, params: object = None) -> dict[str, Entry]:
    """Lenient: the entries of `raw` with a non-empty name that can run; one whose
    `when` names an undeclared param is dropped, never run unguarded."""
    if not isinstance(raw, dict):
        return {}
    return {k: v for k, v in raw.items() if isinstance(k, str) and k and _runnable(v, params)}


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
