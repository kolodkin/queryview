"""The query trees are cut down to the fields pgtree reads, in the text form
Postgres writes them; e2e/scripts.spec.ts reads a server's own."""

from __future__ import annotations

import pytest

from queryview.drivers.pgtree import Origin, origins


def _var(entry: int, attnum: int, up: int = 0) -> str:
    return f"{{VAR :varno {entry} :varattno {attnum} :varnullingrels (b 1) :varlevelsup {up} :location 7}}"


def _table(relid: int) -> str:
    return rf"{{RANGETBLENTRY :alias {{ALIAS :aliasname my\ \{{t :colnames <>}} :rtekind 0 :relid {relid} :relkind r}}"


def _sub(query: str) -> str:
    return f"{{RANGETBLENTRY :rtekind 1 :subquery {query}}}"


def _cte_ref(name: str, up: int = 0) -> str:
    return f"{{RANGETBLENTRY :rtekind 6 :ctename {name} :ctelevelsup {up}}}"


def _query(
    rtable: list[str], targets: list[str], ctes: dict[str, str] | None = None, aggs: str = "false", **fields: str
) -> str:
    entries = " ".join(f"{{TARGETENTRY :expr {t} :resno {i} :resname :x}}" for i, t in enumerate(targets, 1))
    cte_list = " ".join(f"{{COMMONTABLEEXPR :ctename {n} :ctequery {q}}}" for n, q in (ctes or {}).items())
    f = {"groupClause": "<>", "groupingSets": "<>", "setOperations": "<>"} | fields
    return (
        f"{{QUERY :commandType 1 :hasAggs {aggs} :cteList ({cte_list}) :rtable ({' '.join(rtable)}) "
        f":targetList ({entries}) " + " ".join(f":{k} {v}" for k, v in f.items()) + "}"
    )


def _origins(query: str, columns: int) -> list[Origin | None]:
    return origins(f"({query})", columns)


def test_a_column_as_is_has_an_origin_and_a_computed_one_has_none():
    const = r"{CONST :consttype 25 :constvalue 4 [ 16 0 0 0 ] :location 3}"
    call = f"{{FUNCEXPR :funcid 871 :args ({_var(1, 2)})}}"
    q = _query([_table(70)], [_var(1, 2), const, call, _var(1, 0), _var(1, 1, up=1)])
    assert _origins(q, 5) == [Origin((1,), "70", 2), None, None, None, None]


def test_a_self_join_inside_a_subquery_stays_two_uses():
    inner = _query([_table(70), _table(70)], [_var(1, 1), _var(2, 1)])
    a, b = _origins(_query([_sub(inner)], [_var(1, 1), _var(1, 2)]), 2)
    assert a == Origin((1, 1), "70", 1) and b == Origin((1, 2), "70", 1)


def test_a_cte_is_followed_from_each_level_and_use():
    books = _query([_table(70)], [_var(1, 3)])
    # `late` reads `early`, a sibling: one level up from inside it.
    late = _query([_cte_ref("early", up=1)], [_var(1, 1)])
    q = _query([_cte_ref("late"), _cte_ref("late")], [_var(1, 1), _var(2, 1)], {"early": books, "late": late})
    assert _origins(q, 2) == [Origin((1, 1, 1), "70", 3), Origin((2, 1, 1), "70", 3)]


def test_a_named_join_is_followed_to_its_side():
    join = f"{{RANGETBLENTRY :rtekind 2 :joinaliasvars ({_var(1, 1)} {_var(2, 4)})}}"
    assert _origins(_query([_table(70), _table(71), join], [_var(3, 2)]), 1) == [Origin((2,), "71", 4)]


@pytest.mark.parametrize(
    "fields",
    [
        {"aggs": "true"},
        {"groupClause": "({SORTGROUPCLAUSE :tleSortGroupRef 1})"},
        {"groupingSets": "({GROUPINGSET :kind 1})"},
        {"setOperations": "{SETOPERATIONSTMT :op 1}"},
    ],
)
def test_a_grouped_or_combined_query_has_no_origins(fields):
    q = _query([_table(70)], [_var(1, 1)], **fields)
    assert _origins(q, 1) == [None]
    assert _origins(_query([_sub(q)], [_var(1, 1)]), 1) == [None]
