"""A workflow's `run.script` files travel with it through the library, so a host
with no project folder can run the step; a device keeps running from files."""

from __future__ import annotations


import pytest

from civex.domain.exceptions import ValidationError
from civex.domain.library import (
    ABSENT,
    DIFFERENT,
    SAME,
    SCRIPT,
    WORKFLOW,
    LibraryItemDTO,
    name_problem,
    sha256_of,
)
from civex.workflows.workflow_context import WorkflowContext
from civex.testing.peers import connect, device
from civex.workflows.ports import PortStore
from civex.workflows.workspace import checked_out

_WF = """\
format: 2
name: clean
steps:
  - id: s
    run: python3 steps/clean/clean.py
"""

_SCRIPT = "print('hi')\n"


@pytest.fixture()
def laptop(project, authority):
    d = device(project, authority, "laptop")
    connect(d)
    authority.device_keys.allow_publish("laptop", True)
    authority.sync_svc.set_library("all")
    authority.commit()
    return d


def _write_script(ctx, text: str = _SCRIPT) -> None:
    path = ctx.config.civex_dir / "steps" / "clean.py"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_script_paths_are_checked_like_a_publish() -> None:
    assert name_problem(SCRIPT, "steps/clean.py") is None
    for bad in ("../x.py", "/etc/x", "a//b", ".hidden/x.py", "a/../b", ""):
        assert name_problem(SCRIPT, bad), bad


_SHELL_WF = """\
format: 2
name: build
steps:
  - id: s
    run: python tools/make.py
"""


def test_a_workflows_own_files_travel_with_it_and_are_pinned(
    authority, laptop, monkeypatch, tmp_path
):
    folder = laptop.config.civex_dir / "steps" / "build"
    (folder / "tools").mkdir(parents=True)
    (folder / "tools" / "make.py").write_text("print('v1')\n")
    (folder / "requirements.txt").write_text("rich\n")
    (folder / "blob.bin").write_bytes(b"\xff\xfe")  # not text: carried by hash
    laptop.workflow_svc.save("build", _SHELL_WF)
    result = laptop.library_svc.publish(WORKFLOW, "build")
    assert sorted(i.name for i in result.items) == [
        "build",
        "steps/build/blob.bin",
        "steps/build/requirements.txt",
        "steps/build/tools/make.py",
    ]
    files = authority.library_svc.workflow_files("build")
    assert files["steps/build/tools/make.py"] == "print('v1')\n"
    # the workspace a host checks out: the folder's files, prefix taken off
    store = PortStore(tmp_path / "store")

    def paths(app_ctx) -> list[str]:
        wf_ctx = WorkflowContext(record=None, dataset=None, _app_ctx=app_ctx)
        entries, _ = checked_out("build", *wf_ctx.folder_files("build"), store)
        return [e["path"] for e in entries]

    assert paths(laptop) == [
        "blob.bin",
        "requirements.txt",
        "tools/make.py",
    ]  # the folder here
    monkeypatch.setattr("civex.domain.features.workflows_in_library", lambda _f: True)
    assert paths(authority) == [
        "blob.bin",
        "requirements.txt",
        "tools/make.py",
    ]  # the library
    # a later version of a file is a later version; the workflow pins it
    (folder / "tools" / "make.py").write_text("print('v2')\n")
    laptop.library_svc.publish(WORKFLOW, "build")
    assert authority.library_svc.workflow_files("build")[
        "steps/build/tools/make.py"
    ] == ("print('v2')\n")


def test_a_file_that_is_not_text_is_published_by_hash_and_installed_back(
    authority, laptop
):
    """The bytes go up by hash before the item (which holds path, hash and size), and an
    install writes them back a chunk at a time with the hash checked."""
    import hashlib

    folder = laptop.config.civex_dir / "steps" / "build"
    folder.mkdir(parents=True)
    jar = b"PK\x03\x04\x00" + bytes(range(256)) * 300
    (folder / "tool.jar").write_bytes(jar)
    laptop.workflow_svc.save("build", _SHELL_WF)
    result = laptop.library_svc.publish(WORKFLOW, "build")
    item = next(i for i in result.items if i.name == "steps/build/tool.jar")
    assert (
        item.binary
        and item.size == len(jar)
        and item.sha256 == hashlib.sha256(jar).hexdigest()
    )
    assert authority.file_svc.exists(item.sha256)  # in the authority's store, by hash
    assert authority.library_svc.workflow_binaries("build")["steps/build/tool.jar"][
        "size"
    ] == len(jar)
    (folder / "tool.jar").unlink()
    laptop.workflow_svc.delete(
        "build", force=True
    )  # absent here: an install writes it all
    laptop.library_svc.install(WORKFLOW, "build", replace=True)
    assert (folder / "tool.jar").read_bytes() == jar


def _publish_build(laptop, text: str = "print('v1')\n") -> None:
    tools = laptop.config.civex_dir / "steps" / "build" / "tools"
    tools.mkdir(parents=True, exist_ok=True)
    (tools / "make.py").write_text(text)
    if laptop.workflow_svc.find_path("build") is None:
        laptop.workflow_svc.save("build", _SHELL_WF)
    laptop.library_svc.publish(WORKFLOW, "build")


