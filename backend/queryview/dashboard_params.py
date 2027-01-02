"""Dashboard parameters: selectors declared in a dashboard's `params` and
substituted into its queries via `{name}` placeholders.

See docs/user_guide/dashboard_authoring.md — "Dashboard parameters".

    value       a literal: {region} -> 'eu'
    identifier  a table/column: {field} -> "city"
    dimension   an optional GROUP BY column: checked -> its own column, else ''
    text        whatever the user typed, as a literal: {note} -> 'o''k'
    each        a list nobody picks from: a query naming it runs once per option

A text named `workspace.<identifier>` is a workspace parameter: the same
grammar here, its value kept per workspace by the caller. Only a workspace
parameter may say `readonly: true`; the caller then takes no value from a run.

A value saying `search: true` lists nothing here: its options_query reads what
is being typed, `{search_text}`, and only its widget runs it. Its value is
used as sent.

Pure: no session, request or driver. The caller passes a dialect per query and
per param, and a runner for `options_query` that is given the param, so each
`options_query` can run on its param's own connection (`connection`/`database`,
read beside `options_query` only)."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

# The longest text a page may send into a query.
MAX_TEXT_PARAM = 10_000

# The most options an `each` param may fan a query out to.
MAX_EACH = 100

KINDS = ("value", "identifier", "dimension", "text", "each")
CASTS = ("literal", "identifier")
# `{name}` substitutes per the param's kind; `{name:literal}` / `{name:identifier}`
# override it for that one spot: a table is an identifier in `FROM {table}` but
# a string in `WHERE table = {table:literal}`. Any other `{a:b}` is no
# placeholder: in Cypher it is a map.
_IDENT = r"[A-Za-z_][A-Za-z0-9_]*"
WORKSPACE_PREFIX = "workspace."
# What a `search` param's options_query calls the text being typed.
SEARCH_TEXT = "search_text"
_PLACEHOLDER = re.compile(rf"\{{((?:workspace\.)?{_IDENT})(?::({'|'.join(CASTS)}))?\}}")


class ParamError(ValueError):
    """A value or declaration that cannot be substituted; the message is shown to the user."""


@dataclass(frozen=True)
class Dialect:
    """How a connection quotes: its identifier quote, whether backslash escapes,
    and whether a quote inside a string is doubled (else backslash-escaped)."""

    quote: str
    backslash_escapes: bool
    doubles_quotes: bool = True
    string_quote: str = "'"
    # REST: a value goes into a URL, so every kind is percent-encoded, unquoted.
    url_values: bool = False


@dataclass(frozen=True)
class Param:
    name: str
    kind: str
    options: tuple[str, ...] | None = None
    options_query: str | None = None
    # Whether the first option is chosen for you. `default: none` leaves the
    # selector empty, holding back queries that need it until a choice is made.
    auto_select: bool = True
    # A text param's opening value (its `default`, else empty).
    text: str | None = None
    # The stored connection (and database) an options_query runs on; None: the caller's one.
    connection: str | None = None
    database: str | None = None
    # A workspace param set only from outside: a run's value for it is ignored.
    readonly: bool = False
    # Its widget runs the options_query per typed text; a run never does.
    search: bool = False

    @property
    def runs_options_query(self) -> bool:
        """Whether a dashboard run executes its options_query."""
        return bool(self.options_query) and not self.search


# A param and its options_query, substituted -> its first column's values. Raises ParamError on failure.
Runner = Callable[[Param, str], Awaitable[list[Any]]]


def option_text(v: Any) -> str:
    """An option as the browser's String() showed it, so stored selections keep matching."""
    if isinstance(v, str):
        return v
    if isinstance(v, bool):
        return "true" if v else "false"
    if v is None:
        return "null"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def workspace_name_error(name: str, kind: object) -> str | None:
    """What is wrong with a `workspace.` param's name or kind, if anything; any
    other name is not a workspace param, so nothing."""
    if not name.startswith(WORKSPACE_PREFIX):
        return None
    if not re.fullmatch(_IDENT, name.removeprefix(WORKSPACE_PREFIX)):
        return "a workspace param is named workspace.<letters, digits, _>"
    return None if kind == "text" else "a workspace param must be kind text"


