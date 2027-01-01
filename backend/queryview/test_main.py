"""The entry point (`queryview`, `python -m queryview`): its arguments pick
the port and which app factory uvicorn imports."""

from __future__ import annotations

import os

import pytest
import uvicorn

from queryview import export_env, render, serving
from queryview.__main__ import run


@pytest.fixture
def started(monkeypatch):
    """What uvicorn was asked to run, instead of running it."""
    calls: list[tuple[str, dict]] = []
    monkeypatch.setattr(uvicorn, "run", lambda target, **kwargs: calls.append((target, kwargs)))
    monkeypatch.delenv("PORT", raising=False)
    return calls


def test_runs_the_full_app_by_default(started):
    run([])
    assert started == [
        ("queryview.app:create_app", {"factory": True, "host": "0.0.0.0", "port": 8312, "reload": False})
    ]


def test_api_only_reload_and_port(started):
    run(["--api-only", "--reload", "--port", "9000"])
    assert started == [
        ("queryview.app:create_api_app", {"factory": True, "host": "0.0.0.0", "port": 9000, "reload": True})
    ]


@pytest.mark.parametrize("argv", [["--nope"], ["--port", "x"], ["extra"]])
def test_a_bad_argument_is_a_usage_error(argv, started):
    with pytest.raises(SystemExit) as e:
        run(argv)
    assert e.value.code == 2 and started == []


def test_port_flag_beats_env(monkeypatch):
    monkeypatch.setenv("PORT", "7777")
    assert serving.resolve_port(["--port", "9000"]) == 9000


def test_port_env_used_without_flag(monkeypatch, started):
    monkeypatch.setenv("PORT", "7777")
    assert serving.resolve_port([]) == 7777
    run([])
    assert started[0][1]["port"] == 7777


def test_port_defaults_to_8312(monkeypatch):
    monkeypatch.delenv("PORT", raising=False)
    assert serving.resolve_port([]) == 8312


def test_host_is_an_argument(started):
    # The app has no login: the dev scripts pass 127.0.0.1 so a developer's
    # machine does not serve it to the network.
    run(["--host", "127.0.0.1"])
    assert started[0][1]["host"] == "127.0.0.1"


def test_reads_a_dotenv_in_the_working_folder_without_overriding(started, tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("QV_TEST_FROM_FILE=file\nQV_TEST_ALREADY_SET=file\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("QV_TEST_FROM_FILE", raising=False)
    monkeypatch.setenv("QV_TEST_ALREADY_SET", "shell")
    run([])
    assert os.environ.pop("QV_TEST_FROM_FILE") == "file"
    assert os.environ["QV_TEST_ALREADY_SET"] == "shell"


def test_a_bad_connection_in_dotenv_stops_before_serving(started, tmp_path, monkeypatch, capsys):
    (tmp_path / ".env").write_text("QV_CONNECTION_0_NAME=warehouse\nQV_CONNECTION_0_TYPE=oracle\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(os, "environ", dict(os.environ))  # what the file adds goes with the test
    with pytest.raises(SystemExit) as e:
        run([])
    assert e.value.code == 2 and started == []
    assert "QV_CONNECTION_0_TYPE: unknown connection type" in capsys.readouterr().err


def test_export_env_runs_the_export_and_serves_nothing(started, tmp_path, monkeypatch):
    asked: list[list[str]] = []
    monkeypatch.setattr(export_env, "main", lambda argv: asked.append(argv) or 3)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as e:
        run(["export-env", "c.env"])
    assert (e.value.code, asked, started) == (3, [["c.env"]], [])


def test_render_is_dispatched_and_serves_nothing(started, tmp_path, monkeypatch):
    asked: list[list[str]] = []
    monkeypatch.setattr(render, "main", lambda argv: asked.append(argv) or 1)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as e:
        run(["render", "--out", "x.html"])
    assert (e.value.code, asked, started) == (1, [["--out", "x.html"]], [])
