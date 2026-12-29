"""Connections read from `QV_CONNECTION_<n>_<FIELD>` variables: grouping,
validation, and the faults that stop startup (docs/specs/connect.md,
"Environment connections")."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any, TypeVar

import pytest

from queryview import connect, sessions
from queryview.connect import AGENT_CONNS
from queryview.drivers.clickhouse import ChConfig
from queryview.drivers.duckdb import DuckConfig
from queryview.env_connections import EnvConnectionError, read, register
from queryview.mcp_server import list_connections, remove_connection

T = TypeVar("T")

CH = {
    "QV_CONNECTION_0_NAME": "env_warehouse",
    "QV_CONNECTION_0_TYPE": "clickhouse",
    "QV_CONNECTION_0_HOST": "db.example.internal",
    "QV_CONNECTION_0_PORT": "8443",
    "QV_CONNECTION_0_PASSWORD": "s3cret",
}


def _at(index: int, name: str) -> dict[str, str]:
    """CH's variables renumbered to `index` and renamed."""
    moved = {k.replace("_0_", f"_{index}_"): v for k, v in CH.items()}
    return {**moved, f"QV_CONNECTION_{index}_NAME": name}


def _without(*fields: str) -> dict[str, str]:
    return {k: v for k, v in CH.items() if k.removeprefix("QV_CONNECTION_0_") not in fields}


# req: connect, env, variables, grouped
def test_reads_one_connection():
    [c] = read({**CH, "PATH": "/bin"})
    assert (c.index, c.name, c.type) == (0, "env_warehouse", "clickhouse")
    assert (c.config.host, c.config.port, c.config.password) == ("db.example.internal", 8443, "s3cret")


# req: connect, env, variables, grouped
def test_gaps_and_order():
    found = read({**_at(7, "late"), **_at(2, "early")})
    assert [(c.index, c.name) for c in found] == [(2, "early"), (7, "late")]


# req: connect, env, variables, read only
@pytest.mark.parametrize(("text", "value"), [("true", True), ("false", False)])
def test_read_only_true_false(text, value):
    [c] = read({**CH, "QV_CONNECTION_0_READ_ONLY": text})
    assert c.config.read_only is value


FORM = "expected QV_CONNECTION_<number>_<FIELD>"


# req: connect, env, invalid, named
@pytest.mark.parametrize(
    ("environ", "message"),
    [
        (_without("NAME"), "QV_CONNECTION_0_NAME is required"),
        ({**CH, "QV_CONNECTION_0_NAME": "  "}, "QV_CONNECTION_0_NAME is required"),
        (_without("TYPE"), "QV_CONNECTION_0_TYPE is required"),
        ({**CH, "QV_CONNECTION_0_TYPE": "oracle"}, "QV_CONNECTION_0_TYPE: unknown connection type"),
        (_without("HOST"), "QV_CONNECTION_0: host required"),
        ({**CH, "QV_CONNECTION_0_COLOR": "red"}, "QV_CONNECTION_0_COLOR: unknown field"),
        ({**CH, "QV_CONNECTION_0_READ_ONLY": "yes"}, "QV_CONNECTION_0_READ_ONLY must be true or false"),
        ({**CH, **_at(1, "env_warehouse")}, "QV_CONNECTION_1_NAME: same name as QV_CONNECTION_0_NAME"),
        ({"QV_CONNECTION_NAME": "x"}, f"QV_CONNECTION_NAME: {FORM}"),
        ({"QV_CONNECTION_0": "x"}, f"QV_CONNECTION_0: {FORM}"),
        ({"QV_CONNECTION_0_host": "x"}, f"QV_CONNECTION_0_host: {FORM}"),
        ({**CH, "QV_CONNECTION_00_NAME": "x"}, f"QV_CONNECTION_00_NAME: {FORM}"),
        ({f"QV_CONNECTION_{'9' * 5000}_NAME": "x"}, f"QV_CONNECTION_{'9' * 5000}_NAME: {FORM}"),
    ],
)
def test_fault_names_the_variable_never_a_value(environ, message):
    with pytest.raises(EnvConnectionError) as e:
        read(environ)
    assert str(e.value) == message
    assert "s3cret" not in str(e.value)


