"""A small live REST API for the REST driver's tests (pytest and e2e), over a
fixed list of items. `HITS` records what was asked, and of which host.

    uv run python -m queryview.drivers.rest_mock   # prints `listening on <port>`
"""

from __future__ import annotations

import threading
from contextlib import AbstractContextManager
from typing import Any, NamedTuple

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from .graphql_mock import serve


class Hit(NamedTuple):
    host: str
    path: str
    headers: dict[str, str]


ITEMS: list[dict[str, Any]] = [
    {
        "id": n,
        "name": f"item-{n:03d}",
        "tags": ["even" if n % 2 == 0 else "odd"],
        "owners": [{"name": f"owner-{n % 3}"}],
    }
    for n in range(1, 251)
]
HITS: list[Hit] = []
TOKENS: set[str] = set()
MAX_THINGS = 50  # the most /v1/things answers, without saying so
MOVED_TO = "http://elsewhere.example.internal/v1/items"

app = FastAPI(openapi_url=None)


def reset() -> None:
    HITS.clear()
    TOKENS.clear()


@app.middleware("http")
async def record(request: Request, call_next: Any) -> Any:
    query = f"?{request.url.query}" if request.url.query else ""
    HITS.append(Hit(request.headers["host"], request.url.path + query, dict(request.headers)))
    return await call_next(request)


@app.get("/v1/items")
async def items(page: int = 1, per_page: int = 20) -> Any:
    return ITEMS[(page - 1) * per_page : page * per_page]


@app.get("/v1/things")
async def things(request: Request, limit: int = 20, offset: int = 0, search: str = "", order: str = "asc") -> Any:
    tags = set(request.query_params.getlist("tag"))
    found = [i for i in ITEMS if search in i["name"] and (not tags or tags & set(i["tags"]))]
    if order == "desc":
        found.reverse()
    page = found[offset : offset + min(limit, MAX_THINGS)]
    return {"count": len(found), "next": None, "previous": None, "results": page}


@app.get("/v1/things/{id}")
async def thing(id: int) -> Any:  # noqa: A002
    return ITEMS[id - 1] if 1 <= id <= len(ITEMS) else JSONResponse({"detail": "no such thing"}, 404)


@app.get("/v1/feed")
async def feed(limit: int = 20, cursor: int = 0) -> Any:
    return {"data": ITEMS[cursor : cursor + limit], "has_more": cursor + limit < len(ITEMS)}


@app.get("/v1/plain")
async def plain() -> Any:
    return {"meta": {"source": "mock"}, "data": ITEMS}


@app.get("/v1/echo/{rest:path}")
@app.get("/v1/echo")
async def echo(request: Request) -> Any:
    return {"path": request.scope["raw_path"].decode(), "query": request.url.query, **request.query_params}


@app.get("/v1/secure")
async def secure(request: Request) -> Any:
    bearer = request.headers.get("authorization", "").removeprefix("Bearer ")
    if request.headers.get("x-api-key") != "k1" and bearer not in TOKENS:
        return JSONResponse({"detail": "unauthorized"}, 401)
    return ITEMS[:3]


def _query(name: str, type_: str, **schema: Any) -> dict[str, Any]:
    return {"name": name, "in": "query", "schema": {"type": type_, **schema}}


def _schema(server: str) -> dict[str, Any]:
    ok = {"200": {"description": "ok", "content": {"application/json": {}}}}
    size, tags = _query("limit", "integer"), {"type": "string", "enum": ["even", "odd"]}
    filters = [_query("search", "string"), _query("order", "string", enum=["asc", "desc"])]
    paths = {
        "/things": [size, _query("offset", "integer"), *filters, _query("tag", "array", items=tags)],
        "/things/{id}": [{"name": "id", "in": "path", "required": True, "schema": {"type": "integer"}}],
        "/feed": [_query("limit", "integer", maximum=40), _query("cursor", "integer")],
        "/secure": [],
    }
    gets = {path: {"get": {"parameters": p, "responses": ok}} for path, p in paths.items()}
    return {"openapi": "3.0.3", "servers": [{"url": server}], "paths": gets}


@app.get("/openapi.json")
async def openapi() -> Any:
    return _schema("/v1")


@app.get("/elsewhere.json")
async def elsewhere(server: str) -> Any:
    """A schema whose API is at `server`."""
    return _schema(server)


@app.get("/locked.json")
async def locked(request: Request) -> Any:
    return _schema("/v1") if request.headers.get("x-api-key") == "k1" else JSONResponse({}, 401)


@app.post("/token")
async def token(request: Request) -> Any:
    form = await request.form()
    if (form.get("client_id"), form.get("client_secret")) != ("qv", "s3cret"):
        return JSONResponse({"error": "invalid_client"}, 401)
    TOKENS.add("tok-1")
    return {"access_token": "tok-1", "expires_in": 3600}


@app.get("/v1/busy")
async def busy() -> Any:
    return JSONResponse({"detail": "slow down"}, 429, {"Retry-After": "30"})


@app.get("/v1/moved")
async def moved() -> Any:
    return RedirectResponse(MOVED_TO, 302)


@app.get("/v1/html")
async def html() -> Any:
    return HTMLResponse("<!doctype html><title>docs</title>")


@app.get("/v1/nothing")
async def nothing() -> Any:
    return Response(status_code=204)


def running(port: int = 0) -> AbstractContextManager[int]:
    """The mock API, see `graphql_mock.serve`; a second one runs on a port of its own."""
    return serve(app, port)


if __name__ == "__main__":
    with running() as _port:
        print(f"listening on {_port}", flush=True)
        threading.Event().wait()
