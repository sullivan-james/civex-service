"""A host that needs pinned images gets them pinned at save, never refused at run."""

from __future__ import annotations

import pytest

from civex.domain.exceptions import ValidationError
from civex.services.workflow_service import WorkflowService

PINNED = "python:3.12-slim@sha256:" + "a" * 64
YAML = (
    "format: 2\nname: w\nenvironment: {{image: {image}}}\nsteps:\n  - id: s\n    run: echo hi\n"
)


def _svc(tmp_path, resolver):
    (tmp_path / "workflows").mkdir()
    return WorkflowService(
        tmp_path,
        active_job_counter=lambda name: 0,
        require_step_image=True,
        image_resolver=resolver,
    )


def test_an_image_a_person_typed_is_saved_pinned(tmp_path) -> None:
    seen: list[str] = []

    def resolve(image: str) -> str:
        seen.append(image)
        return PINNED

    svc = _svc(tmp_path, resolve)
    svc.save("w", YAML.format(image="python:3.12-slim"))
    assert seen == ["python:3.12-slim"]
    assert PINNED in (tmp_path / "workflows" / "w.yaml").read_text()


def test_an_image_that_cannot_be_found_is_refused_at_save(tmp_path) -> None:
    def resolve(image: str) -> str:
        raise LookupError(image)

    svc = _svc(tmp_path, resolve)
    with pytest.raises(ValidationError, match="Couldn't find image nope:1"):
        svc.save("w", YAML.format(image="nope:1"))


def test_a_pinned_image_is_left_alone_and_a_loose_one_is_caught_by_check(
    tmp_path,
) -> None:
    svc = _svc(tmp_path, None)
    svc.save("w", YAML.format(image=PINNED))
    with pytest.raises(ValidationError, match="isn't pinned by digest"):
        svc.check(YAML.format(image="python:3.12-slim"))
