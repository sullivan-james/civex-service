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
    HostRule,
    HostRuleChoice,
    HostRunDetail,
    HostWorkflowRules,
    ListsReviews,
    ReviewsRuns,
    SetsWorkflowRules,
)
from civex.domain.exceptions import ValidationError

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


_WF = """\
name: tidy
enabled: false
record_schema: doc
steps:
  - id: read
    plugin: civex.value_from_filename@1
    config:
      field: subject
"""


class RulesHost(ReviewHost):
    def __init__(self) -> None:
        super().__init__()
        self.chosen: dict[str, list[str]] = {"run": []}

    def workflow_rules(self, workflow: str) -> HostWorkflowRules:
        assert workflow == "tidy"
        return HostWorkflowRules(
            rules=[
                HostRule(
                    "run", "Who can run", "Anyone who can edit", self.chosen["run"]
                )
            ],
            choices=[HostRuleChoice("l1", "Leads", 2)],
            manage_url="https://host.example/labels",
            can_edit=True,
        )

    def set_workflow_rules(self, workflow, chosen):
        if any(i != "l1" for ids in chosen.values() for i in ids):
            raise ValidationError("No such label.")
        self.chosen.update(chosen)
        return self.workflow_rules(workflow)


def test_a_workflows_settings_show_and_change_the_hosts_rules(
    project_dir: Path,
) -> None:
    host = RulesHost()
    assert isinstance(host, SetsWorkflowRules)
    features = HOSTED | {f.WORKFLOW_RUNS}
    app = create_app(features=features)
    app.state.project_resolver = lambda request: dataclasses.replace(
        Project.local(load_config_at(project_dir)),
        features=features,
        hosted_runs=host,
        actor="ann",
    )
    c = TestClient(app, raise_server_exceptions=False)
    assert c.put("/api/workflows/tidy", json={"content": _WF}).status_code == 200
    got = c.get("/api/workflows/tidy/rules").json()
    assert got["rules"][0]["chosen"] == [] and got["choices"][0]["count"] == 2
    put = c.put("/api/workflows/tidy/rules", json={"chosen": {"run": ["l1"]}})
    assert put.status_code == 200 and put.json()["rules"][0]["chosen"] == ["l1"]
    bad = c.put("/api/workflows/tidy/rules", json={"chosen": {"run": ["x"]}})
    assert bad.status_code == 422
    assert c.get("/api/workflows/nope/rules").status_code == 404


def test_a_host_without_rules_answers_501(project_dir: Path) -> None:
    app = create_app(features=HOSTED)
    app.state.project_resolver = lambda request: dataclasses.replace(
        Project.local(load_config_at(project_dir)),
        features=HOSTED,
        hosted_runs=ReviewHost(),
    )
    c = TestClient(app, raise_server_exceptions=False)
    assert c.put("/api/workflows/tidy", json={"content": _WF}).status_code == 200
    assert c.get("/api/workflows/tidy/rules").status_code == 501