def readonly_error(name: str, readonly: object) -> str | None:
    """What is wrong with a param's `readonly`, if anything."""
    if not isinstance(readonly, bool):
        return "readonly must be true or false"
    return "only a workspace param can be readonly" if readonly and not name.startswith(WORKSPACE_PREFIX) else None


def search_error(kind: object, search: object, options_query: object) -> str | None:
    """What is wrong with a param's `search`, if anything."""
    if not isinstance(search, bool):
        return "search must be true or false"
    sql = options_query if isinstance(options_query, str) else ""
    if search and (kind != "value" or SEARCH_TEXT not in placeholders_in(sql)):
        return f"search needs kind value and an options_query with {{{SEARCH_TEXT}}}"
    return None


def _parse_entry(o: dict[str, Any], name: str) -> Param | None:
    """One declaration as a Param, or None when it is malformed."""
    kind = "value" if o.get("kind") is None else o["kind"]
    if kind not in KINDS:
        return None
    if workspace_name_error(name, kind):
        return None
    readonly = o.get("readonly", False)
    if readonly_error(name, readonly):
        return None
    search = o.get("search", False)
    if search_error(kind, search, o.get("options_query")):
        return None
    default = o.get("default")
    auto_select = default != "none"
    options = o.get("options")
    has_options = isinstance(options, list)
    sql = o["options_query"].strip() if isinstance(o.get("options_query"), str) else ""
    if has_options and sql:
        return None  # ambiguous
    if kind == "text":
        if has_options or sql:
            return None  # free input has no list to pick from
        text = default if auto_select and isinstance(default, str) else ""
        return Param(name, kind, auto_select=auto_select, text=text, readonly=readonly)
    if sql:
        conn, db = o.get("connection"), o.get("database")
        return Param(
            name,
            kind,
            options_query=sql,
            auto_select=auto_select,
            connection=conn if isinstance(conn, str) and conn else None,
            database=db if isinstance(db, str) and db else None,
            search=search,
        )
    if has_options:
        texts = tuple(option_text(v) for v in options if v is not None and not isinstance(v, (dict, list)))
        return Param(name, kind, options=texts, auto_select=auto_select) if texts else None
    if kind == "dimension":
        return Param(name, kind, auto_select=auto_select)  # a checkbox: no option list
    return None


def parse_params_dropping(raw: object) -> tuple[list[Param], list[tuple[int, bool]]]:
    """parse_params, plus what it left out: each dropped entry's index and
    whether it was dropped for repeating a name."""
    if not isinstance(raw, list):
        return [], []
    out: list[Param] = []
    dropped: list[tuple[int, bool]] = []
    seen: set[str] = set()
    for i, o in enumerate(raw):
        name = o.get("name") if isinstance(o, dict) else None
        if not isinstance(name, str) or not name:
            dropped.append((i, False))
            continue
        # One declaration per name, the first: a value must be checked and
        # substituted under the same one.
        if name in seen:
            dropped.append((i, True))
            continue
        seen.add(name)
        p = _parse_entry(o, name)
        if p is None:
            dropped.append((i, False))
        else:
            out.append(p)
    return out, dropped


def parse_params(raw: object) -> list[Param]:
    """The `params` list. Defensive: a malformed entry is dropped, so a broken
    declaration costs one selector, not the dashboard."""
    return parse_params_dropping(raw)[0]


def placeholders_in(sql: str) -> list[str]:
    """The `{name}` placeholders a query references, in order of first appearance."""
    return list(dict.fromkeys(m.group(1) for m in _PLACEHOLDER.finditer(sql)))


