"""The HTTP code the GraphQL and REST drivers share, against the GraphQL mock
server's own routes and a small local app."""

from __future__ import annotations

import asyncio

import httpx

from queryview.drivers import http_api
from queryview.drivers.graphql import GraphqlConfig


def _answers(monkeypatch, handler) -> list[httpx.Request]:
    """Every request the shared client sends, answered by `handler`."""
    sent: list[httpx.Request] = []

    def reply(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return handler(request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(reply))
    monkeypatch.setattr(http_api, "shared_client", lambda: client)
    return sent


def _get(auth, url="http://api.example.internal/a"):
    return asyncio.run(http_api.request(auth, "GET", url, 5, "too large"))


def test_request_without_auth_sends_no_header(monkeypatch):
    sent = _answers(monkeypatch, lambda _: httpx.Response(200, text="[]"))
    assert _get(None).body == b"[]"
    _get(GraphqlConfig("http://api.example.internal/a", "X-Api-Key", "k1"))
    assert "x-api-key" not in sent[0].headers and "authorization" not in sent[0].headers
    assert sent[1].headers["x-api-key"] == "k1"


def test_request_does_not_follow_a_redirect(monkeypatch):
    away = {"location": "http://elsewhere.example.internal/"}
    sent = _answers(monkeypatch, lambda _: httpx.Response(302, headers=away))
    reply = _get(None)
    assert (reply.status, reply.headers["location"], len(sent)) == (302, away["location"], 1)
