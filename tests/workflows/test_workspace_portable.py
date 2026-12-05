"""The workspace writer must work where `os` has no O_NOFOLLOW (Windows): a workflow run there
failed with "module 'os' has no attribute 'O_NOFOLLOW'"."""

import importlib
import os

from civex.workflows import workspace


def test_workspace_imports_and_writes_without_o_nofollow(monkeypatch, tmp_path):
    monkeypatch.delattr(os, "O_NOFOLLOW", raising=False)
    monkeypatch.setattr(
        os, "O_BINARY", 0, raising=False
    )  # as on Windows, where it exists
    try:
        reloaded = importlib.reload(workspace)
        assert reloaded._NO_FOLLOW == 0
        # the open flags the writers use are built without touching os.O_NOFOLLOW
        flags = (
            os.O_WRONLY
            | os.O_CREAT
            | os.O_TRUNC
            | reloaded._NO_FOLLOW
            | reloaded._BINARY
        )
        fd = os.open(tmp_path / "f", flags, 0o644)
        os.close(fd)
    finally:
        monkeypatch.undo()
        importlib.reload(workspace)
