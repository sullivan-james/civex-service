"""A route that writes commits before it answers.

FastAPI runs what follows a dependency's `yield` after the response has gone
unless the dependency is asked for with `scope="function"`. With the default,
a commit that then fails (the database busy, a full disk) has already told the
caller "created": the write is lost and nobody is told."""

from __future__ import annotations

import importlib
import pkgutil
from collections.abc import Iterator

import pytest
from fastapi.dependencies.models import Dependant
from fastapi import APIRouter
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from civex.context import AppContext
from civex.server import routers
from civex.server.deps import get_ctx, get_read_ctx

# The dependencies that commit after their `yield`. `get_read_ctx` does too
# when no replica answers, which is every local project.
COMMITS = (get_ctx, get_read_ctx)

WRITES = {"POST", "PUT", "PATCH", "DELETE"}


def _contexts(dependant: Dependant) -> Iterator[Dependant]:
    for inner in dependant.dependencies:
        if inner.call in COMMITS:
            yield inner
        yield from _contexts(inner)


def _routes() -> Iterator[tuple[str, APIRoute]]:
    """Every route of every router, whatever a host's features turn on."""
    for info in pkgutil.iter_modules(routers.__path__):
        module = importlib.import_module(f"{routers.__name__}.{info.name}")
        for value in vars(module).values():
            if isinstance(value, APIRouter):
                for route in value.routes:
                    if isinstance(route, APIRoute):
                        yield info.name, route


def test_every_route_that_writes_commits_before_it_answers():
    found = list(_routes())
    assert len(found) > 300  # the routers were found
    late = sorted(
        {
            f"{name}: {'/'.join(sorted(route.methods & WRITES))} {route.path}"
            for name, route in found
            if route.methods & WRITES
            for ctx in _contexts(route.dependant)
            if ctx.scope != "function"
        }
    )
    assert late == [], (
        'These routes take `Depends(get_ctx)` or `Depends(get_read_ctx)` without `scope="function"`, so '
        "they answer before their work is committed"
    )


def test_no_answer_holds_a_connection_while_it_is_sent():
    """With the default scope the connection is given back only when the last
    byte has gone, so slow readers could hold every one there is."""
    held = {
        f"{name}: {route.path}"
        for name, route in _routes()
        for ctx in _contexts(route.dependant)
        if ctx.scope != "function"
    }
    # This one looks files up as it goes, and gives the connection back itself.
    assert held == {"releases: /releases/{name}/bundle"}


def test_a_commit_that_fails_is_not_answered_as_done(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    def full(self: AppContext) -> None:
        raise OperationalError("COMMIT", {}, Exception("database or disk is full"))

    monkeypatch.setattr(AppContext, "commit", full)
    answer = client.post("/api/schemas", json={"name": "run"})
    assert answer.status_code >= 500, answer.text
    monkeypatch.undo()
    assert client.get("/api/schemas/run").status_code in (400, 404)