@pytest.fixture()
def phone(project, authority):
    d = device(project, authority, "phone")
    connect(d)
    return d


def test_the_plan_names_every_file_and_command_before_anything_is_written(
    authority, laptop, phone
):
    _publish_build(laptop)
    plan = phone.library_svc.plan_install(WORKFLOW, "build")
    assert plan.commands == ["python tools/make.py"]
    [file] = plan.files
    assert (file.path, file.version, file.here, file.keep, file.published_by) == (
        "_civex/steps/build/tools/make.py",
        1,
        ABSENT,
        False,
        "laptop",
    )
    assert file.sha256 == sha256_of("print('v1')\n")
    assert any("only if you trust" in w for w in plan.warnings)
    made = phone.config.civex_dir / "steps" / "build" / "tools" / "make.py"
    assert not made.exists()
    phone.library_svc.install(WORKFLOW, "build")
    assert made.read_bytes() == b"print('v1')\n"
    assert [
        f.here for f in phone.library_svc.plan_install(WORKFLOW, "build").files
    ] == [SAME]


def test_only_the_versions_a_workflow_was_published_with_are_installed(
    authority, laptop, phone
):
    _publish_build(laptop)
    # Later, on their own: a newer version of its file, and one more file.
    late = [
        LibraryItemDTO.of(SCRIPT, "steps/build/tools/make.py", "print('late')\n"),
        LibraryItemDTO.of(SCRIPT, "steps/build/extra.py", "print('extra')\n"),
    ]
    authority.library_svc.accept(None, late)
    authority.commit()
    plan = phone.library_svc.plan_install(WORKFLOW, "build")
    assert [(f.name, f.version) for f in plan.files] == [
        ("steps/build/tools/make.py", 1)
    ]
    assert any("steps/build/extra.py is not installed" in w for w in plan.warnings)
    phone.library_svc.install(WORKFLOW, "build")
    folder = phone.config.civex_dir / "steps" / "build"
    assert (folder / "tools" / "make.py").read_text() == "print('v1')\n"
    assert not (folder / "extra.py").exists()


def test_a_file_of_yours_stays_and_the_plan_says_so(authority, laptop, phone):
    _publish_build(laptop)
    mine = phone.config.civex_dir / "steps" / "build" / "tools" / "make.py"
    mine.parent.mkdir(parents=True)
    mine.write_text("print('mine')\n")
    plan = phone.library_svc.install(WORKFLOW, "build")
    assert [(f.here, f.keep) for f in plan.files] == [(DIFFERENT, True)]
    assert any("is different here and stays" in w for w in plan.warnings)
    assert mine.read_text() == "print('mine')\n"


def test_a_version_no_longer_there_or_with_another_hash_is_refused(
    authority, laptop, phone, monkeypatch
):
    _publish_build(laptop)
    real = phone.library_svc._library
    changed = LibraryItemDTO.of(SCRIPT, "steps/build/tools/make.py", "print('no')\n")

    class Other:
        def __getattr__(self, name):
            return getattr(real(), name)

        def item(self, kind, name, version=None):
            return changed if kind == SCRIPT else real().item(kind, name, version)

    monkeypatch.setattr(phone.library_svc, "_library", Other)
    with pytest.raises(ValidationError, match="damaged"):
        phone.library_svc.install(WORKFLOW, "build")
    assert not (phone.config.civex_dir / "steps" / "build" / "tools").exists()
    monkeypatch.undo()
    authority.library_svc.withdraw(
        None, SCRIPT, "steps/build/tools/make.py", 1, force=True
    )
    authority.commit()
    plan = phone.library_svc.plan_install(WORKFLOW, "build")
    assert plan.blocked and "no longer in the library" in plan.blocked[0]


def test_the_command_line_shows_the_code_and_asks_for_trust(
    authority, laptop, phone, monkeypatch
):
    from typer.testing import CliRunner

    from civex.cli import library as cli

    monkeypatch.setattr(cli, "_ctx", lambda: phone)
    _publish_build(laptop)
    said_no = CliRunner().invoke(cli.app, ["install", "workflow", "build"], input="n\n")
    shown = " ".join(said_no.output.split())
    assert "python tools/make.py" in shown and "Do you trust this" in shown
    assert said_no.exit_code == 1 and phone.workflow_svc.find_path("build") is None
    said_yes = CliRunner().invoke(
        cli.app, ["install", "workflow", "build"], input="y\n"
    )
    assert said_yes.exit_code == 0, said_yes.output
    assert phone.workflow_svc.find_path("build") is not None


def test_every_command_is_found_and_control_characters_are_shown():
    from civex.cli.library import _plain
    from civex.workflows.definition import commands_in_text

    text = "a: &a {run: one}\nenvironment: {setup: [pip x, apt y]}\nsteps: [*a, *a, {run: two}]\n"
    assert sorted(commands_in_text(text)) == ["apt y", "one", "pip x", "two"]
    assert commands_in_text("{") == []
    assert _plain("rm x\x1b[2K\u202e") == "rm x\ufffd[2K\ufffd"
