"""`queryview export-env <file>`: the saved connections as the
`QV_CONNECTION_<n>_<FIELD>` variables the server reads
(docs/specs/connect.md, "Environment connections").

A command, never a route: it writes passwords in plain text, and the app has
no login."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

from . import connect
from .connect import StoredConnection
from .drivers import DRIVERS
from .env_connections import PREFIX


def _quoted(value: object) -> str:
    """A `.env` single-quoted value: python-dotenv unescapes only `\\\\` and `\\'` in one."""
    text = str(value).lower() if isinstance(value, bool) else str(value)
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _fields(conn: StoredConnection) -> dict[str, object]:
    return {"name": conn.name, "type": conn.type, **DRIVERS[conn.type].config_to_dict(conn.config)}


def _changed(conn: StoredConnection) -> bool:
    """Whether a `.env` reader would rewrite one of its values: `${…}` is
    expanded even when quoted, and a carriage return is read as a newline."""
    return any("${" in str(v) or "\r" in str(v) for v in _fields(conn).values())


def env_lines(conns: list[StoredConnection]) -> list[str]:
    return [
        f"{PREFIX}{i}_{key.upper()}={_quoted(value)}" for i, c in enumerate(conns) for key, value in _fields(c).items()
    ]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="queryview export-env",
        description="Write the saved, unlocked connections to a new file as QV_CONNECTION_ variables. "
        "Passwords are written in plain text.",
    )
    parser.add_argument("file", help="the file to create; an existing one is not overwritten")
    path = parser.parse_args(argv).file
    stored, locked, unreadable = asyncio.run(connect.exportable_connections())
    changed = [c for c in stored if _changed(c)]
    conns = [c for c in stored if c not in changed]
    if conns:
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            print(f"{path} already exists", file=sys.stderr)
            return 1
        except OSError as e:
            print(f"cannot write {path}: {e.strerror}", file=sys.stderr)
            return 1
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("\n".join(env_lines(conns)) + "\n")
        print(f"Wrote {len(conns)} connections to {path}. Passwords are in plain text.")
    else:
        print("No saved connections to export")
    for label, names in (
        ("Skipped locked", locked),
        ("Skipped unreadable", unreadable),
        ("Skipped (a .env file would change a value)", [c.name for c in changed]),
        (
            "The picked database is not exported (set DATABASE where a hook or dashboard needs it)",
            [c.name for c in conns if c.database and getattr(c.config, "database", None) == ""],
        ),
    ):
        if names:
            print(f"{label}: {', '.join(names)}")
    if conns:
        print(
            "The saved copies remain: delete them on the Connect page, or each exported name clashes at the next start."
        )
        print("Use it as the .env in the server's working folder; it is not a Docker or shell env file.")
    return 0
