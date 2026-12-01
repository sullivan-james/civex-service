"""The editor lists a workflow's own files and edits them like any step script."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_a_workflows_files_are_listed_and_saved_as_scripts(client: TestClient) -> None:
    empty = client.get("/api/workflows/build/files").json()
    assert empty == {"folder": "steps/build/", "files": []}
    for path, text in {
        "steps/build/tools/make.py": "print(1)\n",
        "steps/build/requirements.txt": "rich\n",
        "steps/other/x.py": "no\n",
    }.items():
        assert (
            client.put(
                f"/api/workflows/scripts/{path}", json={"content": text}
            ).status_code
            == 200
        )
    listed = client.get("/api/workflows/build/files").json()
    assert listed["files"] == [
        "steps/build/requirements.txt",
        "steps/build/tools/make.py",
    ]
    got = client.get("/api/workflows/scripts/steps/build/tools/make.py").json()
    assert got["content"] == "print(1)\n"
    assert client.get("/api/workflows/bad name/files").status_code == 422
