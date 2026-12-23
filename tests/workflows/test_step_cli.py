"""The `civex` command a step runs (`workflows.step_cli`): that it only reads,
and what it does with what a host answers."""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from civex.workflows import step_cli
from civex.workflows.step_sdk import CLI_PATH, sdk_files

RID = "0" * 32
Host = Callable[[Callable[[dict[str, Any]], list[Any]]], list[dict[str, Any]]]


def _verbs(p: argparse.ArgumentParser, under: str = "") -> set[str]:
    subs = [a for a in p._actions if isinstance(a, argparse._SubParsersAction)]
    if not subs:
        return {under.strip()}
    return {v for n, c in subs[0].choices.items() for v in _verbs(c, f"{under} {n}")}


def test_a_step_has_no_verb_that_changes_records() -> None:
    # What a step gives is what it leaves in out/, and civex/save saves it. A verb
    # added here must only read, as these do (`test_step_find` holds the host to it).
    assert _verbs(step_cli.parser()) == {"records find", "records get", "file get"}


@pytest.fixture
def host(monkeypatch, capsys) -> Iterator[Host]:
    """A host answering each request with the lines `answer(request)` gives;
    what it was asked is what `host(answer)` returns."""
    import tempfile

    with tempfile.TemporaryDirectory(prefix="cvx-", dir="/tmp") as folder:
        path = str(Path(folder, "s"))
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(path)
        server.listen(4)
        monkeypatch.setenv("CIVEX_SOCKET", path)

        def start(answer: Callable[[dict[str, Any]], list[Any]]) -> list[Any]:
            asked: list[dict[str, Any]] = []

            def loop() -> None:
                while True:
                    try:
                        conn, _ = server.accept()
                    except OSError:
                        return
                    with conn, conn.makefile("rb") as f:
                        asked.append(json.loads(f.readline()))
                        lines = [json.dumps(x) + "\n" for x in answer(asked[-1])]
                        conn.sendall("".join(lines).encode())

            threading.Thread(target=loop, daemon=True).start()
            return asked

        yield start
        server.close()


def test_find_asks_for_pages_until_its_limit(host, monkeypatch, capsys) -> None:
    monkeypatch.setattr(step_cli, "MAX_PAGE", 2)

    def answer(req: dict[str, Any]) -> list[Any]:
        at, n = int(req["cursor"] or 0), req["limit"]
        found = [{"id": f"r{i}"} for i in range(at, at + n)]
        return [*found, {"v": 1, "ok": True, "count": n, "next": str(at + n)}]

    asked = host(answer)
    find = "records find doc --where a=1 -w b=x -n 5 --fields a,b"
    assert step_cli.main(find.split()) == 0
    found = [json.loads(x)["id"] for x in capsys.readouterr().out.splitlines()]
    assert found == [f"r{i}" for i in range(5)]
    assert [(r["limit"], r["cursor"]) for r in asked] == [(2, None), (2, "2"), (1, "4")]
    assert asked[0] == {
        "v": 1, "op": "find", "schema": "doc", "where": ["a=1", "b=x"],
        "fields": ["a", "b"], "limit": 2, "cursor": None,
    }  # fmt: skip


@pytest.mark.parametrize(
    "error, said",
    [("no such schema", "no such schema"), ("unknown request 'x'", "older civex")],
)
@pytest.mark.parametrize(
    "ask", ["records find doc", f"records get {RID}", f"file get {RID} att"]
)
def test_a_hosts_refusal_is_said(host, capsys, ask, error, said) -> None:
    host(lambda req: [{"v": 1, "ok": False, "error": error}])
    assert step_cli.main(ask.split()) == 1
    assert said in capsys.readouterr().err


def test_a_file_over_the_most_is_not_fetched(host, capsys, tmp_path) -> None:
    big = {"size": step_cli.MAX_FILE_BYTES + 1, "sha256": "a" * 64, "length": 0}
    asked = host(lambda req: [{"v": 1, "ok": True, **big}])
    to = tmp_path / "x"
    assert step_cli.main(["file", "get", RID, "att", "--to", str(to)]) == 1
    assert "the most a step may fetch" in capsys.readouterr().err
    assert len(asked) == 1 and not list(tmp_path.iterdir())


def test_it_is_staged_as_one_file_that_needs_only_python(tmp_path) -> None:
    (path,) = sdk_files()
    assert path == CLI_PATH
    script = tmp_path / "civex"
    script.write_bytes(sdk_files()[path])
    ran = subprocess.run(
        [sys.executable, "-I", "-S", str(script), "records", "find", "doc"],
        capture_output=True,
        text=True,
        env={k: v for k, v in os.environ.items() if k != "CIVEX_SOCKET"},
    )
    assert ran.returncode == 1 and "needs `lookups: true`" in ran.stderr
