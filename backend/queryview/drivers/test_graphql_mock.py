"""The mock GraphQL server the driver tests run against."""

from __future__ import annotations

import httpx

Q = "/graphql"


def _post(base: str, path: str, query: str, **kwargs):
    return httpx.post(base + path, json={"query": query}, **kwargs)


def test_offset_arguments_page_the_list(gql):
    r = _post(gql, Q, "{ itemsPaged(limit: 2, offset: 5) { id } }")
    assert [i["id"] for i in r.json()["data"]["itemsPaged"]] == ["6", "7"]


def test_secure_needs_a_key_or_an_issued_token(gql):
    assert _post(gql, "/secure", "{ shop { name } }").status_code == 401
    assert _post(gql, "/secure", "{ shop { name } }", headers={"X-Api-Key": "k1"}).status_code == 200
    form = {"grant_type": "client_credentials", "client_id": "qv", "client_secret": "s3cret"}
    assert httpx.post(gql + "/token", data={**form, "client_secret": "no"}).status_code == 401
    token = httpx.post(gql + "/token", data=form).json()["access_token"]
    bearer = {"Authorization": f"Bearer {token}"}
    assert _post(gql, "/secure", "{ shop { name } }", headers=bearer).status_code == 200
    httpx.post(gql + "/revoke")
    assert _post(gql, "/secure", "{ shop { name } }", headers=bearer).status_code == 401


def test_noschema_refuses_introspection_only(gql):
    r = _post(gql, "/noschema", "{ __schema { queryType { name } } }").json()
    assert r["errors"][0]["message"] == "introspection is disabled"
    assert _post(gql, "/noschema", "{ shop { name } }").json()["data"] == {"shop": {"name": "corner"}}


def test_cursor_is_the_last_items_index(gql):
    q = "{ itemsConnection(first: 2) { pageInfo { endCursor hasNextPage } edges { node { id } } } }"
    page = _post(gql, Q, q).json()["data"]["itemsConnection"]
    assert page["pageInfo"] == {"endCursor": "Y3Vyc29yOjE=", "hasNextPage": True}  # base64 of cursor:1
