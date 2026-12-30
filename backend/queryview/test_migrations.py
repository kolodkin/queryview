"""Alembic owns the schema: a fresh DB must be migrated to head (the
application tables present and stamped in alembic_version), not built by create_all."""

from __future__ import annotations

import asyncio
import sqlite3

from queryview.connect import _db_path, _ensure_schema


def _run(coro):
    return asyncio.run(coro)


# req: storage, schema, head
def test_fresh_db_is_migrated_to_head():
    _run(_ensure_schema())

    con = sqlite3.connect(_db_path())
    try:
        names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        # Alembic ran (not create_all): the version table exists alongside the
        # application tables.
        assert {
            "connections",
            "workspaces",
            "workspace_values",
            "alembic_version",
        } <= names, f"missing tables, got {sorted(names)}"

        # Dashboards, hooks and scripts are files in the workspace's folder.
        assert not {"dashboards", "hooks", "scripts"} & names

        versions = [r[0] for r in con.execute("SELECT version_num FROM alembic_version")]
    finally:
        con.close()

    assert len(versions) == 1 and versions[0], versions

    # The stamped revision is the latest in the migration tree.
    from alembic.script import ScriptDirectory

    from queryview.connect import _alembic_config

    head = ScriptDirectory.from_config(_alembic_config()).get_current_head()
    assert versions[0] == head, f"stamped {versions[0]} != head {head}"


# req: storage, schema, data kept
def test_config_blob_migration_backfills_existing_clickhouse_row(tmp_path, monkeypatch):
    """A row written at the pre-blob revision is rewrapped into an encrypted
    JSON config that decrypts back to the original host/port/user/password.
    Runs on a private DB: downgrading the shared session DB below the
    workspaces revision would collide on the restored global-unique names."""
    import json
    import sqlite3

    from alembic import command

    import queryview.connect as _c
    from queryview.connect import _alembic_config, _decrypt_str, _encrypt_str

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(_c, "_engine", None)
    monkeypatch.setattr(_c, "_schema_ready", False)
    monkeypatch.setattr(_c, "_key", None)

    cfg = _alembic_config()
    command.upgrade(cfg, "9a536b7c0328")  # the per-column schema, built fresh

    con = sqlite3.connect(_db_path())
    try:
        con.execute(
            "INSERT INTO connections (name, type, host, port, username, password, "
            "database, last_active_at) VALUES (?,?,?,?,?,?,?,?)",
            ("legacy", "clickhouse", "h", 8123, "u", _encrypt_str("pw"), "db", 1),
        )
        con.commit()
    finally:
        con.close()

    command.upgrade(cfg, "head")

    con = sqlite3.connect(_db_path())
    try:
        blob = con.execute("SELECT config FROM connections WHERE name='legacy'").fetchone()[0]
    finally:
        con.close()
    data = json.loads(_decrypt_str(blob))
    assert data == {"host": "h", "port": 8123, "username": "u", "password": "pw"}


# req: storage, schema, dropped
def test_predefined_queries_table_is_dropped_and_downgrade_restores_it(tmp_path, monkeypatch):
    """Head has no predefined_queries; one step down recreates it with its
    final schema. Runs on a private DB so the shared one stays at head."""
    from alembic import command

    import queryview.connect as _c
    from queryview.connect import _alembic_config

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(_c, "_engine", None)
    monkeypatch.setattr(_c, "_schema_ready", False)

    def table() -> tuple[set[str], set[str]]:
        con = sqlite3.connect(_db_path())
        try:
            cols = {r[1] for r in con.execute("PRAGMA table_info(predefined_queries)")}
            indexes = {r[1] for r in con.execute("PRAGMA index_list(predefined_queries)")}
        finally:
            con.close()
        return cols, indexes

    cfg = _alembic_config()
    command.upgrade(cfg, "c6d7e8f9a0b1")
    before = table()
    assert {"order_by", "fields", "deleted_at", "workspace_id"} <= before[0]

    command.upgrade(cfg, "head")
    assert table() == (set(), set())

    command.downgrade(cfg, "c6d7e8f9a0b1")
    restored = table()
    assert restored[0] == before[0]
    # Same named indexes; the unique constraint's is auto-named by SQLite either way.
    assert {i for i in restored[1] if i.startswith("ix_")} == {i for i in before[1] if i.startswith("ix_")}
    assert len(restored[1]) == len(before[1])


# req: storage, schema, dropped
def test_workspaces_autosave_column_is_dropped():
    _run(_ensure_schema())
    con = sqlite3.connect(_db_path())
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(workspaces)")}
    finally:
        con.close()
    assert "autosave" not in cols


# req: storage, schema, data kept
def test_sessions_queries_to_scripts_migration(tmp_path, monkeypatch):
    """A session saved before the Queries -> Scripts rename keeps its script
    text under `scripts`; a newer `scripts` key wins, and an unreadable ui
    doesn't stop the upgrade."""
    import json

    from alembic import command

    import queryview.connect as _c
    from queryview.connect import _alembic_config

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(_c, "_engine", None)
    monkeypatch.setattr(_c, "_schema_ready", False)

    cfg = _alembic_config()
    command.upgrade(cfg, "c4d5e6f7a8b9")
    uis = {
        "old": json.dumps({"queries": {"sql": "SELECT 1"}}),
        "both": json.dumps({"queries": {"sql": "old"}, "scripts": {"sql": "new"}}),
        "broken": '{"queries": {',
        "list": '["queries"]',
    }
    con = sqlite3.connect(_db_path())
    try:
        con.executemany(
            "INSERT INTO sessions (id, seq, workspace, url, ui, last_active_at) VALUES (?,?,'default','/',?,1)",
            [(sid, n, ui) for n, (sid, ui) in enumerate(uis.items())],
        )
        con.commit()
    finally:
        con.close()

    command.upgrade(cfg, "head")

    con = sqlite3.connect(_db_path())
    try:
        got = dict(con.execute("SELECT id, ui FROM sessions").fetchall())
    finally:
        con.close()
    assert json.loads(got["old"]) == {"scripts": {"sql": "SELECT 1"}}
    assert json.loads(got["both"]) == {"scripts": {"sql": "new"}}
    assert got["broken"] == uis["broken"] and got["list"] == uis["list"]


# req: storage, workspaces, folder columns
def test_workspaces_has_folder_columns():
    _run(_ensure_schema())
    con = sqlite3.connect(_db_path())
    try:
        cols = {r[1]: r[3] for r in con.execute("PRAGMA table_info(workspaces)")}  # name -> notnull
    finally:
        con.close()
    assert cols["local_path"] == 0 and cols["subfolder"] == 0
