"""Connections from the environment: `QV_CONNECTION_<n>_<FIELD>` variables,
read once at startup (docs/specs/connect.md, "Environment connections").

Every fault raises EnvConnectionError with a message safe to print: it names
the variable, never a value."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from . import connect
from .connect import AGENT_CONNS, _SessionConn, parse_driver_config
from .drivers import DRIVERS
from .drivers.base import DriverConfig

PREFIX = "QV_CONNECTION_"
# No leading zero: `01` and `1` would otherwise be one connection, one value lost.
_VARIABLE = re.compile(r"QV_CONNECTION_(0|[1-9]\d{0,8})_([A-Z0-9_]+)")
_BOOLEANS = {"true": True, "false": False}
log = logging.getLogger("queryview.env_connections")


class EnvConnectionError(Exception):
    """The variables cannot be used; the message is shown at startup."""


@dataclass(frozen=True)
class EnvConnection:
    index: int
    name: str
    type: str
    config: DriverConfig


def _connection(index: int, fields: dict[str, str]) -> EnvConnection:
    stem = f"{PREFIX}{index}"
    name = fields.get("name", "").strip()
    if not name:
        raise EnvConnectionError(f"{stem}_NAME is required")
    conn_type = fields.get("type", "").strip()
    if not conn_type:
        raise EnvConnectionError(f"{stem}_TYPE is required")
    if conn_type not in DRIVERS:  # checked here: the parser's message quotes the value
        raise EnvConnectionError(f"{stem}_TYPE: unknown connection type")
    body: dict[str, Any] = {**fields, "type": conn_type}
    if "read_only" in fields:
        if fields["read_only"] not in _BOOLEANS:
            raise EnvConnectionError(f"{stem}_READ_ONLY must be true or false")
        body["read_only"] = _BOOLEANS[fields["read_only"]]
    _, config, error = parse_driver_config(body)
    if error or config is None:
        raise EnvConnectionError(f"{stem}: {error or 'invalid config'}")
    known = {"name", "type", *DRIVERS[conn_type].config_to_dict(config)}
    if unknown := sorted(set(fields) - known):
        raise EnvConnectionError(f"{stem}_{unknown[0].upper()}: unknown field")
    return EnvConnection(index, name, conn_type, config)


def read(environ: Mapping[str, str]) -> list[EnvConnection]:
    """The connections `environ` defines, by number."""
    groups: dict[int, dict[str, str]] = {}
    for key in sorted(environ):
        if not key.startswith(PREFIX):
            continue
        m = _VARIABLE.fullmatch(key)
        if m is None:
            raise EnvConnectionError(f"{key}: expected {PREFIX}<number>_<FIELD>")
        groups.setdefault(int(m[1]), {})[m[2].lower()] = environ[key]
    found: list[EnvConnection] = []
    first: dict[str, int] = {}
    for index in sorted(groups):
        conn = _connection(index, groups[index])
        if conn.name in first:
            raise EnvConnectionError(f"{PREFIX}{index}_NAME: same name as {PREFIX}{first[conn.name]}_NAME")
        first[conn.name] = index
        found.append(conn)
    return found


async def register(environ: Mapping[str, str]) -> None:
    """Put the environment's connections beside the agent's, unconnected. A
    saved connection keeps its name: the environment one is skipped."""
    saved = set(await connect.list_connection_names())
    for conn in read(environ):
        if conn.name in saved:
            variable = f"{PREFIX}{conn.index}_NAME"
            connect.env_skipped[conn.name] = variable
            log.warning("%s skipped: a saved connection already has this name", variable)
            continue
        entry = _SessionConn(conn.type, conn.config, "env", connect._now_ms())
        connect._session_conns.setdefault(AGENT_CONNS, {})[conn.name] = entry
