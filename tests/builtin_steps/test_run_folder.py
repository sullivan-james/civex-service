"""One folder per workflow run: what a step writes there lives until the run
ends, and folders a crashed run left are removed once a day old."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from civex.workflows import run_folder as runtime


def test_the_executor_removes_the_run_folder_when_the_run_ends(ctx) -> None:
    from civex.workflows import executor
    from civex.workflows.definition import WorkflowDef
    from civex.workflows.workflow_context import WorkflowContext

    run_ctx = WorkflowContext(None, None, ctx)
    seen: list[Path] = []
    real = executor._run

    def spy(wf, c, *a):
        seen.append(c.run_dir)
        assert c.run_dir.is_dir()
        return real(wf, c, *a)

    executor._run = spy  # type: ignore[assignment]
    try:
        executor.run(WorkflowDef(format=2, name="wf", steps=[]), run_ctx)
    finally:
        executor._run = real  # type: ignore[assignment]
    assert seen and not seen[0].exists() and run_ctx.run_dir is None


def test_folders_a_crashed_run_left_are_removed_once_a_day_old(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CIVEX_RUNS_DIR", str(tmp_path / "runs"))
    old = runtime.new_run_dir()
    recent = runtime.new_run_dir()
    day_ago = time.time() - runtime.STALE_RUN_SECONDS - 60
    os.utime(old, (day_ago, day_ago))
    fresh = runtime.new_run_dir()
    assert not old.exists() and recent.exists() and fresh.exists()
