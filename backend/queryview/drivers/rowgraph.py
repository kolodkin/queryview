"""Rows as a graph, the part every SQL driver shares: node and relationship
ids, the foreign key ends a table sits at, the shape of `around`'s rows, and
the key cache. See docs/architecture/api.md, "Rows as a graph"; each driver
reads its own catalog and writes its own SQL."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any, NamedTuple

from .base import Column, QueryRows, RowsResult

GRAPH_META = [Column("n", "Node"), Column("r", "Relationship"), Column("m", "Node")]

# A table's usable primary key: [(column, type), ...] in key order.
Keys = dict[str, list[tuple[str, str]]]


class Fk(NamedTuple):
    name: str
    child: str
    child_cols: list[str]
    parent: str
    parent_cols: list[str]


Catalog = tuple[Keys, list[Fk]]


def node_id(table: str, key: list[str]) -> str:
    # Compact, as the browser's JSON.stringify writes it.
    return json.dumps([table, *key], separators=(",", ":"), ensure_ascii=False)


def parse_id(raw: Any) -> list[str] | None:
    """A node id's `[table, key value, ...]`, None when it is not one."""
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return None
    ok = isinstance(parsed, list) and len(parsed) >= 2 and all(isinstance(v, str) for v in parsed)
    return parsed if ok else None


def ends(table: str, keys: Keys, fks: list[Fk]) -> list[tuple[Fk, str, bool]]:
    """One entry per foreign key end `table` sits at: (key, other table, the row is the child)."""
    out = [(f, f.parent, True) for f in fks if f.child == table and f.parent in keys]
    return out + [(f, f.child, False) for f in fks if f.parent == table and f.child in keys]


def pairs(f: Fk, is_child: bool) -> list[tuple[str, str]]:
    """(this row's column, the other row's column) for each column of `f`."""
    mine, theirs = (f.child_cols, f.parent_cols) if is_child else (f.parent_cols, f.child_cols)
    return list(zip(mine, theirs, strict=True))


def with_keys(tables: list[dict[str, Any]], catalog: Catalog) -> list[dict[str, Any]]:
    """The table list, giving `key` to each table a foreign key links to another keyed one."""
    keys, fks = catalog
    linked = {t for t in keys if ends(t, keys, fks)}
    return [{**t, **({"key": [c for c, _ in keys[t["name"]]]} if t["name"] in linked else {})} for t in tables]


def graph_rows(
    table: str, values: list[str], row: dict[str, Any], links: list[tuple[Fk, str, bool, list[str], dict[str, Any]]]
) -> RowsResult:
    """`around`'s rows: the picked row `n`, then a relationship and the row at its
    other end per link (key, other table, the row is the child, other key, other row)."""
    here = node_id(table, values)
    n = {"id": here, "labels": [table], "properties": row}
    data = []
    for f, other, is_child, key, props in links:
        there = node_id(other, key)
        start, end = (here, there) if is_child else (there, here)
        r = {
            "id": f"[{json.dumps(f.name, ensure_ascii=False)},{start},{end}]",
            "type": f.name,
            "start": start,
            "end": end,
            "properties": {},
        }
        data.append([n, r, {"id": there, "labels": [other], "properties": props}])
    return RowsResult(QueryRows(GRAPH_META, data or [[n, None, None]]))


# The keys of each (driver, host, port, user, database) read so far; see
# docs/architecture/api.md, "Why the keys are cached".
catalogs: dict[tuple[Any, ...], Catalog] = {}


async def cached(at: tuple[Any, ...], read: Callable[[], Awaitable[Catalog]], fresh: bool = False) -> Catalog:
    """The catalog kept at `at`, read with `read` the first time or when `fresh`."""
    if fresh or at not in catalogs:
        catalogs[at] = await read()
    return catalogs[at]
