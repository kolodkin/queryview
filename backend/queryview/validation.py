"""Strict validation shared by the write paths: a dashboard's `params`
(docs/user_guide/dashboard_authoring.md#dashboard-parameters) and query paging."""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import Field, model_validator

from .dashboard_params import (
    KINDS,
    MAX_EACH,
    SEARCH_TEXT,
    ParamError,
    parse_params,
    parse_params_dropping,
    readonly_error,
    resolve_order,
    search_error,
    workspace_name_error,
)
from .strict import Strict, refusal

MAX_LIMIT = 10000


class ParamSpec(Strict):
    """One `params` entry. A stored `options_sql` is renamed before it gets here
    (dashboard_entries.upgrade)."""

    renamed = {"options_sql": "options_query"}

    name: Annotated[str, Field(strict=True, min_length=1)]
    kind: Any = "value"
    readonly: Any = False
    search: Any = False
    options: Any = None
    options_query: Any = None
    default: Any = None
    connection: Any = None
    database: Any = None

    def _selector_error(self) -> str | None:
        """The option rule: exactly one of `options` / `options_query`."""
        options, query = self.options, self.options_query
        if (options is None) == (query is None):
            return "must declare exactly one of options or options_query"
        if query is not None and (not isinstance(query, str) or not query.strip()):
            return "options_query must be a non-empty string"
        if options is not None:
            if not isinstance(options, list) or not options:
                return "options must be a non-empty list"
            if any(isinstance(v, (dict, list)) or v is None for v in options):
                return "options must be scalars"
        return None

    def _connection_error(self) -> str | None:
        """The optional `connection` / `database`: only beside options_query, each non-empty."""
        for key in ("connection", "database"):
            if key in self.model_fields_set:
                value = getattr(self, key)
                if self.options_query is None:
                    return f"{key} needs options_query"
                if not isinstance(value, str) or not value.strip():
                    return f"{key} must be a non-empty string"
        return None

    def _error(self) -> str | None:
        kind = self.kind
        if kind not in KINDS:
            return f"kind must be one of {', '.join(KINDS)}"
        if why := workspace_name_error(self.name, kind) or readonly_error(self.name, self.readonly):
            return why
        if why := self._connection_error() or search_error(kind, self.search, self.options_query):
            return why
        if kind == "text":
            # Free input: an optional opening text, no list to pick from.
            if self.options is not None or self.options_query is not None:
                return "a text param takes no options"
            if self.default is not None and not isinstance(self.default, str):
                return "default must be a string"
            return None
        if kind == "each":
            if self.default is not None:
                return "an each param takes no default"
            if isinstance(self.options, list) and len(self.options) > MAX_EACH:
                return f"an each param takes no more than {MAX_EACH} options"
        if self.default not in (None, "none"):
            return "default must be 'none' when given"
        if kind == "dimension" and self.options is None and self.options_query is None:
            return None
        return self._selector_error()

    @model_validator(mode="after")
    def _rules(self) -> ParamSpec:
        if why := self._error():
            raise ValueError(why)
        return self


def _shown(name: str) -> str:
    """A param's name as a message carries it: quoted, and cut when very long."""
    return repr(name if len(name) <= 40 else name[:40] + "…")


def _name_of(entry: object) -> str | None:
    name = entry.get("name") if isinstance(entry, dict) else None
    return name if isinstance(name, str) and name else None


def _entry_error(entry: object, label: str) -> str | None:
    """Why one `params` entry is refused, prefixed by `label` (e.g. "params[0]")
    and, once the name is known, the name."""
    if not isinstance(entry, dict):
        return f"invalid {label} must be a mapping"
    why = refusal(ParamSpec, entry)
    if why is None:
        return None
    name = _name_of(entry)
    shown = "" if name is None or any(key in entry for key in ParamSpec.renamed) else f" {_shown(name)}"
    return f"invalid {label}{shown} {why}"


def _twice(label: str, name: str) -> str:
    return f"invalid {label} {_shown(name)} is declared twice"


def dashboard_params_error(raw: object) -> str | None:
    """Validate a dashboard's `params` (see docs/user_guide/dashboard_authoring.md#dashboard-parameters):
    the selector rules, plus a `kind` and an optional `default: none`. A
    `dimension` is a checkbox, so it needs no options; a `text` is free input
    with an optional `default` string; an `each` is a list with no default.
    None is no params."""
    if raw is None:
        return None
    if not isinstance(raw, list):
        return "invalid params: must be a list of selector specs"
    names: set[str] = set()
    for i, entry in enumerate(raw):
        label = f"params[{i}]"
        name = _name_of(entry)
        if name is not None and name in names:
            return _twice(label, name)
        err = _entry_error(entry, label)
        if err:
            return err
        if name is not None:
            names.add(name)
    if SEARCH_TEXT in names and any(entry.get("search") for entry in raw):
        return f"invalid params: {SEARCH_TEXT} is the text typed in a search param, so no param can have that name"
    try:
        resolve_order(parse_params(raw))  # a cycle, or an options_query using an each
    except ParamError as e:
        return f"invalid params: {e}"
    return None


def dashboard_params_dropped(raw: object) -> list[str]:
    """What reading leaves out of a stored `params`, one message per entry,
    worded as saving would. Reading (dashboard_params.parse_params) is more
    lenient than saving, so an entry it keeps is not reported."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        return ["invalid params: must be a list of selector specs"]
    messages: list[str] = []
    for i, repeated in parse_params_dropping(raw)[1]:
        label = f"params[{i}]"
        if repeated:
            messages.append(_twice(label, raw[i]["name"]))
        else:
            messages.append(_entry_error(raw[i], label) or f"invalid {label} is left out")
    return messages


# A widget page's bounds, for /api/db/query.
PAGE_DEFAULT, PAGE_MAX = 100, 1000


def _int(value: object, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return default
    try:
        return int(value)
    except ValueError:
        return default


def page_bounds(limit: object, offset: object) -> tuple[int, int]:
    """A request's limit and offset as safe ints: 1 <= limit <= PAGE_MAX (the
    default when absent or below 1), offset >= 0."""
    lim = _int(limit, PAGE_DEFAULT)
    return (PAGE_DEFAULT if lim < 1 else min(lim, PAGE_MAX)), max(0, _int(offset, 0))
