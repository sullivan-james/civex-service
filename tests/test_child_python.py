"""Every Python civex starts imports installed packages only, whatever is in
the folder it is started in (`processes.python_command`)."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import civex
from civex import launcher, running, updates
from civex.cli import update as cli_update
from civex.desktop import windows
from civex.processes import python_command
from civex.services import index_jobs

# Bound here: the fixtures replace it in the module.
from civex.services.index_jobs import start_background_upkeep

SOURCE = Path(civex.__file__).parent
LAUNCHER = SOURCE.parents[1] / "desktop-launcher" / "civex_launcher.py"

#: Where `sys.executable` is named without starting a Python: (file, function).
NOT_STARTED = {
    ("processes.py", "python_command"),  # the helper itself
    ("updates.py", "_start_helper"),  # its base interpreter, given to the helper
    ("desktop/windows.py", "spawn_command"),  # given to the helper, or frozen
    ("launcher.py", "_command"),  # frozen: the app's own program
    ("workflows/step_runner.py", "_start"),  # the first line of a step's `civex`
    ("civex_launcher.py", "record_where"),  # written down, for `civex update`
}
_SHELLS = {"sh", "bash", "shell"}


def _name(node: ast.AST) -> object:
    if isinstance(node, ast.Constant):
        return node.value
    return node.id if isinstance(node, ast.Name) else None


def _bypasses(tree: ast.AST, file: str) -> list[str]:
    """Places that name the interpreter, or build a command with `-m` or `-c`,
    outside the helper."""
    found: list[str] = []

    def visit(node: ast.AST, function: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node.name
        interpreter = (
            isinstance(node, ast.Attribute)
            and node.attr in ("executable", "_base_executable")
            or isinstance(node, ast.Constant)
            and node.value == "_base_executable"
        )
        if interpreter and (file, function) not in NOT_STARTED:
            found.append(f"{file}:{node.lineno} ({function}): the interpreter")  # type: ignore[attr-defined]
        if isinstance(node, (ast.List, ast.Tuple)) and node.elts:
            words = [_name(e) for e in node.elts]
            if {"-m", "-c"} & set(words[1:]) and words[0] not in _SHELLS:
                found.append(f"{file}:{node.lineno} ({function}): a command")
        for child in ast.iter_child_nodes(node):
            visit(child, function)

    visit(tree, "")
    return found


def test_every_python_is_started_through_the_helper() -> None:
    files = {p.relative_to(SOURCE).as_posix(): p for p in SOURCE.rglob("*.py")}
    if LAUNCHER.exists():
        files[LAUNCHER.name] = LAUNCHER
    found = [
        line
        for name, path in sorted(files.items())
        for line in _bypasses(ast.parse(path.read_text("utf-8")), name)
    ]
    assert not found, "start Python with processes.python_command: " + "; ".join(found)


@pytest.mark.parametrize(
    "code",
    [
        "def f():\n    run([sys.executable, 'x.py'])",
        "def f():\n    run([python, '-m', 'civex.main'])",
        "def f():\n    run([str(exe), '-c', 'pass'])",
        "def f():\n    run([getattr(sys, '_base_executable'), 'x.py'])",
    ],
)
def test_the_check_sees_a_command_that_goes_round_it(code: str) -> None:
    assert _bypasses(ast.parse(code), "new.py")


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project folder that has files named like modules civex imports."""
    root = tmp_path / "project"
    root.mkdir()
    for name in ("csv", "json", "typer", "pip", "webview", "packaging", "structlog"):
        (root / f"{name}.py").write_text(
            f"open({str(tmp_path / 'imported')!r}, 'w').write({name!r})\n"
            "raise SystemExit(3)\n",
            "utf-8",
        )
    monkeypatch.chdir(root)
    # This checkout, by its whole path, as an installed civex would be found.
    monkeypatch.setenv("PYTHONPATH", str(SOURCE.parent))
    monkeypatch.delenv("PYTHONSAFEPATH", raising=False)
    return root


def _nothing_imported(folder: Path) -> bool:
    return not (folder.parent / "imported").exists()


def test_files_in_the_folder_are_not_imported(folder: Path) -> None:
    done = subprocess.run(
        python_command("-c", "import csv, json, typer; print(csv.__file__)"),
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    assert str(folder) not in done.stdout and _nothing_imported(folder)


def test_the_updater_s_own_questions(folder: Path) -> None:
    updates.installed_version()
    assert isinstance(cli_update.installed_missing_requirements(), list)
    assert _nothing_imported(folder)


@pytest.mark.parametrize("what", ["shortcut", "restart", "pip"])
def test_commands_that_start_civex_or_pip(folder: Path, what: str) -> None:
    record = running.Running(
        **{
            **{f: "" for f in running.Running.__dataclass_fields__},
            "prefix": sys.prefix,
            "argv": ["serve", "--open"],
        }
    )
    command = {
        "shortcut": launcher._command,
        "restart": lambda: running.start_command(record),
        "pip": lambda: updates.upgrade_command("pip", target="0"),
    }[what]()
    # The same command, asked only for its help.
    at = command.index("-m") + 2
    done = subprocess.run([*command[:at], "--help"], capture_output=True, text=True)
    assert _nothing_imported(folder), done.stderr


def test_a_new_window(folder: Path) -> None:
    command = windows.spawn_command(folder, platform="linux", frozen=False)
    at = command.index("-m")
    # The window's own flags and folder, importing what it imports first.
    subprocess.run([*command[:at], "-c", "import json, structlog"], check=True)
    assert _nothing_imported(folder)


def test_index_upkeep_in_the_background(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[list[str]] = []
    with monkeypatch.context() as patched:
        patched.setattr(
            index_jobs.subprocess, "Popen", lambda cmd, **kw: started.append(cmd)
        )
        start_background_upkeep(folder, folder / "_civex")
    at = started[0].index("-m") + 2
    subprocess.run([*started[0][:at], "--help"], capture_output=True)
    assert _nothing_imported(folder)


def test_the_update_helper_s_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[list[str]] = []
    monkeypatch.setattr(
        updates.subprocess, "Popen", lambda cmd, **kw: started.append(cmd)
    )
    monkeypatch.setattr(updates, "result_path", lambda: tmp_path / "r.json")
    updates.update_after_exit(False, "9.9")
    helper = started[0]
    assert helper[1] == "-I"
    plan = json.loads(Path(helper[-1]).read_text("utf-8"))
    assert plan["version"][1] == "-P"


def test_serve_reload_starts_its_worker_the_same_way(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """uvicorn starts that Python itself, so it is told by the environment."""
    import uvicorn
    from typer.testing import CliRunner

    from civex.main import app

    monkeypatch.setenv("PYTHONSAFEPATH", "")
    monkeypatch.setenv("CIVEX_LOG_LEVEL", "INFO")
    monkeypatch.chdir(tmp_path)
    seen: list[str | None] = []
    monkeypatch.setattr(
        uvicorn, "run", lambda *a, **k: seen.append(os.environ.get("PYTHONSAFEPATH"))
    )
    result = CliRunner().invoke(app, ["serve", "--reload"])
    assert seen == ["1"], result.output
