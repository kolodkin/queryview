"""Where a Postgres SELECT's columns come from, read from the query tree the
server stores for a view over it (`pg_rewrite.ev_action`).

The text is `{NODE :field value ...}` and `(list ...)`, written by Postgres's
outfuncs.c; only the few fields below are read, and a tree they do not describe
raises or gives no source. A column is followed through subqueries, CTEs and
joins down to a table, keeping which use of the table it is, so the two sides
of a self-join stay apart."""

from __future__ import annotations

import re
from typing import Any, NamedTuple

_TOKEN = re.compile(r"[(){}]|(?:\\.|[^\s(){}\\])+", re.DOTALL)

# RTEKind in parsenodes.h: what an entry of a query's FROM is.
_RELATION, _SUBQUERY, _JOIN, _CTE = "0", "1", "2", "6"


class Origin(NamedTuple):
    use: tuple[int, ...]  # the FROM entries passed on the way down
    relid: str
    attnum: int


def _parse(text: str) -> Any:
    """Nodes as {field: value} with the node's name at "", lists as lists, the
    rest as the text written. Of a field of several values only the first is kept."""
    # Not findall: one call over megabytes would stall every other thread.
    tokens = [m[0] for m in _TOKEN.finditer(text)]
    at = 0

    def value() -> Any:
        nonlocal at
        token = tokens[at]
        at += 1
        if token == "(":
            items = []
            while tokens[at] != ")":
                items.append(value())
            at += 1
            return items
        if token != "{":
            return token
        node: dict[str, Any] = {"": tokens[at]}
        at += 1
        while tokens[at] != "}":
            field = tokens[at][1:]
            at += 1
            node[field] = value()
            while tokens[at] != "}" and not tokens[at].startswith(":"):
                value()
        at += 1
        return node

    return value()


def _column(query: Any, attnum: int, above: list[Any]) -> Origin | None:
    """The origin of `query`'s result column `attnum`; `above` are the queries around it."""
    # Newer servers route a grouped column through an entry of its own, older ones
    # do not: a grouped query has no sources on either.
    grouped = query["hasAggs"] == "true" or query["groupClause"] != "<>" or query["groupingSets"] != "<>"
    if grouped or query["setOperations"] != "<>":
        return None
    return _origin(query, query["targetList"][attnum - 1]["expr"], above)


def _origin(query: Any, expr: Any, above: list[Any]) -> Origin | None:
    if not isinstance(expr, dict) or expr[""] != "VAR" or expr["varlevelsup"] != "0":
        return None
    entry, attnum = int(expr["varno"]), int(expr["varattno"])
    if attnum < 1:  # a whole row or a system column
        return None
    rte = query["rtable"][entry - 1]
    kind, scope = rte["rtekind"], [query, *above]
    if kind == _RELATION:
        return Origin((entry,), rte["relid"], attnum)
    if kind == _JOIN:
        return _origin(query, rte["joinaliasvars"][attnum - 1], above)
    if kind == _SUBQUERY:
        inner = rte["subquery"]
    elif kind == _CTE:
        scope = scope[int(rte["ctelevelsup"]) :]
        inner = next(c["ctequery"] for c in scope[0]["cteList"] if c["ctename"] == rte["ctename"])
    else:
        return None
    found = _column(inner, attnum, scope)
    return found and found._replace(use=(entry, *found.use))


def origins(ev_action: str, columns: int) -> list[Origin | None]:
    """The origin of each of the view's `columns`, None for one that is not a table's column as is."""
    query = _parse(ev_action)[0]
    return [_column(query, i, []) for i in range(1, columns + 1)]