# --- Served from memory ---------------------------------------------------

REFUSED = '"env_warehouse" comes from environment variables; unset them and restart to remove it'


def _run(coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


def _forget() -> None:
    # the suite shares one store, and other files save a "warehouse": this file's name is its own
    connect._session_conns.get(AGENT_CONNS, {}).pop("env_warehouse", None)
    connect.env_skipped.clear()


@pytest.fixture
def sid():
    """A session on a server that registered CH; nothing of it outlives the test."""
    _forget()
    _run(register(CH))
    yield _run(sessions.create_session()).id
    _forget()


def _cards(sid: str) -> list[dict[str, Any]]:
    return [c for c in _run(connect.list_connections_for(sid)) if c["name"] == "env_warehouse"]


# req: connect, env, unconnected
# req: connect, env, shared, memory
def test_registered_without_connecting(sid):
    [c] = _cards(sid)  # db.example.internal answers nobody
    assert (c["scope"], c["created_by"], c["locked"]) == ("session", "env", False)
    assert "env_warehouse" not in _run(connect.list_connection_names())


# req: connect, env, shared, memory
def test_the_agent_lists_it(sid):
    listed = _run(list_connections(sid))["connections"]
    assert [c["created_by"] for c in listed if c["name"] == "env_warehouse"] == ["env"]


# req: connect, env, card, refused
def test_cannot_be_deleted(sid):
    assert _run(connect.delete_connection(sid, "env_warehouse", "")) == {"ok": False, "message": REFUSED}
    assert len(_cards(sid)) == 1


# req: connect, env, card, refused
def test_agent_cannot_remove(sid):
    assert _run(remove_connection("env_warehouse")) == {"ok": False, "message": REFUSED}
    assert len(_cards(sid)) == 1


# req: connect, env, card, refused
def test_cannot_be_saved(sid):
    assert _run(connect.save_session_connection(sid, "env_warehouse")) == {"ok": False, "message": REFUSED}
    assert "env_warehouse" not in _run(connect.list_connection_names())


# req: connect, env, card, refused
def test_cannot_be_locked(sid):
    assert not _run(connect.lock_connection(sid, "env_warehouse", "passphrase"))["ok"]
    assert _cards(sid)[0]["locked"] is False


# req: connect, env, card, refused
def test_form_connect_under_its_name_refused(sid, tmp_path):
    r = _run(connect.connect_new(sid, "env_warehouse", DuckConfig(str(tmp_path / "w.duckdb")), "duckdb", new=True))
    assert not r["ok"]
    assert "env_warehouse" not in _run(connect.list_connection_names())


# req: connect, env, shared, hooks
def test_a_hook_resolves_it_like_a_saved_one():
    _forget()
    environ = {**CH, "QV_CONNECTION_0_DATABASE": "sales_reporting"}
    _run(register(environ))
    try:
        target = _run(connect.saved_target("env_warehouse", None))
        assert target == ("clickhouse", read(environ)[0].config, "sales_reporting")
    finally:
        _forget()


# req: connect, env, clash, skipped
def test_saved_namesake_wins(caplog):
    _forget()
    _run(connect._save_active_connection("env_warehouse", ChConfig("h", 8123, "u", "p"), "clickhouse"))
    try:
        _run(register(CH))
        [c] = _cards(_run(sessions.create_session()).id)
        assert (c["scope"], c["env_skipped"]) == ("saved", "QV_CONNECTION_0_NAME")
        assert "QV_CONNECTION_0_NAME" in caplog.text and "s3cret" not in caplog.text
    finally:
        _forget()
        _run(connect.delete_connection("", "env_warehouse", ""))
