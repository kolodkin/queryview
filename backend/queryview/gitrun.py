"""The one way QueryView runs git: never interactively, in the C locale, with
a timeout. gitsync and workspaces both run git, and neither imports the other."""

from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path

# Seconds before a git invocation is killed; only network calls come close.
TIMEOUT_S = 120


class GitError(Exception):
    """git is not installed, timed out or failed; the text is for the user."""


async def run(*args: str, cwd: Path | None = None, extra_env: dict[str, str] | None = None) -> str:
    """Run one git command and return its output: stdin is closed and any
    prompt (terminal, SSH passphrase, unknown host) becomes a failure rather
    than a blocked request."""
    env = {**os.environ, **(extra_env or {})}
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["LC_ALL"] = "C"  # git's messages are matched in English
    # A status must not hold index.lock: a save, or the user's own git, would fail on it.
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["GIT_SSH_COMMAND"] = f"{os.environ.get('GIT_SSH_COMMAND', 'ssh')} -o BatchMode=yes"
    try:
        proc = await asyncio.create_subprocess_exec(
            "git",
            *args,
            cwd=str(cwd) if cwd else None,
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as e:
        # Say why instead of surfacing a bare OSError as a 500: a folder that
        # is gone or closed to us, or no `git` on PATH (a deployment problem).
        if shutil.which("git") is None:
            raise GitError("git is not installed on the server") from e
        raise GitError(f"git cannot run in {cwd}: {e.strerror or e}") from e
    try:
        out, err = await asyncio.wait_for(proc.communicate(), TIMEOUT_S)
    except TimeoutError as e:
        proc.kill()
        await proc.wait()
        raise GitError(f"git {args[0]} timed out after {TIMEOUT_S}s") from e
    if proc.returncode != 0:
        tail = err.decode("utf-8", "replace").strip()[-500:]
        raise GitError(f"git {args[0]} failed: {tail}")
    return out.decode("utf-8", "replace")
