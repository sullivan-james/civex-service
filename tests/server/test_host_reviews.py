"""Runs waiting for approval on a host: what a run page reads, what a linked
computer lists over sync, and the computer's own list."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from civex.config import load_config, load_config_at, save_config
from civex.domain import features as f
from civex.domain.sync import protocol_header
from civex.project import Project
from civex.server.app import create_app
from civex.workflows.hosted_runs import (
    HostApproval,
    HostRun,
    HostRunDetail,
    ListsReviews,
    ReviewsRuns,
)

HOSTED = frozenset({f.WORKFLOW_LIBRARY, f.WORKFLOW_RUNS, f.HOSTED_RUNS, f.ACCOUNTS})


def _held(status: str = "approval") -> HostRun:
    return HostRun(
        id="r1",
        workflow="w",
        status=status,
        record_count=1,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        url="https://host.example/runs/r1",
        approval=HostApproval(
            caused_by=["ann"],
            secrets=["TOKEN"],
            network="full",
            until=datetime(2026, 1, 15, tzinfo=UTC),
        )
        if status == "approval"
        else None,
    )


class ReviewHost:
    def __init__(self) -> None:
        self.decided: list[tuple[str, bool]] = []

    def submit(self, request):  # pragma: no cover - not asked here
        raise AssertionError

    def list_runs(self, workflow, limit):
        return [_held()]

    def get_run(self, run_id):
        return HostRunDetail(_held(), [], can_review=True) if run_id == "r1" else None

    def approve(self, run_id: str) -> HostRun:
        self.decided.append((run_id, True))
        return dataclasses.replace(_held(), status="pending", approval=None)

    def reject(self, run_id: str) -> HostRun:
        self.decided.append((run_id, False))
        return dataclasses.replace(_held(), status="rejected", approval=None)

    def reviews(self) -> list[HostRun]:
        return [_held()]


def test_a_run_waiting_for_approval_says_who_caused_it_and_what_it_would_get(
    project_dir: Path,
) -> None:
    host = ReviewHost()
    assert isinstance(host, ReviewsRuns) and isinstance(host, ListsReviews)
    app = create_app(features=HOSTED)
    app.state.project_resolver = lambda request: dataclasses.replace(
        Project.local(load_config_at(project_dir)),
        features=HOSTED,
        hosted_runs=host,
        actor="ann",
    )
    c = TestClient(app, raise_server_exceptions=False)
    run = c.get("/api/runs/r1").json()
    assert run["status"] == "approval" and run["can_review"] is True
    assert run["approval"]["caused_by"] == ["ann"]
    assert run["approval"]["secrets"] == ["TOKEN"]
    assert run["approval"]["network"] == "full"
    assert c.get("/api/runs").json()[0]["approval"]["until"].startswith("2026-01-15")
    assert c.post("/api/runs/r1/approve").json()["status"] == "pending"
    assert host.decided == [("r1", True)]


@pytest.fixture()
def serving(ctx, client, sign_in_over_http):
    config = load_config()
    config.sync.serve = True
    save_config(config)
    _, invite = ctx.device_keys.invite("laptop")
    ctx.commit()
    headers = {
        "Authorization": f"Bearer {sign_in_over_http(client, invite)}",
        "X-Civex-Protocol": protocol_header(),
    }
    return client, headers


def test_a_server_that_keeps_no_reviews_lists_none_to_a_device(serving) -> None:
    client, headers = serving
    assert client.get("/api/sync/v1/reviews", headers=headers).json() == {"items": []}
    reply = client.post("/api/sync/v1/reviews/r1/approve", headers=headers)
    assert reply.status_code == 404


def test_a_computer_following_no_server_shows_no_reviews(client) -> None:
    assert client.get("/api/remote/reviews").json() == []
