"""The workflow format: a command step is a name, one `run:` line and its
`files:`; per-place setup sits beside the shared steps (`setup.hub`: a base
image and lines); a built-ins-only workflow needs no
setup and runs anywhere. Old custom-code forms are refused with a short
message."""

from __future__ import annotations

import pytest

from civex.workflows.definition import (
    MULTI_LINE_RUN_MESSAGE,
    can_run_in,
    effective_run,
    parse_workflow,
)

BUILTINS_ONLY = """
name: tidy
steps:
  - id: read
    plugin: civex.table@1
    inputs: {files: __record__.attachment}
  - id: save
    plugin: civex.set_fields@1
    config: {field: title}
    inputs: {value: read.table}
"""

PINNED = "rocker/r-ver@sha256:" + "a" * 64


def _wf(text: str):
    return parse_workflow(text)


def test_built_ins_only_needs_no_setup_and_runs_anywhere() -> None:
    wf = _wf(BUILTINS_ONLY)
    assert wf.setup is None and wf.hub_setup is None
    assert wf.places == ["hub", "computers"]
    assert can_run_in(wf, "server")


def test_a_command_step_with_hub_setup_runs_on_the_hub() -> None:
    wf = _wf(f"""
name: fit
setup:
  hub:
    image: {PINNED}
    commands:
      - R -e 'install.packages("jsonlite")'
steps:
  - id: fit
    run: Rscript fit.R
    files: [attachment]
""")
    assert wf.places == ["hub", "computers"]
    run = effective_run(wf, wf.steps[0].run)
    assert run.image == PINNED
    assert run.setup == ["R -e 'install.packages(\"jsonlite\")'"]
    assert run.files == ["attachment"]


def test_commands_without_hub_setup_run_on_computers_only() -> None:
    wf = _wf("""
name: fit
steps:
  - id: fit
    run: python fit.py
""")
    assert wf.places == ["computers"]
    assert not can_run_in(wf, "server")


def test_resources_stay_in_needs() -> None:
    wf = _wf("""
name: fit
needs:
  resources: {cpu: 1, memory: 512m}
steps:
  - id: fit
    plugin: civex.set_fields@1
    config: {field: title, value: x}
""")
    assert wf.resources.cpu == 1


def test_a_multi_line_run_is_refused() -> None:
    with pytest.raises(ValueError, match="Put the commands in a file"):
        _wf("""
name: fit
steps:
  - id: fit
    run: |
      Rscript a.R
      Rscript b.R
""")
    assert "Rscript analysis.R" in MULTI_LINE_RUN_MESSAGE


@pytest.mark.parametrize("key", ["image", "env", "cache", "children"])
def test_old_workflow_keys_are_refused(key: str) -> None:
    with pytest.raises(ValueError, match=key):
        _wf(f"""
name: fit
{key}: x
steps:
  - id: fit
    run: python fit.py
""")


@pytest.mark.parametrize(
    "extra", ["image: x", "setup: [a]", "env: {A: b}", "working-directory: a"]
)
def test_old_step_keys_are_refused(extra: str) -> None:
    with pytest.raises(ValueError):
        _wf(f"""
name: fit
steps:
  - id: fit
    run: python fit.py
    {extra}
""")


def test_a_setup_line_is_one_line() -> None:
    with pytest.raises(ValueError):
        _wf(f"""
name: fit
setup:
  hub:
    image: {PINNED}
    commands: ["apt-get update\\napt-get install -y r-base"]
steps:
  - id: fit
    run: Rscript fit.R
""")


def test_an_unknown_place_is_refused() -> None:
    with pytest.raises(ValueError):
        _wf("""
name: fit
setup:
  laptop: {commands: [a]}
steps:
  - id: fit
    run: python fit.py
""")


def test_a_dumped_workflow_validates_again() -> None:
    """A save that edits the model dumps it and validates the dump: a built-in
    step (`run: None`) and a `run:` step (its block) both come back the same."""
    from civex.workflows.definition import parse_workflow

    wf = parse_workflow(
        "name: t\nsteps:\n"
        "  - id: a\n    plugin: civex.set_fields@1\n    config: {fields: {x: 1}}\n"
        "  - id: b\n    run: python x.py\n    files: [f]\n"
    )
    assert type(wf).model_validate(wf.model_dump(by_alias=True)) == wf


def test_a_file_with_the_old_computer_setup_still_reads() -> None:
    wf = _wf(f"""
name: fit
setup:
  hub:
    image: {PINNED}
    commands: [pip install pandas]
  computer:
    commands: [pip install pandas]
steps:
  - id: fit
    run: python fit.py
""")
    assert wf.hub_setup is not None and wf.hub_setup.commands == ["pip install pandas"]
