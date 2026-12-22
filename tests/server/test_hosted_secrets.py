"""A workflow's secret values, set in the editor and kept by the host: civex
passes names and values through and never shows a value."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from civex.config import load_config_at
from civex.domain import features as f
from civex.domain.exceptions import ValidationError
from civex.domain.permissions import READ, Permissions
from civex.project import Project
from civex.server.app import create_app
from civex.workflows.hosted_runs import HostSecret, KeepsSecrets
from civex.workflows.definition import WorkflowDef

HOSTED = frozenset({f.WORKFLOW_LIBRARY, f.WORKFLOW_RUNS, f.HOSTED_RUNS, f.ACCOUNTS})


class SecretHost:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def submit(self, request):  # noqa: ANN001, ANN201
        raise AssertionError

    def list_runs(self, workflow, limit):  # noqa: ANN001, ANN201
        return []

    def get_run(self, run_id):  # noqa: ANN001, ANN201
        return None

    def secrets(self) -> list[HostSecret]:
        return [HostSecret(n, "2026-12-03T01:00:00+00:00") for n in sorted(self.values)]

    def set_secret(self, name: str, value: str) -> None:
        if value == "bad":
            raise ValidationError("not that one")
        self.values[name] = value

    def delete_secret(self, name: str) -> bool:
        return self.values.pop(name, None) is not None


class RunsOnly(SecretHost):
    secrets = set_secret = delete_secret = None  # type: ignore[assignment]


def _client(
    project_dir: Path, hook, permissions: Permissions | None = None, features=HOSTED
):
    app = create_app(features=features)
    base = Project.local(load_config_at(project_dir))
    app.state.project_resolver = lambda request: dataclasses.replace(
        base,
        features=features,
        hosted_runs=hook,
        actor="ann",
        **({"permissions": permissions} if permissions is not None else {}),
    )
    return TestClient(app, raise_server_exceptions=False)


def test_set_list_replace_and_remove_without_ever_showing_a_value(
    project_dir: Path,
) -> None:
    host = SecretHost()
    assert isinstance(host, KeepsSecrets)
    c = _client(project_dir, host)
    assert c.get("/api/workflows/secrets").json() == {"secrets": []}
    assert (
        c.put("/api/workflows/secrets/API_KEY", json={"value": "s3cret"}).status_code
        == 204
    )
    assert (
        c.put("/api/workflows/secrets/API_KEY", json={"value": "n3w"}).status_code
        == 204
    )
    listed = c.get("/api/workflows/secrets")
    assert listed.json() == {
        "secrets": [{"name": "API_KEY", "updated_at": "2026-12-03T01:00:00+00:00"}]
    }
    assert "n3w" not in listed.text and host.values == {"API_KEY": "n3w"}
    assert c.delete("/api/workflows/secrets/API_KEY").status_code == 204
    assert c.delete("/api/workflows/secrets/API_KEY").status_code == 404


@pytest.mark.parametrize("name", ["api_key", "1KEY", "A-B"])
def test_a_name_that_cannot_be_a_variable_is_refused(
    project_dir: Path, name: str
) -> None:
    c = _client(project_dir, SecretHost())
    assert (
        c.put(f"/api/workflows/secrets/{name}", json={"value": "v"}).status_code == 422
    )


def test_an_empty_value_or_one_the_host_refuses_is_422(project_dir: Path) -> None:
    c = _client(project_dir, SecretHost())
    assert c.put("/api/workflows/secrets/K", json={"value": ""}).status_code == 422
    assert c.put("/api/workflows/secrets/K", json={"value": "bad"}).status_code == 422


def test_only_who_edits_workflows_sees_or_sets_them(project_dir: Path) -> None:
    c = _client(project_dir, SecretHost(), Permissions.of(READ))
    assert c.get("/api/workflows/secrets").status_code == 403
    assert c.put("/api/workflows/secrets/K", json={"value": "v"}).status_code == 403
    assert c.delete("/api/workflows/secrets/K").status_code == 403


def test_no_keeper_or_no_host_runs_answers_501(project_dir: Path) -> None:
    assert (
        _client(project_dir, RunsOnly()).get("/api/workflows/secrets").status_code
        == 501
    )
    local = _client(project_dir, None, features=HOSTED - {f.HOSTED_RUNS})
    assert local.get("/api/workflows/secrets").status_code == 501


def test_a_workflows_secret_names_are_variable_names() -> None:
    base = {
        "format": 2,
        "name": "w",
        "steps": [{"id": "s", "run": "true"}],
        "environment": {"image": "python:3.12"},
    }
    wf = WorkflowDef.model_validate(
        {**base, "permissions": {"secrets": ["API_KEY", "API_KEY"]}}
    )
    assert wf.permissions.secrets == ["API_KEY"]
    with pytest.raises(ValueError, match="capital letters"):
        WorkflowDef.model_validate({**base, "permissions": {"secrets": ["api_key"]}})
