"""Fixtures for the driver tests."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from queryview.drivers import graphql_mock


@pytest.fixture(scope="session")
def _gql_server() -> Iterator[str]:
    server, port = graphql_mock.serve()
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True


@pytest.fixture
def gql(_gql_server: str) -> str:
    """Base URL of the live mock GraphQL server, its data reset for this test."""
    graphql_mock.reset()
    return _gql_server