def _quote_literal(value: str, dialect: Dialect) -> str:
    """A quoted string literal: backslashes doubled where the dialect reads them
    as escapes, its string quote doubled or (Cypher, GraphQL) backslash-escaped."""
    if dialect.url_values:
        return quote(value, safe="")
    q = dialect.string_quote
    v = value.replace("\\", "\\\\") if dialect.backslash_escapes else value
    return q + v.replace(q, q + q if dialect.doubles_quotes else "\\" + q) + q


def _quote_identifier(name: str, param: str, dialect: Dialect) -> str:
    if dialect.url_values:
        return _quote_literal(name, dialect)
    # A quote character (or a backslash that would escape it) can't be trusted
    # through string assembly, and no real name carries one, so reject it.
    if dialect.quote in name or (dialect.backslash_escapes and "\\" in name):
        raise ParamError(f"invalid identifier for {{{param}}}: {name}")
    return f"{dialect.quote}{name}{dialect.quote}"


def _is_checked(v: str | None) -> bool:
    """A dimension's checkbox state; a page may send 0 or false for unchecked."""
    return bool(v) and v not in ("0", "false")


def substitute(sql: str, params: list[Param], values: dict[str, str], dialect: Dialect) -> str:
    """Replace every declared `{name}`; placeholders with no matching param are
    left alone (they may be literal braces in the SQL)."""
    by_name = {p.name: p for p in params}

    def replace(m: re.Match[str]) -> str:
        name, cast = m.group(1), m.group(2)
        p = by_name.get(name)
        if p is None:
            return m.group(0)
        raw = values.get(name)
        if p.kind == "dimension":
            # Unchecked: an empty literal keeps the query's shape; the column
            # just contributes nothing to the grouping.
            return _quote_identifier(name, name, dialect) if _is_checked(raw) else _quote_literal("", dialect)
        if p.kind == "text":
            # Typed text is only ever a string: never quoted into a name.
            if cast == "identifier":
                raise ParamError(f"{{{name}}} is text: it cannot be an identifier")
            return _quote_literal(raw or "", dialect)
        if raw is None or (raw == "" and p.kind != "each"):  # an each's option may be empty
            raise ParamError(f"no value selected for {{{name}}}")
        as_identifier = cast == "identifier" if cast else p.kind == "identifier"
        return _quote_identifier(raw, name, dialect) if as_identifier else _quote_literal(raw, dialect)

    return _PLACEHOLDER.sub(replace, sql)


def resolve_order(params: list[Param]) -> list[Param]:
    """Declaration order, except a param whose options_query references another
    is resolved after it. Raises on a cycle rather than spinning."""
    by_name = {p.name: p for p in params}
    ordered: list[Param] = []
    done: set[str] = set()
    visiting: set[str] = set()

    def visit(p: Param) -> None:
        if p.name in done:
            return
        if p.name in visiting:
            raise ParamError(f"params dependency cycle at {p.name}")
        visiting.add(p.name)
        for dep in placeholders_in(p.options_query or ""):
            if dep in by_name:
                if by_name[dep].kind == "each":
                    raise ParamError(f"{p.name}: options_query cannot use the each param {dep}")
                visit(by_name[dep])
        visiting.discard(p.name)
        done.add(p.name)
        ordered.append(p)

    for p in params:
        visit(p)
    return ordered


def needed(sql: str, params: list[Param], when: str | None = None) -> list[Param]:
    """The params a query references, the one its `when` names, and those their
    options_query reference in turn: all that resolving its values takes."""
    by_name = {p.name: p for p in params}
    names = {when} if when in by_name else set()
    todo = [sql, *(by_name[n].options_query or "" for n in names)]
    while todo:
        for name in placeholders_in(todo.pop()):
            if name in by_name and name not in names:
                names.add(name)
                todo.append(by_name[name].options_query or "")
    return [p for p in params if p.name in names]


