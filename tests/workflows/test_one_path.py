"""There is one way a step runs and one way a workflow saves. Read from the
source, so a second way fails here whether or not anything uses it yet.

- A step is run only by `run_tasks`, called only by the executor; what runs
  tasks is the two runners named below.
- Records are written only by the Save step (through `RowSaver`) and by
  approving what a Save held (`review`), each through `WorkflowContext`, which
  goes through the record service.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

import civex

SRC = Path(civex.__file__).parent
STEPS = "workflows/builtins"


def _sources(under: str = "") -> Iterator[tuple[str, ast.AST]]:
    for path in sorted((SRC / under).rglob("*.py")):
        yield path.relative_to(SRC).as_posix(), ast.parse(path.read_text("utf-8"))


def _name(node: ast.AST) -> str:
    """`a.b.c` of a name or attribute; what it hangs from left out when a call."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_name(node.value)}.{node.attr}"
    return ""


def _uses(name: str, under: str = "") -> set[str]:
    """The files where `name` is read, as a name or as an attribute's end."""
    return {
        rel
        for rel, tree in _sources(under)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Name, ast.Attribute))
        and _name(node).split(".")[-1] == name
    }


def test_only_the_executor_has_tasks_run() -> None:
    assert _uses("run_tasks") == {"workflows/executor.py"}
    assert _uses("InProcess") == {"workflows/executor.py"}


def test_a_csv_is_read_in_one_place() -> None:
    # So one limit on a cell, and one way of saying it, holds everywhere.
    asked = {
        rel
        for rel, tree in _sources()
        for node in ast.walk(tree)
        if _name(node) in ("csv.reader", "csv.DictReader", "csv.field_size_limit")
        or (isinstance(node, ast.ImportFrom) and node.module == "csv")
    }
    assert asked == {"services/table_files.py"}


def test_only_the_known_runners_run_tasks() -> None:
    runners = {
        (rel, node.name)
        for rel, tree in _sources()
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef)
        and any(getattr(f, "name", None) == "run_tasks" for f in node.body)
    }
    assert runners == {
        ("workflows/contract.py", "StepRunner"),  # the protocol
        ("workflows/step_runner.py", "LocalStepRunner"),
        (f"{STEPS}/__init__.py", "InProcess"),
    }


#: Every file that can start a program, and why it isn't a step.
STARTS = {
    "workflows/step_runner.py",  # the one that runs steps
    "server/routers/terminal.py",  # a person's own shell (`pty.fork`), no run
    "_update_helper.py", "updates.py", "running.py", "fs_open.py",
    "desktop/tray.py", "desktop/windows.py", "services/index_jobs.py", "services/ssh_tunnel.py",
}  # fmt: skip


def test_only_the_step_runner_starts_a_steps_program() -> None:
    names = {
        "Popen", "popen", "fork", "forkpty", "posix_spawn", "posix_spawnp", "startfile",
        "create_subprocess_exec", "create_subprocess_shell", "ProcessPoolExecutor",
    }  # fmt: skip
    found = set()
    for rel, tree in _sources():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = _name(node.func)
            end = name.split(".")[-1]
            if end in names or name in ("os.system", "pty.spawn"):
                found.add(rel)
            if name.startswith(("os.exec", "os.spawn")):
                found.add(rel)
    assert found <= STARTS, found - STARTS
    # `run` waits for a short command of its own: docker, and what is installed.
    runs = {
        rel
        for rel, tree in _sources("workflows")
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and _name(node.func) == "subprocess.run"
    }
    assert runs == {"workflows/step_runner.py", "workflows/step_environment.py"}


#: Who may import a built-in's module, for what is not the step itself.
IMPORTS = {
    "records": {f"{STEPS}/__init__.py"},
    "value_from_filename": {f"{STEPS}/__init__.py"},
    # The names a pattern would match, shown while a workflow is written.
    "save": {f"{STEPS}/__init__.py", "server/routers/workflows.py"},
    # The spreadsheet import reads and saves rows as the steps do.
    "table": {f"{STEPS}/__init__.py", "services/import_service.py"},
    "rows": {
        f"{STEPS}/save.py",
        "services/import_service.py",
        "services/file_import_service.py",
    },
}


