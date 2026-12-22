"""Files a step gets that are only on the server this project follows.

A device synced to a server can hold records whose files another device added
and this one hasn't downloaded yet. A run downloads the ones a step gets just
before it runs, through the same fetch as opening a file; a test
(`trial.try_workflow`) changes nothing without asking, so it stops and says
which they are, and the person chooses to download them.

On a host nothing changes: it follows no server, so a file is in its store or
not on the host yet, and there is nothing to download it from."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from civex.domain.exceptions import StepExecutionError

if TYPE_CHECKING:
    from civex.context import AppContext
    from civex.workflows.workflow_context import WorkflowContext


def bring(ctx: WorkflowContext, files: Iterable[dict[str, Any]]) -> None:
    """Have the stored files `files` (`{sha256, path, size}`) on this machine
    where they can be: those only on the server are downloaded, or, in a trial,
    named on `ctx.files_not_here` and an error."""
    app = ctx._app_ctx
    if not app.sync_svc.fetches_files:
        return
    asked = {
        f["sha256"]: {
            "sha256": f["sha256"],
            "filename": PurePosixPath(f["path"]).name,
            "size": f.get("size"),
        }
        for f in files
    }
    have = app.file_svc.exists_many(asked)
    away = {s: f for s, f in asked.items() if s not in have}
    if not away:
        return
    if ctx.trial_scope is None:
        _download(app, away)
        return
    ctx.files_not_here = list(away.values())
    n, first = len(away), ctx.files_not_here[0]["filename"]
    raise StepExecutionError(
        f"{first} isn't on this computer."
        if n == 1
        else f"{n} files aren't on this computer.",
        kind="files_not_here",
    )


def _download(app: AppContext, away: dict[str, dict[str, Any]]) -> None:
    """Download `away`, saying so in the run's log (stdout). Commits what
    arrived. A file that can't come is left out, said in the log: the step
    that needs it says why it can't have it."""
    from civex.domain.sync import SyncError

    for f in away.values():
        print(f"Downloading {f['filename']} from the server")
    try:
        report = app.sync_svc.fetch_files(shas=list(away))
    except SyncError as e:
        print(f"The server can't be reached to download them: {e}")
        return
    app.commit()
    absent = set(report.absent)
    if not absent:
        return
    why = app.sync_svc.not_here_reasons(sorted(absent))
    for sha, f in away.items():
        if sha in absent:
            reason, _ = why.get(sha, ("It isn't on the server yet.", ""))
            print(f"{f['filename']} couldn't be downloaded: {reason}")
