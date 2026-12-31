"""Send each repeated object of an API reply once (docs/specs/neo4j.md, "On
the wire"). A driver that gives the same node to several rows gives them the
same Python object; `share` finds those by identity. The browser's expandShared
(frontend/src/core/results/shared.ts) undoes it."""

from __future__ import annotations

from typing import Any

REF = "$ref"


def share(value: Any) -> tuple[Any, list[Any]]:
    """`value` with every dict it holds more than once replaced by
    `{"$ref": i}`, and those dicts, `i` being the place in the list. A value
    that already holds a `$ref` key is returned as it is, with an empty list."""
    seen: set[int] = set()
    places: dict[int, int] = {}
    shared: list[Any] = []

    def scan(v: Any) -> bool:
        """Collect the repeated dicts; False on a `$ref` key."""
        if isinstance(v, dict):
            if id(v) in seen:
                if id(v) not in places:
                    places[id(v)] = len(shared)
                    shared.append(v)
                return True
            if REF in v:
                return False
            seen.add(id(v))
            v = v.values()
        for x in v:  # not all(...): a generator would halve the nesting it can take
            if isinstance(x, (dict, list)) and not scan(x):
                return False
        return True

    def swap(v: Any) -> Any:
        if isinstance(v, dict):
            at = places.get(id(v))
            return {REF: at} if at is not None else {k: swap(x) for k, x in v.items()}
        return [swap(x) for x in v] if isinstance(v, list) else v

    if not isinstance(value, (dict, list)) or not scan(value) or not shared:
        return value, []
    return swap(value), shared


def share_part(reply: dict[str, Any], key: str) -> dict[str, Any]:
    """`reply` with `reply[key]` shared, and `shared` added when anything repeats."""
    value, shared = share(reply.get(key))
    return {**reply, key: value, "shared": shared} if shared else reply
