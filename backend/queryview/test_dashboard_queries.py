"""Dashboard query runner: runs on the session's connection, typed and
column-oriented straight from the driver's rows (no text round-trip),
fail-fast on the first failing query."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

import queryview.connect as connect
from queryview import sessions, workspaces
from queryview.dashboard_entries import MIXED
from queryview.dashboard_queries import (
    DASHBOARD_CONCURRENCY,
    LookupError_,
    Target,
    clean_values,
    ready_sql,
    run_dashboard,
    run_dashboard_on,
    run_dashboard_queries,
)
from queryview.drivers import DRIVERS
from queryview.drivers.base import Column, DatabasesResult, Err, QueryRows, RowsResult, query_timeout
from queryview.test_dashboard_params import PG


class _RowsDriver:
    type = "rowsfake"
    requires_database = False
    ident_quote = '"'
    backslash_escapes = False
    doubles_quotes = True
    string_quote = "'"

    def parse_config(self, body):
        return {"v": 1}, None

    def config_to_dict(self, c):
        return c

    def config_from_dict(self, d):
        return d

    async def test(self, c):
        return {"ok": True, "message": "ok"}

    async def list_databases(self, c, limit=1000, current=None):
        return DatabasesResult([])

    async def run_query(self, c, sql, database, limit, offset, order_by):
        if "fail" in sql:
            return Err("bad sql")
        return RowsResult(QueryRows([Column("n", "Int32"), Column("s", "String")], [[1, "a"], [2, "b"]]))


# req: dashboard, run, columns
def test_run_queries_returns_typed_columns(monkeypatch):
    monkeypatch.setitem(DRIVERS, "rowsfake", _RowsDriver())
    asyncio.run(connect.connect_new("s-dash", "dash", {"v": 1}, "rowsfake"))
    out = asyncio.run(run_dashboard_queries("s-dash", {"q": "SELECT 1"}))
    assert out["ok"]
    assert out["results"] == {"q": {"n": [1, 2], "s": ["a", "b"]}}
    assert out["meta"] == {"q": [{"name": "n", "type": "Int32"}, {"name": "s", "type": "String"}]}


# req: dashboard, run, failed, whole
# req: dashboard, run, failed, named
def test_run_queries_fails_fast_with_query_name(monkeypatch):
    monkeypatch.setitem(DRIVERS, "rowsfake", _RowsDriver())
    asyncio.run(connect.connect_new("s-dash2", "dash2", {"v": 1}, "rowsfake"))
    out = asyncio.run(run_dashboard_queries("s-dash2", {"ok": "SELECT 1", "broken": "fail"}))
    assert out == {"ok": False, "reason": "query", "message": "broken: bad sql"}


# req: dashboard, run, failed, no session
def test_run_queries_needs_a_connected_session():
    out = asyncio.run(run_dashboard_queries("s-dash-none", {"q": "SELECT 1"}))
    assert out["ok"] is False and out["reason"] == "no-session"


# --- With params: resolved and substituted here (docs/user_guide/dashboard_authoring.md#dashboard-parameters) ---


class _SeenDriver(_RowsDriver):
    def __init__(self):
        self.seen: list[str] = []

    async def run_query(self, c, sql, database, limit, offset, order_by):
        self.seen.append(sql)
        return await super().run_query(c, sql, database, limit, offset, order_by)


def _connected(monkeypatch, sid: str, driver=None):
    driver = driver or _SeenDriver()
    monkeypatch.setitem(DRIVERS, "rowsfake", driver)
    asyncio.run(connect.connect_new(sid, sid, {"v": 1}, "rowsfake"))
    return driver


# req: dashboard, run, columns
# req: dashboard, params, kinds, literal
def test_run_dashboard_resolves_then_substitutes(monkeypatch):
    driver = _connected(monkeypatch, "s-p1")
    params = [{"name": "pick", "options_query": "SELECT n"}]
    out = asyncio.run(run_dashboard("s-p1", {"q": "SELECT {pick}"}, params, {}))
    assert out["ok"] and set(out["results"]) == {"q"}
    assert out["params"] == [{"name": "pick", "kind": "value", "options": ["1", "2"], "value": "1"}]
    assert driver.seen == ["SELECT n", "SELECT '1'"]


# req: dashboard, params, options, offered
def test_run_dashboard_keeps_a_sent_value_the_options_offer(monkeypatch):
    driver = _connected(monkeypatch, "s-p1b")
    params = [{"name": "pick", "options_query": "SELECT n"}]
    out = asyncio.run(run_dashboard("s-p1b", {"q": "SELECT {pick}"}, params, {"pick": "2"}))
    assert out["params"][0]["value"] == "2" and driver.seen[-1] == "SELECT '2'"


# req: dashboard, params, default none, waits
def test_run_dashboard_holds_back_a_query_waiting_on_a_choice(monkeypatch):
    driver = _connected(monkeypatch, "s-p2")
    params = [{"name": "r", "options": ["eu"], "default": "none"}]
    out = asyncio.run(run_dashboard("s-p2", {"q": "SELECT {r}"}, params, {}))
    assert out["ok"] and out["results"] == {} and driver.seen == []


# req: dashboard, params, text, literal only
def test_run_dashboard_reports_a_bad_value(monkeypatch):
    _connected(monkeypatch, "s-p3")
    params = [{"name": "r", "kind": "text"}]
    out = asyncio.run(run_dashboard("s-p3", {"q": "SELECT {r:identifier}"}, params, {}))
    assert out == {"ok": False, "reason": "params", "message": "{r} is text: it cannot be an identifier"}


# req: dashboard, params, options, failed
def test_run_dashboard_reports_a_failing_options_query(monkeypatch):
    _connected(monkeypatch, "s-p4")
    out = asyncio.run(run_dashboard("s-p4", {"q": "SELECT 1"}, [{"name": "r", "options_query": "fail"}], {}))
    assert out == {"ok": False, "reason": "params", "message": "bad sql"}


# req: dashboard, run, failed, selectors
def test_a_failing_query_still_returns_the_selectors(monkeypatch):
    _connected(monkeypatch, "s-p5")
    out = asyncio.run(run_dashboard("s-p5", {"broken": "fail {r}"}, [{"name": "r", "options": ["eu"]}], {}))
    assert out["ok"] is False and out["reason"] == "query" and out["message"] == "broken: bad sql"
    assert out["params"] == [{"name": "r", "kind": "value", "options": ["eu"], "value": "eu"}]


def test_run_dashboard_reports_an_over_long_each_with_no_queries():
    many = [{"name": "n", "kind": "each", "options": list(range(101))}]
    out = asyncio.run(run_dashboard("s-p-many", {}, many, {}))
    assert out["ok"] is False and out["reason"] == "params" and "more than 100" in out["message"]


# req: dashboard, run, failed, no session
def test_run_dashboard_needs_a_connected_session():
    out = asyncio.run(run_dashboard("s-p-none", {"q": "SELECT 1"}, [], {}))
    assert out["ok"] is False and out["reason"] == "no-session"


def test_clean_values_keeps_strings_and_reads_numbers_and_booleans_as_text():
    values = {"a": "x", "b": 5, "c": None, "d": ["x"], 1: "y", "e": True}
    assert clean_values(values, []) == {"a": "x", "b": "5", "e": "true"}
    assert clean_values(None, []) == {} and clean_values(["a"], []) == {}


def test_clean_values_drops_text_that_cannot_be_sent_back():
    # A lone surrogate parses from JSON but cannot be encoded into the reply.
    assert clean_values({"a": "\ud800", "b": "ok"}, []) == {"b": "ok"}
    readonly = [{"name": "workspace.ro", "kind": "text", "readonly": True}]
    assert clean_values({"workspace.ro": "x", "b": "ok"}, readonly) == {"b": "ok"}  # only the store sets it


class _SlowDriver(_RowsDriver):
    """Counts the queries in flight; `fail` fails at once, the rest wait a tick."""

    def __init__(self):
        self.running = 0
        self.peak = 0
        self.finished: list[str] = []

    async def run_query(self, c, sql, database, limit, offset, order_by):
        if "fail" in sql:
            return Err("bad sql")
        self.running += 1
        self.peak = max(self.peak, self.running)
        try:
            await asyncio.sleep(0.02)
        finally:
            self.running -= 1
        self.finished.append(sql)
        return RowsResult(QueryRows([Column("n", "Int32")], [[1]]))


# req: dashboard, run, together
def test_queries_run_together_up_to_the_limit_and_keep_their_order(monkeypatch):
    driver = _connected(monkeypatch, "s-par1", _SlowDriver())
    names = [f"q{i}" for i in range(DASHBOARD_CONCURRENCY + 3)]
    r = asyncio.run(run_dashboard_queries("s-par1", {n: f"SELECT {n}" for n in names}))
    assert r["ok"] is True
    assert driver.peak == DASHBOARD_CONCURRENCY
    assert list(r["results"]) == names and list(r["meta"]) == names


# req: dashboard, run, failed, cancelled
def test_a_failing_query_stops_the_ones_still_running(monkeypatch):
    driver = _connected(monkeypatch, "s-par2", _SlowDriver())
    r = asyncio.run(run_dashboard_queries("s-par2", {"bad": "fail", "slow": "SELECT 1"}))
    assert r == {"ok": False, "reason": "query", "message": "bad: bad sql"}
    assert driver.finished == [] and driver.running == 0


# --- A query run once per value of an `each` param (docs/user_guide/dashboard_authoring.md) ---

EACH = [{"name": "region", "kind": "each", "options": ["eu", "us", "ap"]}]


class _RegionDriver(_RowsDriver):
    """One row per run, naming the value its SQL carries; `us` answers last."""

    async def run_query(self, c, sql, database, limit, offset, order_by):
        if "bad" in sql:
            return Err("bad sql")
        if "WHERE 0" in sql:
            return RowsResult(QueryRows([Column("region", "String")], []))
        if "us" in sql:
            await asyncio.sleep(0.01)
        cols = [Column("other" if "odd" in sql and "ap" in sql else "region", "String")]
        return RowsResult(QueryRows(cols, [[sql.split("'")[1]]] * (600 if "many" in sql else 1)))


def _each(monkeypatch, sid, queries, params=EACH):
    _connected(monkeypatch, sid, _RegionDriver())
    return asyncio.run(run_dashboard(sid, queries, params, {}))


# req: dashboard, each, stacked, order
def test_a_query_per_value_stacks_its_rows_in_the_lists_order(monkeypatch):
    out = _each(monkeypatch, "s-each", {"sales": "SELECT {region}", "one": "SELECT 'x'"})
    assert out["results"] == {"sales": {"region": ["eu", "us", "ap"]}, "one": {"region": ["x"]}}
    assert out["meta"]["sales"] == [{"name": "region", "type": "String"}]


# req: dashboard, each, failed, named
def test_a_failing_value_is_named(monkeypatch):
    out = _each(
        monkeypatch,
        "s-each-bad",
        {"sales": "SELECT {region}"},
        [{"name": "region", "kind": "each", "options": ["eu", "bad"]}],
    )
    assert (out["ok"], out["message"]) == (False, "sales[bad]: bad sql")


# req: dashboard, each, columns, checked
def test_values_must_return_the_same_columns(monkeypatch):
    out = _each(monkeypatch, "s-each-cols", {"sales": "SELECT {region} -- odd"})
    assert (out["ok"], out["message"]) == (False, "sales: columns differ between values")


# req: dashboard, each, empty, reply
def test_no_values_is_an_empty_result(monkeypatch):
    out = _each(
        monkeypatch,
        "s-each-none",
        {"sales": "SELECT {region}"},
        [{"name": "region", "kind": "each", "options_query": "SELECT 'none' WHERE 0"}],
    )
    assert (out["results"], out["meta"]) == ({"sales": {}}, {"sales": []})


# req: dashboard, each, cap, rows
def test_the_stacked_rows_keep_the_first_of_the_cap(monkeypatch):
    out = _each(monkeypatch, "s-each-cap", {"sales": "SELECT {region} -- many"})
    assert out["results"]["sales"] == {"region": ["eu"] * 600 + ["us"] * 400}


# req: dashboard, each, no widget, refused
def test_a_widget_cannot_page_a_query_run_per_value():
    sql, why = ready_sql("SELECT {region}", EACH, {}, PG)
    assert (sql, why) == (None, "a widget cannot page a query run per value")


def test_a_query_named_like_a_runs_label_is_its_own(monkeypatch):
    out = _each(monkeypatch, "s-each-name", {"sales": "SELECT {region}", "sales[eu]": "SELECT 'x'"})
    assert out["results"] == {"sales": {"region": ["eu", "us", "ap"]}, "sales[eu]": {"region": ["x"]}}


# req: dashboard, each, cap, rows
def test_values_past_a_full_cap_are_not_waited_for(monkeypatch):
    # `ap` would fail on its columns; the cap is full before it is read.
    out = _each(
        monkeypatch,
        "s-each-full",
        {"sales": "SELECT {region} -- many odd"},
    )
    assert out["ok"] and len(out["results"]["sales"]["region"]) == 1000


# --- A query entry naming its connection (federated): each runs on its own target ---


class _BacktickDriver(_SeenDriver):
    ident_quote = "`"
    backslash_escapes = True
    doubles_quotes = True
    string_quote = "'"


def _target(driver, config, database):
    return Target(driver, config, database)  # an untyped fake driver, as DRIVERS holds them


def _targets():
    here, there = _SeenDriver(), _BacktickDriver()
    looked: list[tuple[str, str | None]] = []

    async def lookup(name, database):
        looked.append((name, database))
        if name == "warehouse":
            return _target(there, {"v": 2}, database or "reporting")
        if name == "analytics":
            return _target(here, {"v": 1}, "main")
        return LookupError_("unknown", f'unknown connection "{name}"')

    return here, there, looked, lookup


# req: dashboard, status, connections, reply
def test_each_entry_runs_on_its_own_connection():
    here, there, looked, lookup = _targets()
    q = {
        "sales": {"connection": "analytics", "query": "SELECT 1"},
        "orders": {"connection": "warehouse", "query": "SELECT 2"},
    }
    out = asyncio.run(run_dashboard_on(None, lookup, q, [], {}))
    assert out["ok"] and set(out["results"]) == {"sales", "orders"}
    assert here.seen == ["SELECT 1"] and there.seen == ["SELECT 2"]
    assert [(c["name"], c["status"], c["queries"]) for c in out["connections"]] == [
        ("analytics", "ok", ["sales"]),
        ("warehouse", "ok", ["orders"]),
    ]
    assert [c["database"] for c in out["connections"]] == ["main", "reporting"]


# req: dashboard, search, own error, connection
def test_a_run_never_looks_up_a_search_params_connection():
    here, _, looked, lookup = _targets()
    q = {"sales": {"connection": "analytics", "query": "SELECT 1"}}
    sql = "SELECT id FROM t WHERE name LIKE {search_text}"
    params = [{"name": "record", "search": True, "connection": "gone", "options_query": sql}]
    out = asyncio.run(run_dashboard_on(None, lookup, q, params, {}))
    assert out["ok"] and here.seen == ["SELECT 1"]
    assert looked == [("analytics", None)]


# req: dashboard, federated, lookup, once
def test_a_connection_is_looked_up_once_per_run():
    _, there, looked, lookup = _targets()
    q = {n: {"connection": "warehouse", "query": f"SELECT {i}"} for i, n in enumerate("abc")}
    asyncio.run(run_dashboard_on(None, lookup, q, [], {}))
    assert looked == [("warehouse", None)] and len(there.seen) == 3


# req: dashboard, federated, lookup, name
def test_an_unknown_connection_fails_its_query_by_name():
    *_, lookup = _targets()
    q = {
        "sales": {"connection": "analytics", "query": "SELECT 1"},
        "orders": {"connection": "nope", "query": "SELECT 2"},
    }
    out = asyncio.run(run_dashboard_on(None, lookup, q, [], {}))
    assert (out["ok"], out["reason"], out["message"]) == (False, "query", 'orders: unknown connection "nope"')
    assert {c["name"]: c["status"] for c in out["connections"]} == {"analytics": "ok", "nope": "unknown"}
    assert out["connections"][1]["message"] == 'unknown connection "nope"' and out["params"] == []


# req: dashboard, status, connections, own failure
def test_a_failing_query_fails_its_connection_only():
    *_, lookup = _targets()
    q = {
        "sales": {"connection": "analytics", "query": "SELECT 1"},
        "orders": {"connection": "warehouse", "query": "fail"},
    }
    out = asyncio.run(run_dashboard_on(None, lookup, q, [], {}))
    assert (out["ok"], out["message"]) == (False, "orders: bad sql")
    assert [(c["status"], c.get("message")) for c in out["connections"]] == [
        ("ok", None),
        ("failed", "orders: bad sql"),
    ]


# req: dashboard, params, kinds, dialect
def test_a_value_is_quoted_for_the_connection_its_query_runs_on():
    here, there, _, lookup = _targets()
    params = [{"name": "col", "kind": "identifier", "options": ["city"]}, {"name": "who", "options": ["a\\b"]}]
    sql = "SELECT {col} WHERE u = {who}"
    q = {"sales": {"connection": "analytics", "query": sql}, "orders": {"connection": "warehouse", "query": sql}}
    asyncio.run(run_dashboard_on(None, lookup, q, params, {}))
    assert here.seen == ["SELECT \"city\" WHERE u = 'a\\b'"]
    assert there.seen == ["SELECT `city` WHERE u = 'a\\\\b'"]


# req: dashboard, federated, param, own connection
def test_options_query_runs_on_the_params_connection():
    here, there, _, lookup = _targets()
    params = [{"name": "r", "options_query": "SELECT r", "connection": "warehouse"}]
    q = {"sales": {"connection": "analytics", "query": "SELECT {r}"}}
    out = asyncio.run(run_dashboard_on(None, lookup, q, params, {}))
    assert there.seen == ["SELECT r"] and len(here.seen) == 1
    assert [(c["name"], c["queries"]) for c in out["connections"]] == [("analytics", ["sales"]), ("warehouse", [])]


# req: dashboard, federated, param, own connection
def test_an_unknown_connection_on_a_param_is_a_params_error():
    *_, lookup = _targets()
    params = [{"name": "r", "options_query": "SELECT r", "connection": "nope"}]
    out = asyncio.run(run_dashboard_on(None, lookup, {}, params, {}))
    assert (out["ok"], out["reason"], out["message"]) == (False, "params", 'r: unknown connection "nope"')
    assert [c["status"] for c in out["connections"]] == ["unknown"]


# req: dashboard, status, connections, own failure
def test_a_failing_options_query_fails_its_params_connection():
    *_, lookup = _targets()
    params = [{"name": "r", "options_query": "fail", "connection": "warehouse"}]
    q = {"sales": {"connection": "analytics", "query": "SELECT {r}"}}
    out = asyncio.run(run_dashboard_on(None, lookup, q, params, {}))
    assert (out["ok"], out["reason"]) == (False, "params")
    assert [(c["name"], c["status"], c.get("message")) for c in out["connections"]] == [
        ("analytics", "ok", None),
        ("warehouse", "failed", out["message"]),
    ]


def test_a_query_per_value_fans_out_on_its_own_connection():
    here, there, _, lookup = _targets()
    params = [{"name": "region", "kind": "each", "options": ["eu", "us"]}]
    q = {"orders": {"connection": "warehouse", "query": "SELECT {region}"}}
    asyncio.run(run_dashboard_on(None, lookup, q, params, {}))
    assert there.seen == ["SELECT 'eu'", "SELECT 'us'"] and here.seen == []


def test_an_unfederated_run_is_unchanged():
    here = _SeenDriver()
    out = asyncio.run(run_dashboard_on(_target(here, {"v": 1}, "main"), None, {"sales": "SELECT 1"}, [], {}))
    assert out["ok"] and here.seen == ["SELECT 1"] and "connections" not in out


# --- In the app: named connections looked up on the session (docs/specs/dashboard.md) ---


class _WarehouseDriver(_SeenDriver):
    type = "whfake"

    def __init__(self, requires_database=False):
        super().__init__()
        self.requires_database = requires_database
        self.databases: list[str | None] = []
        self.timeouts: list[int] = []

    async def list_databases(self, c, limit=1000, current=None):
        return DatabasesResult(["today", "yesterday"])

    async def run_query(self, c, sql, database, limit, offset, order_by):
        self.databases.append(database)
        self.timeouts.append(query_timeout.get())
        return await super().run_query(c, sql, database, limit, offset, order_by)


@pytest.fixture(autouse=True)
def _drop_warehouse():
    """No `warehouse` row of a fake driver type is left for later modules."""
    yield
    asyncio.run(connect.delete_connection("", "warehouse", ""))


def _warehouse(monkeypatch, owner="s-wh-owner", requires_database=False):
    """`warehouse`, a second driver type, saved from session `owner`."""
    asyncio.run(connect.delete_connection(owner, "warehouse", ""))
    wh = _WarehouseDriver(requires_database)
    monkeypatch.setitem(DRIVERS, "whfake", wh)
    assert asyncio.run(connect.connect_new(owner, "warehouse", {"v": 2}, "whfake"))["ok"]
    return wh


ORDERS = {"orders": {"connection": "warehouse", "query": "SELECT 2"}}


# req: dashboard, federated, lookup, name
def test_a_named_saved_connection_runs_from_any_session(monkeypatch):
    main = _connected(monkeypatch, "s-a")
    wh = _warehouse(monkeypatch)
    out = asyncio.run(run_dashboard("s-a", ORDERS, [], {}))
    assert out["ok"] and wh.seen == ["SELECT 2"] and main.seen == []
    assert [(c["name"], c["status"]) for c in out["connections"]] == [("warehouse", "ok")]
    assert asyncio.run(run_dashboard_queries("s-a", ORDERS))["ok"]


# req: dashboard, federated, no session, locked
def test_all_named_queries_need_no_session(monkeypatch):
    _warehouse(monkeypatch)
    out = asyncio.run(run_dashboard("s-never-connected", ORDERS, [], {}))
    assert out["ok"] is True
    assert asyncio.run(run_dashboard_queries("s-never-connected", ORDERS))["ok"] is True


# req: dashboard, federated, no session, locked
# req: dashboard, federated, lookup, locked
def test_a_federated_dashboard_runs_on_a_locked_session(monkeypatch):
    _connected(monkeypatch, "s-locked-own")
    assert asyncio.run(connect.lock_connection("s-locked-own", "s-locked-own", "open sesame"))["ok"]
    _warehouse(monkeypatch)
    assert asyncio.run(run_dashboard("s-locked-own", {"q": "SELECT 1"}, [], {}))["reason"] == "locked"
    assert asyncio.run(run_dashboard("s-locked-own", ORDERS, [], {}))["ok"]


# req: dashboard, federated, mixed, body
def test_a_mixed_dashboard_is_refused(monkeypatch):
    main = _connected(monkeypatch, "s-mixed")
    wh = _warehouse(monkeypatch)
    mixed = {**ORDERS, "sales": "SELECT 1"}
    for out in (
        asyncio.run(run_dashboard("s-mixed", mixed, [], {})),
        asyncio.run(run_dashboard_queries("s-mixed", mixed)),
    ):
        assert out == {"ok": False, "reason": "query", "message": MIXED}
    assert main.seen == [] and wh.seen == []


# req: dashboard, federated, database, session
def test_naming_the_sessions_own_connection_uses_its_selected_database(monkeypatch):
    wh = _warehouse(monkeypatch, owner="s-own-db")
    assert asyncio.run(connect.select_database("s-own-db", "today"))["ok"]
    asyncio.run(connect._save_selected_database("warehouse", "yesterday"))
    assert asyncio.run(run_dashboard("s-own-db", ORDERS, [], {}))["ok"]
    assert asyncio.run(run_dashboard("s-other-db", ORDERS, [], {}))["ok"]
    assert wh.databases == ["today", "yesterday"]


# req: dashboard, federated, database, entry
def test_the_entrys_database_wins(monkeypatch):
    wh = _warehouse(monkeypatch, owner="s-entry-db")
    assert asyncio.run(connect.select_database("s-entry-db", "today"))["ok"]
    q = {"orders": {"connection": "warehouse", "query": "SELECT 2", "database": "archive"}}
    out = asyncio.run(run_dashboard("s-entry-db", q, [], {}))
    assert out["ok"] and wh.databases == ["archive"] and out["connections"][0]["database"] == "archive"


# req: dashboard, federated, database, none
def test_a_connection_that_needs_a_database_and_has_none(monkeypatch):
    _warehouse(monkeypatch, requires_database=True)
    out = asyncio.run(run_dashboard("s-no-db", ORDERS, [], {}))
    assert (out["ok"], out["reason"], out["message"]) == (False, "query", 'orders: no database selected on "warehouse"')
    assert out["connections"][0]["status"] == "failed"


class _PinnedDriver(_WarehouseDriver):
    """Its config pins a database, as a Postgres one with `database` set does."""

    def config_to_dict(self, c):
        return vars(c)

    def config_from_dict(self, d):
        return SimpleNamespace(**d)


# req: dashboard, federated, database, pinned
def test_a_connection_whose_config_pins_a_database_runs_on_it(monkeypatch):
    wh = _PinnedDriver(requires_database=True)
    monkeypatch.setitem(DRIVERS, "whfake", wh)
    pinned = SimpleNamespace(database="reporting")
    assert asyncio.run(connect.connect_new("s-pin-owner", "warehouse", pinned, "whfake"))["ok"]
    assert asyncio.run(run_dashboard("s-pin-other", ORDERS, [], {}))["ok"]
    assert wh.databases == ["reporting"]


# req: dashboard, federated, timeout
def test_a_query_with_its_own_database_runs_under_the_sessions_timeout(monkeypatch):
    wh = _warehouse(monkeypatch)
    sid = asyncio.run(sessions.create_session()).id
    asyncio.run(sessions.patch_session(sid, ui={"app": {"queryTimeout": 45}}))
    q = {"orders": {"connection": "warehouse", "query": "SELECT 2", "database": "archive"}}
    assert asyncio.run(run_dashboard(sid, q, [], {}))["ok"]
    assert wh.timeouts == [45]


def _ws_param(name: str) -> list[dict[str, str]]:
    return [{"name": f"workspace.{name}", "kind": "text", "default": "a,b"}]


def _ws_value(sid: str, name: str, sent: str | None = None, store: bool = False) -> str:
    values = {} if sent is None else {f"workspace.{name}": sent}
    out = asyncio.run(run_dashboard(sid, {}, _ws_param(name), values, store=store))
    return out["params"][0]["value"]


# req: dashboard, workspace value, run
# req: dashboard, workspace value, stores
def test_a_workspace_param_reads_the_stored_value_and_only_a_storing_run_writes():
    one = asyncio.run(sessions.create_session()).id
    two = asyncio.run(sessions.create_session()).id
    assert _ws_value(one, "rw") == "a,b"  # nothing stored: the default, which is not written
    assert _ws_value(one, "rw", "draft") == "draft"  # used, but this run does not store
    assert _ws_value(two, "rw") == "a,b"
    assert _ws_value(one, "rw", "x" * 20_000, store=True) == "x" * 10_000
    assert _ws_value(two, "rw") == "x" * 10_000  # the capped text, for every session there
    assert _ws_value(two, "rw", "", store=True) == ""  # clearing is an edit
    assert _ws_value(one, "rw") == ""


# req: dashboard, workspace value, read only, run
def test_a_readonly_workspace_param_ignores_a_carried_value():
    sid = asyncio.run(sessions.create_session()).id
    params = [{"name": "workspace.ro", "kind": "text", "default": "a,b", "readonly": True}]

    def run(values: dict[str, str], store: bool) -> str:
        return asyncio.run(run_dashboard(sid, {}, params, clean_values(values, params), store=store))["params"][0][
            "value"
        ]

    assert run({"workspace.ro": "typed"}, True) == "a,b"  # neither used nor stored
    workspace = asyncio.run(sessions.workspace_of(sid))
    assert workspace is not None
    asyncio.run(workspaces.store_value(workspace, "ro", "pushed"))
    assert run({"workspace.ro": "typed"}, True) == "pushed"
    assert run({}, False) == "pushed"


# req: dashboard, workspace value, own workspace
def test_a_workspace_value_stays_in_its_workspace():
    here = asyncio.run(sessions.create_session()).id
    there = asyncio.run(sessions.create_session()).id
    asyncio.run(workspaces.create_workspace("wsv-there"))
    asyncio.run(sessions.patch_session(there, workspace="wsv-there"))
    assert _ws_value(here, "scoped", "mine", store=True) == "mine"
    assert _ws_value(there, "scoped") == "a,b"


# req: dashboard, workspace value, run
def test_a_query_reads_the_stored_workspace_value(monkeypatch):
    sid = asyncio.run(sessions.create_session()).id
    driver = _connected(monkeypatch, sid)
    _ws_value(sid, "inq", "eu", store=True)
    out = asyncio.run(run_dashboard(sid, {"q": "SELECT {workspace.inq}"}, _ws_param("inq"), {}))
    assert out["ok"] and driver.seen[-1] == "SELECT 'eu'"


# --- on_error: report and when (docs/specs/dashboard.md, isolated-failure, skip-when-order) ---


class _DownDriver(_SeenDriver):
    async def run_query(self, c, sql, database, limit, offset, order_by):
        self.seen.append(sql)
        return Err("connection refused")


def _isolating():
    """analytics works; down refuses connections; locked and nope fail their lookup."""
    here, down = _SeenDriver(), _DownDriver()
    looked: list[str] = []

    async def lookup(name, database):
        looked.append(name)
        if name == "analytics":
            return _target(here, {"v": 1}, "main")
        if name == "down":
            return _target(down, {"v": 3}, "main")
        if name == "locked":
            return LookupError_("locked", f'connection "{name}" is locked')
        return LookupError_("unknown", f'unknown connection "{name}"')

    return here, looked, lookup


def _two(bad: str, report: bool) -> dict:
    extra = {"on_error": "report"} if report else {}
    return {
        "sales": {"connection": "analytics", "query": "SELECT 1", **extra},
        "orders": {"connection": bad, "query": "SELECT 2", **extra},
    }


# req: dashboard, status, report, reply
# req: dashboard, status, queries, reply
# req: dashboard, status, queries, failed run
# req: dashboard, run, failed, whole
@pytest.mark.parametrize("bad, status", [("nope", "unknown"), ("locked", "locked"), ("down", "failed")])
def test_one_bad_connection_fails_the_run_unless_its_query_reports(bad, status):
    *_, lookup = _isolating()
    out = asyncio.run(run_dashboard_on(None, lookup, _two(bad, True), [], {}))
    assert out["ok"] and set(out["results"]) == {"sales"} and "orders" not in out["meta"]
    assert out["query_status"]["sales"] == {"status": "ok"}
    assert out["query_status"]["orders"]["status"] == "failed"
    assert {c["name"]: c["status"] for c in out["connections"]}[bad] == status
    out = asyncio.run(run_dashboard_on(None, lookup, _two(bad, False), [], {}))
    assert (out["ok"], out["reason"]) == (False, "query") and out["message"].startswith("orders: ")
    assert out["query_status"] == {"orders": {"status": "failed", "message": out["message"]}}


# req: dashboard, status, report, sibling
def test_a_failing_query_leaves_its_sibling_on_the_same_connection():
    here, _, lookup = _isolating()
    q = {
        "good": {"connection": "analytics", "query": "SELECT 1", "on_error": "report"},
        "bad": {"connection": "analytics", "query": "fail", "on_error": "report"},
    }
    out = asyncio.run(run_dashboard_on(None, lookup, q, [], {}))
    assert out["ok"] and set(out["results"]) == {"good"}
    assert out["query_status"]["bad"] == {"status": "failed", "message": "bad: bad sql"}
    assert [(c["status"], c["message"]) for c in out["connections"]] == [("failed", "bad: bad sql")]


# req: dashboard, status, report, plain entry
def test_an_entry_without_report_on_the_same_connection_still_fails_the_run():
    *_, lookup = _isolating()
    q = {
        "sales": {"connection": "nope", "query": "SELECT 1", "on_error": "report"},
        "orders": {"connection": "nope", "query": "SELECT 2"},
    }
    out = asyncio.run(run_dashboard_on(None, lookup, q, [], {}))
    assert (out["ok"], out["message"]) == (False, 'orders: unknown connection "nope"')


# req: dashboard, status, report, all failed, reply
def test_when_every_query_fails_the_run_fails():
    *_, lookup = _isolating()
    q = {
        "a": {"connection": "nope", "query": "SELECT 1", "on_error": "report"},
        "b": {"connection": "down", "query": "SELECT 2", "on_error": "report"},
    }
    out = asyncio.run(run_dashboard_on(None, lookup, q, [], {}))
    assert (out["ok"], out["reason"], out["message"]) == (False, "query", 'a: unknown connection "nope"')
    assert set(out["query_status"]) == {"a", "b"}


TENANTS = [{"name": "tenants", "kind": "text", "default": "analytics"}]


def _when(name: str) -> dict:
    return {"param": "tenants", "has_line": name}


# req: dashboard, skip, safe, order
def test_a_skipped_query_is_never_looked_up():
    here, looked, lookup = _isolating()
    q = {
        "sales": {"connection": "analytics", "query": "SELECT 1", "when": _when("analytics")},
        "orders": {"connection": "nope", "query": "SELECT 2", "when": _when("nope")},
    }
    out = asyncio.run(run_dashboard_on(None, lookup, q, TENANTS, {}))
    assert out["ok"] and set(out["results"]) == {"sales"}
    assert looked == ["analytics"] and here.seen == ["SELECT 1"]
    assert out["query_status"]["orders"] == {"status": "skipped"}
    assert [(c["name"], c["status"]) for c in out["connections"]] == [("analytics", "ok"), ("nope", "skipped")]
    out = asyncio.run(run_dashboard_on(None, lookup, q, TENANTS, {"tenants": ""}))
    assert out["ok"] and out["results"] == {} and looked == ["analytics"]