def missing(sql: str, params: list[Param], values: dict[str, str]) -> list[str]:
    """The declared params a query still needs a value for. Dimensions, text
    and each never count: an unchecked one is off, an empty text is a value,
    and an each is given every option in turn."""
    by_name = {p.name: p for p in params}
    return [
        name
        for name in placeholders_in(sql)
        if name in by_name and by_name[name].kind not in ("dimension", "text", "each") and not values.get(name)
    ]


async def resolve(
    params: list[Param], values: dict[str, str], run: Runner, dialects: Mapping[str, Dialect]
) -> list[dict[str, Any]]:
    """Every selector's options and chosen value, in dependency order:
    `[{name, kind, options, value}]`. A value is kept only while its options
    still offer it. A param whose options_query depends on one not chosen yet
    resolves to no options and no value — with `default: none` that is the
    normal opening state, not a failure. A text left out opens on its default.
    A `search` param's value is kept unchecked and its options_query is not run.
    `dialects[p.name]` quotes param `p`'s options_query; only params with one are looked up."""
    resolved: list[dict[str, Any]] = []
    chosen: dict[str, str] = {}

    def settle(p: Param, options: list[str], value: str) -> None:
        chosen[p.name] = value
        flags = {k: True for k in ("readonly", "search") if getattr(p, k)}
        resolved.append({"name": p.name, "kind": p.kind, "options": options, "value": value, **flags})

    for p in resolve_order(params):
        want = values.get(p.name)
        if p.kind == "text":
            settle(p, [], (p.text or "" if want is None else want)[:MAX_TEXT_PARAM])
            continue
        if p.search:
            settle(p, [], want or "")
            continue
        options = list(p.options or ())
        if p.options_query:
            if missing(p.options_query, params, chosen):
                settle(p, [], "")
                continue
            options = [
                option_text(v) for v in await run(p, substitute(p.options_query, params, chosen, dialects[p.name]))
            ]
        if p.kind == "each":
            options = list(dict.fromkeys(options))  # a repeated option runs once
            if len(options) > MAX_EACH:
                raise ParamError(f"{p.name}: more than {MAX_EACH} values")
            settle(p, options, "")
        elif p.kind == "dimension":
            settle(p, options, want if want is not None and _is_checked(want) else "")
        elif want and want in options:
            settle(p, options, want)
        else:
            settle(p, options, options[0] if p.auto_select and options else "")
    return resolved


def each_in(sql: str, params: list[Param]) -> Param | None:
    """The `each` param a query names, if any. Raises on two: their values
    would multiply."""
    eaches = {p.name: p for p in params if p.kind == "each"}
    found = [eaches[n] for n in placeholders_in(sql) if n in eaches]
    if len(found) > 1:
        raise ParamError("one each param per query")
    return found[0] if found else None


def apply_to_queries(
    queries: dict[str, str], params: list[Param], resolved: list[dict[str, Any]], dialects: Mapping[str, Dialect]
) -> dict[str, str | dict[str, str]]:
    """The queries with the selections substituted, each in `dialects[name]`. A query whose selectors
    aren't all chosen yet is left out rather than run half-blank. One naming an
    `each` param is `{option: sql}`, a SQL per option in the list's order."""
    values = {p["name"]: p["value"] for p in resolved}
    options = {p["name"]: p["options"] for p in resolved}
    out: dict[str, str | dict[str, str]] = {}
    for name, sql in queries.items():
        if missing(sql, params, values):
            continue
        try:
            each = each_in(sql, params)
        except ParamError as e:
            raise ParamError(f"{name}: {e}") from None
        if each is None:
            out[name] = substitute(sql, params, values, dialects[name])
        elif missing(each.options_query or "", params, values):
            continue  # its list waits on a choice, so the query does too
        else:
            dialect = dialects[name]
            out[name] = {o: substitute(sql, params, {**values, each.name: o}, dialect) for o in options[each.name]}
    return out
