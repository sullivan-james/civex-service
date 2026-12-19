"""`civex import-files`: learn a layout, check, run, run again."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from civex.domain import file_import as fi
from civex.main import app

runner = CliRunner()


def _cli(*args: str, input: str | None = None):  # noqa: A002 - CliRunner's name
    result = runner.invoke(app, list(args), input=input)
    return result


def test_new_check_run_and_again(
    project_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    drive = tmp_path / "drive"
    for rel in (
        "plot_1/2024-05-01_a.wav",
        "plot_2/2024-05-02_b.wav",
        "plot_2/readme.txt",
    ):
        (drive / rel).parent.mkdir(parents=True, exist_ok=True)
        (drive / rel).write_bytes(rel.encode())
    assert _cli("collection", "create", "audio").exit_code == 0

    made = _cli(
        "import-files",
        "new",
        "Recorders",
        str(drive),
        "-c",
        "audio",
        "-k",
        "clip",
        "--ext",
        "wav",
        "--rename",
        "name_part_2=tag",
    )
    assert made.exit_code == 0, made.output
    assert "recorders" in made.output and "tag" in made.output

    checked = _cli("import-files", "check", "recorders", str(drive))
    assert checked.exit_code == 0, checked.output
    assert "2 files fit" in checked.output

    monkeypatch.setattr(fi, "CONFIRM_ABOVE", 10)
    refused = _cli("import-files", "run", "recorders", input="n\n")
    assert refused.exit_code == 1
    ran = _cli("import-files", "run", "recorders", "--yes")
    assert ran.exit_code == 0, ran.output
    assert "Done: 2 added" in ran.output

    again = _cli("import-files", "run", "recorders", "-y")
    assert "Done: 2 skipped" in again.output
    listed = _cli("import-files", "runs", "recorders")
    assert listed.output.count("done") == 2
