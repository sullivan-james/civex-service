"""On a host (`WORKFLOW_LIBRARY`, no project folder) a bundle carries the
workflows of the project's library, and reading one in saves them into the
library: checked like any save, switched off when asked, never written to a
folder."""

from __future__ import annotations

import dataclasses
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from civex.config import load_config_at
from civex.context import AppContext, build_context
from civex.domain import bundle as spec
from civex.domain import features as f
from civex.domain.bundle import ExportOptions
from civex.project import Project, scaffold_project

HOST = frozenset({f.WORKFLOW_LIBRARY, f.WORKFLOW_RUNS, f.ACCOUNTS})

_WF = """\
name: copy-subject
enabled: true
record_schema: doc
triggers:
  record_updated: {schema: doc}
  schedule: {cron: "0 7 * * 1"}
steps:
  - id: read
    plugin: civex.value_from_filename@1
    config:
      field: subject
"""


def _hosted(root: Path) -> AppContext:
    scaffold_project(root, db_url=f"sqlite:///{(root / 'civex.db').as_posix()}")
    project = Project.local(load_config_at(root))
    return build_context(dataclasses.replace(project, features=HOST))


@pytest.fixture()
def pair(tmp_path: Path) -> Iterator[tuple[AppContext, AppContext]]:
    a, b = _hosted(tmp_path / "a"), _hosted(tmp_path / "b")
    try:
        yield a, b
    finally:
        a.close()
        b.close()


def _with_workflow(ctx: AppContext) -> None:
    ctx.schema_svc.create("doc")
    ctx.schema_svc.add_field("doc", "subject", "string")
    ctx.commit()
    ctx.workflow_svc.save("cs", _WF)
    ctx.workflow_svc.write_script("steps/cs/clean.py", "x = 1\n")
    ctx.commit()


def test_a_hosts_workflows_travel_and_arrive_switched_off(
    pair: tuple[AppContext, AppContext], tmp_path: Path
) -> None:
    src, dst = pair
    _with_workflow(src)
    assert src.library_svc.running("cs")["enabled"] is True
    path = tmp_path / "design.zip"
    plan = src.bundle_svc.export(path, ExportOptions(include_records=False))
    assert plan.workflows == 1
    assert (
        src.bundle_svc.plan_export(ExportOptions(include_records=False)).workflows == 1
    )
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
    assert spec.WORKFLOWS_DIR + "cs.yaml" in names and "steps/cs/clean.py" in names

    result = dst.bundle_svc.import_bundle(path, workflows_off=True)
    dst.commit()
    assert (result.workflows, result.workflow_files) == (1, 1)
    assert result.members_skipped == []
    running = dst.library_svc.running("cs")
    assert running is not None and running["enabled"] is False
    assert "enabled: false" in dst.workflow_svc.get("cs")[2]
    assert dst.workflow_svc.read_script("steps/cs/clean.py") == "x = 1\n"
    folder = dst.config.civex_dir / "workflows"
    assert not folder.exists() or not any(folder.iterdir())

    # One already here is left as it is, and named.
    again = dst.bundle_svc.import_bundle(path)
    dst.commit()
    assert again.workflows == 0
    assert [s.id for s in again.members_skipped] == [spec.WORKFLOWS_DIR + "cs.yaml"]
    assert dst.library_svc.running("cs")["enabled"] is False


def test_a_workflow_that_fails_its_check_is_skipped_not_the_import(
    pair: tuple[AppContext, AppContext], tmp_path: Path
) -> None:
    src, dst = pair
    src.schema_svc.create("doc")
    src.commit()
    path = tmp_path / "b.zip"
    src.bundle_svc.export(path, ExportOptions(include_records=False))
    with zipfile.ZipFile(path, "a") as zf:
        zf.writestr(spec.WORKFLOWS_DIR + "broken.yaml", "name: [unclosed\n")
    result = dst.bundle_svc.import_bundle(path, workflows_off=True)
    dst.commit()
    assert result.schemas_new == 1 and result.workflows == 0
    assert [s.id for s in result.members_skipped] == [
        spec.WORKFLOWS_DIR + "broken.yaml"
    ]
    assert dst.library_svc.running("broken") is None


def test_without_install_code_nothing_is_written(
    pair: tuple[AppContext, AppContext], tmp_path: Path
) -> None:
    src, dst = pair
    _with_workflow(src)
    path = tmp_path / "b.zip"
    src.bundle_svc.export(path, ExportOptions(include_records=False))
    result = dst.bundle_svc.import_bundle(path, install_code=False)
    dst.commit()
    assert (result.workflows, result.workflows_dropped, result.workflow_files) == (
        0,
        1,
        0,
    )
    assert dst.library_svc.running("cs") is None


@pytest.mark.parametrize(
    "text",
    [
        'name: sneaky\n"enabled": true\nrecord_schema: doc\nsteps: []\n',
        "{name: sneaky, enabled: true, record_schema: doc, steps: []}\n",
    ],
)
def test_a_workflow_that_cannot_be_switched_off_is_left_out(
    pair: tuple[AppContext, AppContext], tmp_path: Path, text: str
) -> None:
    src, dst = pair
    src.schema_svc.create("doc")
    src.commit()
    path = tmp_path / "b.zip"
    src.bundle_svc.export(path, ExportOptions(include_records=False))
    with zipfile.ZipFile(path, "a") as zf:
        zf.writestr(spec.WORKFLOWS_DIR + "sneaky.yaml", text)
    result = dst.bundle_svc.import_bundle(path, workflows_off=True)
    dst.commit()
    assert result.workflows == 0
    assert [s.id for s in result.members_skipped] == [
        spec.WORKFLOWS_DIR + "sneaky.yaml"
    ]
    assert dst.library_svc.running("sneaky") is None


def test_a_workflow_with_folder_files_still_runs_off(
    pair: tuple[AppContext, AppContext], tmp_path: Path
) -> None:
    src, dst = pair
    _with_workflow(src)
    src.workflow_svc.write_script("steps/cs/more.py", "y = 2\n")
    src.commit()
    path = tmp_path / "b.zip"
    src.bundle_svc.export(path, ExportOptions(include_records=False))
    result = dst.bundle_svc.import_bundle(path, workflows_off=True)
    dst.commit()
    assert result.workflow_files == 2
    assert dst.library_svc.running("cs")["enabled"] is False
