"""Rows as a graph, the part every SQL driver shares: node and relationship
ids, the foreign key ends a table sits at, the shape of `around`'s rows, and
the key cache. See docs/specs/explorer.md, "Rows as a graph"; each driver
reads its own catalog and writes its own SQL."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any, NamedTuple

from .base import Column, Err, QueryRows, RowsResult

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


def page_ids(node_ids: list[str]) -> list[list[str]] | Err:
    """`linked`'s node ids parsed, all of one table."""
    parsed = [p for p in map(parse_id, node_ids) if p is not None]
    if len(parsed) < len(node_ids) or len({p[0] for p in parsed}) > 1:
        return Err("invalid node id")
    return parsed


def key_of(keys: Keys, ids: list[list[str]]) -> list[tuple[str, str]] | Err:
    """The usable key of the table parsed `ids` (one or more) name, each with a value per key column."""
    key = keys.get(ids[0][0])
    if key is None or any(len(p) != len(key) + 1 for p in ids):
        return Err("no such table or key")
    return key


def ends(table: str, keys: Keys, fks: list[Fk]) -> list[tuple[Fk, str, bool]]:
    """One entry per foreign key end `table` sits at: (key, other table, the row is the child)."""
    out = [(f, f.parent, True) for f in fks if f.child == table and f.parent in keys]
    return out + [(f, f.child, False) for f in fks if f.parent == table and f.child in keys]


def pairs(f: Fk, is_child: bool) -> list[tuple[str, str]]:
    """(this row's column, the other row's column) for each column of `f`."""
    mine, theirs = (f.child_cols, f.parent_cols) if is_child else (f.parent_cols, f.child_cols)
    return list(zip(mine, theirs, strict=True))


def on(f: Fk, is_child: bool, q: Callable[[str], str]) -> str:
    """The join of row `t` to the row `o` at the other end of `f`, identifiers quoted with `q`."""
    return " AND ".join(f"o.{q(b)} = t.{q(a)}" for a, b in pairs(f, is_child))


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


class Source(NamedTuple):
    """The table column a result column is. `use` tells two uses of one table apart."""

    use: Any
    table: str
    column: str


def result_graph(sources: list[Source | None], catalog: Catalog) -> dict[str, Any] | None:
    """How any SELECT's rows read as a graph, None when they do not: a node per use
    of a table whose whole key is in the result, a link per foreign key between two
    of them. Columns are positions in the row; `on` pairs the child's with the parent's."""
    keys, fks = catalog
    uses: dict[tuple[Any, str], dict[str, int]] = {}
    for i, s in enumerate(sources):
        if s is not None:
            uses.setdefault((s.use, s.table), {}).setdefault(s.column, i)
    found = [(t, cols) for (_, t), cols in uses.items() if t in keys and all(c in cols for c, _ in keys[t])]
    if not found:
        return None
    links = [
        {"type": f.name, "start": a, "end": b, "on": [[mine[c], theirs[p]] for c, p in pairs(f, True)]}
        for f in fks
        for a, (child, mine) in enumerate(found)
        for b, (parent, theirs) in enumerate(found)
        if (child, parent) == (f.child, f.parent)
        and all(c in mine for c in f.child_cols)
        and all(p in theirs for p in f.parent_cols)
    ]
    nodes = [{"table": t, "key": [cols[c] for c, _ in keys[t]], "columns": list(cols.items())} for t, cols in found]
    return {"nodes": nodes, "links": links}


# The keys of each (driver, host, port, user, database) read so far; see
# docs/specs/explorer.md, "Why the keys are cached".
catalogs: dict[tuple[Any, ...], Catalog] = {}


async def cached(at: tuple[Any, ...], read: Callable[[], Awaitable[Catalog]], fresh: bool = False) -> Catalog:
    """The catalog kept at `at`, read with `read` the first time or when `fresh`."""
    if fresh or at not in catalogs:
        catalogs[at] = await read()
    return catalogs[at]


def forget(at: tuple[Any, ...]) -> None:
    """Read the catalog at `at` again the next time it is needed."""
    catalogs.pop(at, None)
