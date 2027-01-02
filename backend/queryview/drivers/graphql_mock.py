"""A small live GraphQL server for the GraphQL driver's tests (pytest and e2e):
a real schema, so introspection is genuine, over a fixed list of items. Needs
`graphql-core`, a test-only dependency: nothing in the app imports this module.

    uv run python -m queryview.drivers.graphql_mock   # prints `listening on <port>`
"""

from __future__ import annotations

import base64
import threading
import time
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from graphql import build_schema, graphql_sync

SCHEMA = build_schema("""
type Query {
  items: [Item!]!
  item(id: ID!): Item
  itemsPaged(limit: Int, offset: Int): [Item!]!
  itemsTake(take: Int, skip: Int): [Item!]!
  itemPage(page: Int, perPage: Int): ItemPage!
  itemsConnection(first: Int, after: String): ItemConnection!
  shop: Shop!
  failing: String
}
type Mutation { addItem(name: String!): Item! }
type Item { id: ID! name: String! price: Float tags: [String!]! owner: Owner }
type Owner { name: String! }
type Shop { name: String! open: Boolean! }
type ItemPage { info: PageMeta! results: [Item!]! }
type PageMeta { count: Int! }
type ItemConnection { pageInfo: PageInfo! edges: [ItemEdge!]! }
type ItemEdge { cursor: String! node: Item! }
type PageInfo { endCursor: String hasNextPage: Boolean! }
""")

ITEMS: list[dict[str, Any]] = []
TOKENS: set[str] = set()
issued = 0  # tokens handed out since the last reset


def _item(n: int, name: str | None = None) -> dict[str, Any]:
    return {
        "id": str(n),
        "name": name or f"item-{n:03d}",
        "price": float(n),
        "tags": ["even" if n % 2 == 0 else "odd"],
        "owner": {"name": f"owner-{n % 3}"},
    }


def reset() -> None:
    """Back to the 250 seeded items, no tokens issued."""
    global issued
    ITEMS[:] = [_item(n) for n in range(1, 251)]
    TOKENS.clear()
    issued = 0


def _cursor(index: int) -> str:
    return base64.b64encode(f"cursor:{index}".encode()).decode()


def _connection(_info: Any, first: int | None = None, after: str | None = None) -> dict[str, Any]:
    start = int(base64.b64decode(after).decode().split(":")[1]) + 1 if after else 0
    page = ITEMS[start : start + (20 if first is None else first)]
    end = start + len(page) - 1
    return {
        "pageInfo": {"endCursor": _cursor(end) if page else None, "hasNextPage": end + 1 < len(ITEMS)},
        "edges": [{"cursor": _cursor(start + i), "node": it} for i, it in enumerate(page)],
    }


def _page(_info: Any, page: int | None = None, perPage: int | None = None) -> dict[str, Any]:  # noqa: N803
    size = 20 if perPage is None else perPage
    start = ((page or 1) - 1) * size
    return {"info": {"count": len(ITEMS)}, "results": ITEMS[start : start + size]}


def _window(offset: int | None, limit: int | None) -> list[dict[str, Any]]:
    return ITEMS[offset or 0 : (offset or 0) + (20 if limit is None else limit)]


def _add(_info: Any, name: str) -> dict[str, Any]:
    ITEMS.append(_item(len(ITEMS) + 1, name))
    return ITEMS[-1]


def _boom(_info: Any) -> None:
    raise RuntimeError("boom")


ROOT: dict[str, Any] = {
    "items": lambda _info: ITEMS[:3],
    "item": lambda _info, id: next((i for i in ITEMS if i["id"] == id), None),  # noqa: A006
    "itemsPaged": lambda _info, limit=None, offset=None: _window(offset, limit),
    "itemsTake": lambda _info, take=None, skip=None: _window(skip, take),
    "itemPage": _page,
    "itemsConnection": _connection,
    "shop": {"name": "corner", "open": True},
    "failing": _boom,
    "addItem": _add,
}

app = FastAPI()
reset()


async def _run(request: Request) -> JSONResponse:
    body = await request.json()
    result = graphql_sync(SCHEMA, body.get("query") or "", root_value=ROOT, variable_values=body.get("variables"))
    return JSONResponse(result.formatted)


@app.post("/graphql")
async def graphql_open(request: Request) -> JSONResponse:
    return await _run(request)


@app.post("/secure")
async def graphql_secure(request: Request) -> JSONResponse:
    bearer = request.headers.get("authorization", "").removeprefix("Bearer ")
    if request.headers.get("x-api-key") != "k1" and bearer not in TOKENS:
        return JSONResponse({"message": "unauthorized"}, status_code=401)
    return await _run(request)


@app.post("/noschema")
async def graphql_noschema(request: Request) -> JSONResponse:
    query = (await request.json()).get("query") or ""
    if "__schema" in query or "__type(" in query:
        return JSONResponse({"errors": [{"message": "introspection is disabled"}]})
    return await _run(request)


@app.post("/limited")
async def graphql_limited(request: Request) -> JSONResponse:
    """An API with a complexity limit: at most two types to a request."""
    query = (await request.json()).get("query") or ""
    if query.count("__type(") > 2:
        return JSONResponse({"errors": [{"message": "Max query complexity should be 2"}]})
    return await _run(request)


_WHOLE_SCHEMA = """{ __schema { queryType { name } types { name fields {
  name args { name defaultValue type { kind name ofType { kind name ofType { kind name } } } }
  type { kind name ofType { kind name ofType { kind name ofType { kind name } } } } } } } }"""


@app.post("/cached")
async def graphql_cached(request: Request) -> JSONResponse:
    """An API that answers any introspection with its one cached copy of the whole schema."""
    query = (await request.json()).get("query") or ""
    if "__schema" in query or "__type(" in query:
        return JSONResponse(graphql_sync(SCHEMA, _WHOLE_SCHEMA).formatted)
    return await _run(request)


@app.post("/token")
async def token(request: Request) -> JSONResponse:
    global issued
    form = await request.form()
    if (form.get("grant_type"), form.get("client_id"), form.get("client_secret")) != (
        "client_credentials",
        "qv",
        "s3cret",
    ):
        return JSONResponse({"error": "invalid_client"}, status_code=401)
    issued += 1
    TOKENS.add(f"tok-{issued}")
    return JSONResponse({"access_token": f"tok-{issued}", "expires_in": 3600})


@app.post("/revoke")
async def revoke() -> JSONResponse:
    TOKENS.clear()
    return JSONResponse({"ok": True})


@contextmanager
def serve(app: FastAPI, port: int = 0) -> Iterator[int]:
    """`app` on a daemon thread for the length of the block; yields its
    port once it listens. Stopped and joined on exit: a server left running
    spins when a later test replaces `asyncio.sleep`."""
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    try:
        yield server.servers[0].sockets[0].getsockname()[1]
    finally:
        server.should_exit = True
        thread.join()


def running(port: int = 0) -> AbstractContextManager[int]:
    """The mock GraphQL server, see `serve`."""
    return serve(app, port)


if __name__ == "__main__":
    with running() as _port:
        print(f"listening on {_port}", flush=True)
        threading.Event().wait()
