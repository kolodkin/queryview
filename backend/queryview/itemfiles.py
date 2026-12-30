"""A workspace item's files: a dashboard, hook or script is one folder of
files under the workspace's folder (docs/specs/storage.md, "Workspace
folder"). Plain file operations: no git, no database."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import yaml

# The markers git leaves in a file both sides changed.
_CONFLICT = re.compile(r"^<{7} .*^={7}$.*^>{7} ", re.M | re.S)


# Each kind's folder under the workspace's, and the file names an item of it has.
ITEM_FILES = {
    "dashboards": ("meta.yaml", "dashboard.html", "queries.yaml"),
    "hooks": ("hook.py", "meta.yaml"),
    "scripts": ("script.sql",),
}


@dataclass(frozen=True)
class Kind:
    """What a Save, Rename or Delete needs to know of a kind of item; each
    store fills one in."""

    label: str
    files: tuple[str, ...]
    reldir: Callable[[str], str]
    to_files: Callable[[dict[str, Any]], dict[str, str]]
    upsert: Callable[[dict[str, Any], int], Awaitable[None]]  # (item, workspace id)
    rename: Callable[..., Awaitable[None]]
    delete: Callable[..., Awaitable[None]]


class ItemError(ValueError):
    """An item whose files cannot be read as one; the text is shown to the user."""


def read(folder: Path, names: tuple[str, ...]) -> dict[str, str] | None:
    """The files of `names` the folder holds; None when there is no folder."""
    if not folder.is_dir():
        return None
    out: dict[str, str] = {}
    for n in names:
        try:
            out[n] = (folder / n).read_bytes().decode("utf-8")
        except FileNotFoundError:
            continue
        except (OSError, UnicodeDecodeError) as e:
            raise ItemError(f"{n} cannot be read: {e}") from e
        if _CONFLICT.search(out[n]):
            raise ItemError("in conflict")
    return out


def is_folder_name(name: object) -> bool:
    """Whether `name` names one folder directly under its parent: `..`, an
    empty name or a path would reach outside the item."""
    return isinstance(name, str) and name not in ("", ".", "..") and not any(c in name for c in "/\\\0")


def write(folder: Path, files: dict[str, str], names: tuple[str, ...]) -> None:
    """Make the folder hold `files`, dropping the others of `names`: a file
    that is not the item's is left alone."""
    for n, text in files.items():
        if _CONFLICT.search(text):  # it would read back as in conflict, and never open again
            raise ValueError(f"{n} holds git conflict marker lines")
    folder.mkdir(parents=True, exist_ok=True)
    for n in names:
        if n not in files:
            (folder / n).unlink(missing_ok=True)
    for n, text in files.items():
        (folder / n).write_bytes(text.encode("utf-8"))  # bytes: line endings stay as given


def folders(parent: Path) -> list[str]:
    """The item folders under `parent`, sorted; none start with a dot."""
    if not parent.is_dir():
        return []
    return sorted(p.name for p in parent.iterdir() if p.is_dir() and not p.name.startswith("."))


def is_item(folder: Path, names: tuple[str, ...]) -> bool:
    """Whether the folder holds one of an item's files: any other folder, such
    as a project's own `scripts/deploy/`, is not QueryView's to list or delete."""
    return any((folder / n).is_file() for n in names)


def items(parent: Path, names: tuple[str, ...]) -> list[str]:
    """The folders under `parent` that are items, sorted."""
    return [f for f in folders(parent) if is_item(parent / f, names)]


def listed(parent: Path, names: tuple[str, ...], load: Callable[[Path, str], dict[str, Any] | None]) -> list:
    """Every item under `parent`, by name: what `load` gives, or
    {name, updated_at, error} for one it refuses with ItemError."""
    out = []
    for name in items(parent, names):
        try:
            item = load(parent / name, name)
        except ItemError as e:
            item = {"name": name, "updated_at": updated_at(parent / name, names), "error": str(e)}
        if item is not None:
            out.append(item)
    return out


def rev_of(files: dict[str, bytes], names: tuple[str, ...]) -> str:
    """The hash `rev` gives a folder holding exactly `files`."""
    h = hashlib.sha256()
    for n in names:
        if n in files:
            h.update(n.encode() + b"\0" + str(len(files[n])).encode() + b"\0" + files[n])
    return h.hexdigest()


def rev_of_texts(texts: dict[str, str], names: tuple[str, ...]) -> str:
    """rev_of for files held as text."""
    return rev_of({n: t.encode("utf-8") for n, t in texts.items()}, names)


def rev(folder: Path, names: tuple[str, ...]) -> str | None:
    """A hash of the folder's files, to tell whether they changed on disk;
    None when there is no folder."""
    if not folder.is_dir():
        return None
    held: dict[str, bytes] = {}
    for n in names:
        try:
            held[n] = (folder / n).read_bytes()
        except OSError:
            continue
    return rev_of(held, names)


