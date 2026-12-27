"""Connections read from `QV_CONNECTION_<n>_<FIELD>` variables: grouping,
validation, and the faults that stop startup (docs/specs/connect.md,
"Environment connections")."""

from __future__ import annotations

import pytest

from queryview.env_connections import EnvConnectionError, read

CH = {
    "QV_CONNECTION_0_NAME": "warehouse",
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
    assert (c.index, c.name, c.type) == (0, "warehouse", "clickhouse")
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


# req: connect, env, startup, invalid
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
        ({**CH, **_at(1, "warehouse")}, "QV_CONNECTION_1_NAME: same name as QV_CONNECTION_0_NAME"),
        ({"QV_CONNECTION_NAME": "x"}, f"QV_CONNECTION_NAME: {FORM}"),
        ({"QV_CONNECTION_0": "x"}, f"QV_CONNECTION_0: {FORM}"),
        ({"QV_CONNECTION_0_host": "x"}, f"QV_CONNECTION_0_host: {FORM}"),
    ],
)
def test_fault_names_the_variable_never_a_value(environ, message):
    with pytest.raises(EnvConnectionError) as e:
        read(environ)
    assert str(e.value) == message
    assert "s3cret" not in str(e.value)