def test_a_built_in_step_is_called_only_as_a_task() -> None:
    """Its function is looked up in one table, in `InProcess`."""
    package = "civex.workflows.builtins"
    importers: dict[str, set[str]] = {}
    for rel, tree in _sources():
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert not any(a.name.startswith(package) for a in node.names), rel
            if not isinstance(node, ast.ImportFrom) or not node.module:
                continue
            if node.module == package:
                for alias in node.names:
                    if alias.name not in ("Call", "InProcess"):
                        importers.setdefault(alias.name, set()).add(rel)
            elif node.module.startswith(package):
                assert "step" not in {a.name for a in node.names}, rel
                importers.setdefault(node.module.split(".")[-1], set()).add(rel)
    assert importers == IMPORTS
    called = {
        rel
        for rel, tree in _sources()
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and node.attr == "step"
        and _name(node.value) in IMPORTS
    }
    assert called == {f"{STEPS}/__init__.py"}


#: The services the workflow code asks at all: none that writes records its own
#: way (imports, bundles, restores).
SERVICES = {
    "authority_svc", "collection_svc", "file_access_svc", "file_svc", "history_svc",
    "job_svc", "library_svc", "record_svc", "schema_svc", "sync_svc", "workflow_svc",
}  # fmt: skip


def test_no_other_service_is_asked() -> None:
    asked = {
        node.attr
        for _, tree in _sources("workflows")
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and node.attr.endswith("_svc")
    }
    assert asked == SERVICES


#: What the workflow code may ask of the record service, beside its own writes.
READS = {
    "count_records",
    "find",
    "find_by_schema",
    "get",
    "get_many",
    "patched_data",
    "query_records_page",
    "recently_changed",
    "stream_records",
    "text_search",
    "collect_fields",  # the schema service's, by the same short name
}


def test_no_command_but_the_record_ones_writes_records() -> None:
    """The person's own `civex record` commands (and the demo project) write as
    themselves; a workflow's commands never do, nor a step's (`test_step_cli`)."""
    writes = {"add", "update", "delete", "delete_all"}
    writers = {
        rel
        for rel, tree in _sources("cli")
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and node.attr in writes
        and _name(node.value).endswith("record_svc")
    }
    writers |= {r for n in ("RowSaver", "create_record") for r in _uses(n, "cli")}
    assert writers == {"cli/record.py", "cli/demo.py"}


def test_only_the_context_writes_records_and_only_through_the_service() -> None:
    asked: dict[str, set[str]] = {}
    for rel, tree in _sources("workflows"):
        named = {
            "svc"
            for node in ast.walk(tree)
            if isinstance(node, ast.Assign) and _name(node.value).endswith("record_svc")
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                on = _name(node.value).split(".")[-1]
                if on in {"record_svc", *named}:
                    asked.setdefault(node.attr, set()).add(rel)
                # Never past the service: no repository, session or SQL.
                assert node.attr not in ("record_repo", "_session"), rel
            if isinstance(node, ast.Assign) and _name(node.value).endswith(
                "record_svc"
            ):
                # Its one other name, so what is asked of it is seen above.
                assert [_name(t) for t in node.targets] == ["svc"], rel
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [a.name for a in node.names]
                for module in [getattr(node, "module", None) or "", *names]:
                    past = module.startswith(("civex.repositories", "sqlalchemy"))
                    assert not past, rel
    writes = {name: where for name, where in asked.items() if name not in READS}
    assert writes == {
        "add": {"workflows/workflow_context.py"},
        "update": {"workflows/workflow_context.py"},
        "add_made_up": {"workflows/host.py"},  # a trial's record, rolled back
    }


def test_only_save_and_approving_a_save_write_through_the_context() -> None:
    writers = {
        name: _uses(name, "workflows") for name in ("create_record", "patch_record")
    }
    assert writers == {
        "create_record": {f"{STEPS}/rows.py", "workflows/review.py"},
        "patch_record": {f"{STEPS}/rows.py", "workflows/review.py"},
    }
    assert _uses("RowSaver", "workflows") == {f"{STEPS}/save.py"}
    assert _uses("keep_file", "workflows") == {f"{STEPS}/save.py"}
