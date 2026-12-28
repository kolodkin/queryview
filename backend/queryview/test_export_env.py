"""`queryview export-env` writes the saved, unlocked connections as the
variables the server reads (docs/specs/connect.md, "Environment connections")."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Coroutine
from typing import Any, TypeVar

import pytest
from dotenv import dotenv_values

from queryview import connect, export_env, sessions
from queryview.connect import _db_path, _save_active_connection
from queryview.drivers.clickhouse import ChConfig
from queryview.env_connections import read

T = TypeVar("T")
NASTY = "p'a\"s\\s #$= w\nord"
MINE = ("warehouse", "vault", "broken", "expands")


def _run(coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


def _sql(statement: str, *args: str) -> None:
    con = sqlite3.connect(_db_path())
    try:
        con.execute(statement, args)
        con.commit()
    finally:
        con.close()


def _save(name: str, password: str = "s3cret") -> None:
    _run(
        _save_active_connection(
            name, ChConfig("db.example.internal", 8443, "reader", password, read_only=True), "clickhouse"
        )
    )


@pytest.fixture(autouse=True)
def only_mine():
    """The suite shares one store: these tests' rows go when each ends."""
    yield
    _run(connect._ensure_schema())  # a worker's first test may have saved nothing
    for name in MINE:
        _sql("DELETE FROM connections WHERE name = ?", name)


def _exported(path) -> dict[str, Any]:
    """The file's connections by name, read the way the server reads its `.env`."""
    return {c.name: c for c in read({k: v or "" for k, v in dotenv_values(path).items()})}


# req: connect, env, export, lines
def test_round_trip(tmp_path):
    _save("warehouse", NASTY)
    path = tmp_path / "c.env"
    assert export_env.main([str(path)]) == 0
    c = _exported(path)["warehouse"]
    assert (c.type, c.config.host, c.config.port) == ("clickhouse", "db.example.internal", 8443)
    assert (c.config.password, c.config.read_only) == (NASTY, True)


# req: connect, env, export, mode
def test_file_is_owner_only(tmp_path):
    _save("warehouse")
    path = tmp_path / "c.env"
    export_env.main([str(path)])
    assert path.stat().st_mode & 0o777 == 0o600


# req: connect, env, export, existing
def test_existing_file_refused(tmp_path, capsys):
    _save("warehouse")
    path = tmp_path / "c.env"
    path.write_text("KEEP=1\n")
    assert export_env.main([str(path)]) == 1
    assert path.read_text() == "KEEP=1\n"
    assert f"{path} already exists" in capsys.readouterr().err


# req: connect, env, export, existing
def test_a_path_that_cannot_be_created_is_a_message(tmp_path, capsys):
    _save("warehouse")
    path = tmp_path / "missing" / "c.env"
    assert export_env.main([str(path)]) == 1
    assert capsys.readouterr().err.strip() == f"cannot write {path}: No such file or directory"


# req: connect, env, export, locked
def test_locked_left_out(tmp_path, capsys):
    _save("warehouse")
    _save("vault")
    assert _run(connect.lock_connection(_run(sessions.create_session()).id, "vault", "passphrase"))["ok"]
    path = tmp_path / "c.env"
    assert export_env.main([str(path)]) == 0
    assert "vault" not in path.read_text() and "warehouse" in _exported(path)
    assert "Skipped locked: vault" in capsys.readouterr().out


# req: connect, env, export, unreadable
def test_unreadable_skipped(tmp_path, capsys):
    _save("warehouse")
    _save("broken")
    _sql("UPDATE connections SET config = 'AAAA' WHERE name = ?", "broken")
    path = tmp_path / "c.env"
    assert export_env.main([str(path)]) == 0
    assert "broken" not in path.read_text() and "warehouse" in _exported(path)
    assert "Skipped unreadable: broken" in capsys.readouterr().out


# req: connect, env, export, changed
@pytest.mark.parametrize("password", ["pre${HOME}post", "line\rreturn"])
def test_a_value_dotenv_would_change_is_skipped(tmp_path, capsys, password):
    _save("warehouse")
    _save("expands", password)
    path = tmp_path / "c.env"
    assert export_env.main([str(path)]) == 0
    assert "expands" not in path.read_text() and "warehouse" in _exported(path)
    assert "Skipped (a .env file would change a value): expands" in capsys.readouterr().out


# req: connect, env, export, report
def test_says_what_it_wrote(tmp_path, capsys):
    _save("warehouse")
    path = tmp_path / "c.env"
    export_env.main([str(path)])
    out = capsys.readouterr().out
    assert f"to {path}. Passwords are in plain text." in out
    assert "The saved copies remain: delete them on the Connect page" in out
    assert "Use it as the .env in the server's working folder; it is not a Docker or shell env file." in out


# req: connect, env, export, picked database
def test_names_a_connection_whose_picked_database_is_not_kept(tmp_path, capsys):
    _save("warehouse")
    _sql("UPDATE connections SET database = 'sales_reporting' WHERE name = ?", "warehouse")
    path = tmp_path / "c.env"
    assert export_env.main([str(path)]) == 0
    assert _exported(path)["warehouse"].config.database == ""
    assert "The picked database is not exported (set DATABASE where a hook or dashboard needs it): warehouse" in (
        capsys.readouterr().out
    )


# req: connect, env, export, nothing
def test_nothing_to_export(tmp_path, capsys, monkeypatch):
    async def none():
        return [], [], []

    monkeypatch.setattr(connect, "exportable_connections", none)
    path = tmp_path / "c.env"
    assert export_env.main([str(path)]) == 0
    assert not path.exists()
    assert "No saved connections to export" in capsys.readouterr().out