def updated_at(folder: Path, names: tuple[str, ...]) -> int:
    """When the newest of the folder's files changed, unix ms; 0 with none."""
    times = [(folder / n).stat().st_mtime_ns for n in names if (folder / n).is_file()]
    return max(times) // 1_000_000 if times else 0


def twin(parent: Path, folder: str) -> str | None:
    """Another folder under `parent` that differs from `folder` only by letter case."""
    return next((f for f in folders(parent) if f != folder and f.lower() == folder.lower()), None)


def check_twin(parent: Path, name: str, label: str, show: Callable[[str], str] = str) -> None:
    """ValueError when `name` cannot be a new or saved item folder under
    `parent`: no folder name, or another's name in a different letter case.
    `show` gives a folder's name as the user typed it."""
    if not is_folder_name(name):
        raise ValueError(f"{label} name {show(name)!r} is not a folder name")
    # By listing: on a disk that ignores case `is_dir` would take the twin for this name.
    held = folders(parent)
    other = next((f for f in held if f.lower() == name.lower()), None) if name not in held else None
    if other is not None:
        raise ValueError(f"{label} {show(other)!r} already exists: names must differ by more than letter case")


def rename(
    parent: Path, old: str, new: str, names: tuple[str, ...], label: str, show: Callable[[str], str] = str
) -> None:
    """Rename the item `old`; KeyError when it is no item, ValueError when
    `new` is no folder name or is taken. `show` as in check_twin."""
    if not is_folder_name(old) or not is_item(parent / old, names):
        raise KeyError(show(old))
    if not is_folder_name(new):
        raise ValueError(f"{label} name {show(new)!r} is not a folder name")
    if old.lower() != new.lower() and ((parent / new).is_dir() or twin(parent, new) is not None):
        raise ValueError(f"{label} {show(new)!r} already exists")
    move(parent / old, parent / new)


def delete(parent: Path, name: str, names: tuple[str, ...]) -> None:
    """Delete the item `name`: its own files, and the folder unless something
    else is in it. KeyError when it is no item."""
    folder = parent / name
    if not is_folder_name(name) or not is_item(folder, names):
        raise KeyError(name)
    for n in names:
        (folder / n).unlink(missing_ok=True)
    if not any(folder.iterdir()):
        folder.rmdir()


def move(src: Path, dst: Path) -> None:
    """Rename a folder. A case-only change goes through a name no item has: a
    case-insensitive disk refuses it otherwise."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.name.lower() == dst.name.lower() and src.parent == dst.parent:
        via = src.parent / ".renaming"
        src.rename(via)
        try:
            via.rename(dst)
        except OSError:
            via.rename(src)  # back under its old name: a dot folder is listed nowhere
            raise
        return
    src.rename(dst)


# --- YAML and names ---------------------------------------------------------


def _repr_str(dumper: yaml.SafeDumper, data: str):
    # Multiline strings (SQL, HTML) as literal blocks for readable
    # files and diffs.
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


class _Dumper(yaml.SafeDumper):
    pass


_Dumper.add_representer(str, _repr_str)


def dump_yaml(data: Any) -> str:
    return yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True)


_SAFE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._ -")


def slug(name: str) -> str:
    """Filesystem-safe name: percent-encode (UTF-8) anything outside
    [A-Za-z0-9._ -] plus a leading dot. Used for export download filenames,
    whose readers trust the file content and never the name, and for
    dashboard folders, where the folder is the dashboard's name (`unslug`)."""
    out: list[str] = []
    for i, ch in enumerate(name):
        if ch in _SAFE and not (ch == "." and i == 0):
            out.append(ch)
        else:
            out.append("".join(f"%{b:02X}" for b in ch.encode("utf-8")))
    return "".join(out)


def unslug(folder: str) -> str | None:
    """The name `slug` writes as `folder`, or None for any other spelling, so
    two folders never decode to one name, and for a blank name."""
    name = unquote(folder)
    return name if name.strip() and slug(name) == folder else None


_MAX_FOLDER_BYTES = 255  # one path component, on every common filesystem


def name_error(name: str, others: list[str]) -> tuple[int, str] | None:
    """Why a dashboard named `name` can't join `others`, as (HTTP status,
    message); None when it can, or is already one of them. A name must fit a
    folder and stay apart from the others on a case-insensitive disk."""
    folder = slug(name)
    if name in others:
        return None
    if len(folder) > _MAX_FOLDER_BYTES:
        return 400, f"dashboard name is too long: {len(folder)} bytes encoded, at most {_MAX_FOLDER_BYTES}"
    twin = next((o for o in others if slug(o).lower() == folder.lower()), None)
    if twin is not None:
        return 409, f"dashboard {twin!r} already exists: names must differ by more than letter case"
    return None
