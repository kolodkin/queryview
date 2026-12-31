"""The connection store round-trips a driver config through the encrypted JSON
blob, keyed by type, and never persists secrets in plaintext."""

from __future__ import annotations

import asyncio
import base64
import os
import sqlite3

from queryview import connect, sessions
from queryview.connect import _connection_by_name, _db_path, _save_active_connection, open_saved
from queryview.drivers.clickhouse import ChConfig
from queryview.drivers.duckdb import DuckConfig


def _run(coro):
    return asyncio.run(coro)


# req: storage, encryption, config
def test_save_then_load_round_trips_config_and_type():
    cfg = ChConfig("h", 8123, "u", "s3cret")
    _run(_save_active_connection("ch1", cfg, "clickhouse"))
    stored = _run(_connection_by_name("ch1"))
    assert stored is not None
    assert stored.type == "clickhouse"
    assert stored.config == cfg


# req: storage, encryption, config
def test_password_is_not_stored_in_plaintext():
    _run(_save_active_connection("ch2", ChConfig("h", 8123, "u", "TOPSECRET"), "clickhouse"))
    con = sqlite3.connect(_db_path())
    try:
        blob = con.execute("SELECT config FROM connections WHERE name='ch2'").fetchone()[0]
    finally:
        con.close()
    assert "TOPSECRET" not in blob


# req: storage, encryption, key, env
def test_the_key_comes_from_the_environment_when_set(monkeypatch):
    raw = os.urandom(32)
    monkeypatch.setenv("DB_ENCRYPTION_KEY", base64.b64encode(raw).decode())
    assert connect._load_or_create_key() == raw


# req: storage, encryption, key, file
def test_a_generated_key_is_kept_in_a_private_file(monkeypatch, tmp_path):
    monkeypatch.delenv("DB_ENCRYPTION_KEY", raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    key = connect._load_or_create_key()
    path = tmp_path / "encryption.key"
    assert len(key) == 32 and path.read_bytes() == key
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600
    assert connect._load_or_create_key() == key


# req: storage, encryption, key, changed
def test_a_connection_saved_under_another_key_reads_as_disconnected(monkeypatch):
    _run(_save_active_connection("rekeyed", DuckConfig(":memory:"), "duckdb"))
    sid = _run(sessions.create_session()).id
    assert _run(open_saved(sid, "rekeyed"))["ok"]
    monkeypatch.setattr(connect, "_key", os.urandom(32))
    connect._sessions.pop(sid)  # a restart
    assert _run(connect.get_session(sid)) == {"connected": False}
    _run(_save_active_connection("rekeyed", DuckConfig(":memory:"), "duckdb"))
    assert _run(connect.get_session(sid))["connected"] is True
