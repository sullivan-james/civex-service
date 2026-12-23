"""The task document: the one description of a step to run, the same for every
runner, and this machine's runner (`LocalStepRunner.run_tasks`)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from civex.domain.exceptions import StepContractError
from civex.workflows import contract, host, ports
from civex.workflows.definition import WorkflowDef
from civex.workflows.interface import Slot
from civex.workflows.step_runner import LocalStepRunner, dockerfile
from civex.workflows.workspace import checked_out
from workflows.tasks import read_rows

GOLDEN = Path(contract.__file__).with_name("golden_task.json")

COMMAND = "sh count.sh"
SCRIPT = """\
set -e
test "$(cat in/best.txt)" = 42
cut -d, -f1 in/votes.csv > names.txt
cat in/clips/deep/b.txt in/clips/a.txt >> names.txt
tools/lines names.txt > out/lines.txt
mkdir out/kept && cp in/clips/a.txt out/kept/
echo n > out/totals.csv
wc -l < in/votes.csv | tr -d ' ' >> out/totals.csv
printf 'name,dtype\\nn,integer\\n' > out/totals.types.csv
"""


def _golden(root: Path) -> tuple[dict, dict[str, str]]:
    """The golden document and its files, built the way a run builds one."""
    side = root / "side"
    (side / "clips" / "deep").mkdir(parents=True)
    (side / "clips" / "a.txt").write_text("one\n")
    (side / "clips" / "deep" / "b.txt").write_text("two\n")
    ports.write_table(
        side / "votes.csv",
        {"name": "string", "ok": "boolean", "day": "date"},
        [
            {"name": "Ada", "ok": True, "day": "2024-01-05"},
            {"name": "Bo", "ok": None, "day": None},
        ],
    )
    ports.write_value(side / "best.txt", "42")
    store = ports.PortStore(root / "store")
    gets = {}
    for name, kind in (("votes", "table"), ("clips", "files"), ("best", "value")):
        gets[name] = ports.read_port(side, name, kind)
        store.put(side, gets[name])
    files, left = checked_out(
        "golden",
        {
            "steps/golden/count.sh": SCRIPT,
            "steps/golden/tools/lines": "#!/bin/sh\nwc -l < \"$1\" | tr -d ' '\n",
        },
        {},
        store,
    )
    assert not left
    wf = WorkflowDef.model_validate(
        {
            "format": 2,
            "name": "golden",
            "environment": {
                "image": "debian:12-slim",
                "layers": ["apt-get update", "apt-get install -y jq"],
            },
            "permissions": {"network": {"setup": ["deb.debian.org"], "steps": "none"}},
            "needs": {"resources": {"cpu": 1, "memory": "512m", "scratch": "1g"}},
            "steps": [{"id": "count", "run": COMMAND}],
        }
    )
    doc = contract.task_doc(
        wf,
        "count",
        COMMAND,
        gets=gets,
        gives=[
            Slot(name="lines", kind="value"),
            Slot(name="kept", kind="files"),
            Slot(name="totals", kind="table"),
            Slot(name="extra", kind="files", required=False),
        ],
        files=files,
        store=store,
        timeout=60.0,
        run_id="00000000-0000-0000-0000-000000000001",
        chunk=1,
    )
    shas = {i["sha256"] for i in doc["inputs"]}
    return doc, {s: store.path(s).read_text("utf-8") for s in sorted(shas)}


def test_the_golden_task_is_what_civex_builds(tmp_path) -> None:
    """A runner's tests (a host's too) run this one: when it changes, so must
    they. Rewrite it with CIVEX_WRITE_GOLDEN=1."""
    doc, files = _golden(tmp_path)
    text = json.dumps({"task": doc, "files": files}, indent=1, sort_keys=True) + "\n"
    if os.environ.get("CIVEX_WRITE_GOLDEN"):
        GOLDEN.write_text(text, encoding="utf-8")
    assert GOLDEN.read_text("utf-8") == text
    task, kept = host.golden_task()
    assert task == doc and {k: v.decode() for k, v in kept.items()} == files


def test_a_document_says_nothing_of_the_machine(tmp_path) -> None:
    a, _ = _golden(tmp_path / "a")
    b, _ = _golden(tmp_path / "b")
    assert a == b
    assert str(tmp_path) not in json.dumps(a)


def _desk(root: Path, files: dict[str, bytes], lookups=None) -> contract.Desk:
    store = ports.PortStore(root / "blobs")
    for data in files.values():
        store.put_bytes(data)
    return contract.Desk(root / "tasks", store.path, lookups)


def test_this_machine_runs_the_golden_task(tmp_path) -> None:
    doc, files = contract.golden_task()
    desk = _desk(tmp_path, files)
    doc["environment"] = None  # with its own tools, docker here or not
    (result,) = LocalStepRunner().run_tasks([doc], desk)
    assert (result.id, result.status, result.exit_code) == ("count-1", "success", 0)
    out = desk.folder(doc) / "out"
    slots = [
        Slot(name=o["name"], kind=o["kind"], required=o["required"])
        for o in doc["outputs"]
    ]
    got = ports.read_outputs(slots, out)
    assert sorted(got.ports) == ["kept", "lines", "totals"] and not got.warnings
    assert ports.read_value(out / "lines.txt") == "5"
    assert read_rows(out / "totals.csv") == [{"n": 3}]


def _doc(command: str, **over) -> dict:
    doc, _ = contract.golden_task()
    return {**doc, "command": command, "inputs": [], "environment": None, **over}


def test_a_step_sees_only_the_contracts_variables(tmp_path, monkeypatch) -> None:
    """The one rule for what civex puts in a step's environment."""
    monkeypatch.setenv("CIVEX_DATABASE_URL", "secret")
    monkeypatch.setenv("SOME_API_KEY", "secret")
    doc = _doc("env -0 > out/env")
    assert set(doc["env"]) <= set(contract.CONTRACT_ENV)
    doc["env"] = {**doc["env"], "CIVEX_SOCKET": contract.SOCKET}
    desk = _desk(tmp_path, {}, lookups=object())
    (result,) = LocalStepRunner().run_tasks([doc], desk)
    assert result.status == "success", result.error
    raw = (desk.folder(doc) / "out" / "env").read_bytes()
    seen = dict(v.split("=", 1) for v in raw.decode().split("\0") if v)
    assert {k for k in seen if k.startswith("CIVEX")} == set(contract.CONTRACT_ENV)
    assert seen["CIVEX_CHUNK"] == "1" and "SOME_API_KEY" not in seen
    assert "secret" not in seen.values()


def test_without_lookups_there_is_no_socket(tmp_path) -> None:
    doc = _doc('test -z "${CIVEX_SOCKET+set}"')
    (result,) = LocalStepRunner().run_tasks([doc], _desk(tmp_path, {}))
    assert result.status == "success"


def test_the_first_task_that_fails_ends_the_list(tmp_path) -> None:
    docs = [
        {**_doc("echo fine"), "id": "a"},
        {**_doc("echo before; false; echo after"), "id": "b"},
        {**_doc("echo never"), "id": "c"},
    ]
    good, bad = LocalStepRunner().run_tasks(docs, _desk(tmp_path, {}))
    assert (good.id, good.status, good.log) == ("a", "success", ["fine"])
    assert (bad.id, bad.kind, bad.exit_code) == ("b", "process_exit", 1)
    assert bad.log == ["before"]


def test_a_task_that_outruns_its_timeout_is_stopped(tmp_path) -> None:
    (result,) = LocalStepRunner().run_tasks(
        [_doc("echo going; sleep 60", timeout=1.0)], _desk(tmp_path, {})
    )
    assert result.kind == "timeout" and "1s timeout" in result.error
    assert result.log == ["going"] and result.seconds < 30


def test_a_task_over_its_scratch_fails(tmp_path) -> None:
    doc = _doc("head -c 3000000 /dev/zero > big", resources={"scratch": "1m"})
    (result,) = LocalStepRunner().run_tasks([doc], _desk(tmp_path, {}))
    assert result.kind == "scratch_exceeded"


@pytest.mark.parametrize("path", ["../x", "/etc/x", "in/../../x", "a//b", ""])
def test_an_input_stays_in_the_work_folder(tmp_path, path) -> None:
    doc = {"inputs": [{"path": path, "sha256": "0", "size": 0}]}
    with pytest.raises(StepContractError, match="inside the work folder"):
        contract.stage(doc, lambda sha: Path("/etc/hostname"), tmp_path / "work")


def test_the_environments_key_names_what_its_layers_build() -> None:
    def key(image: str, layers: list[str]) -> str:
        wf = WorkflowDef.model_validate(
            {
                "format": 2,
                "name": "w",
                "environment": {"image": image, "layers": layers},
                "steps": [{"id": "s", "run": "true"}],
            }
        )
        return contract.environment_doc(wf.environment)["sha256"]

    assert key("a:1", ["x", "y"]) == key("a:1", ["x", "y"])
    assert len({key("a:1", ["x", "y"]), key("a:1", ["x y"]), key("b:1", ["x"])}) == 3


def test_a_layer_is_one_line_of_the_dockerfile_and_never_its_text() -> None:
    text = dockerfile("a:1", ["pip install x", 'echo "hi"'])
    lines = text.splitlines()
    assert lines[0] == "FROM a:1" and len(lines) == 3
    assert all(ln.startswith('RUN ["bash", "-ec", ') for ln in lines[1:])


def _fake_docker(tmp_path: Path) -> Path:
    """A docker that notes its arguments; `run` plays the container."""
    said = tmp_path / "said"
    docker = tmp_path / "docker"
    docker.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        f"open({str(said)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "sys.exit(1 if sys.argv[1:3] == ['image', 'inspect'] else 0)\n"
    )
    docker.chmod(0o755)
    return said


def test_in_an_image_the_task_is_closed_in(tmp_path) -> None:
    said = _fake_docker(tmp_path)
    doc, files = contract.golden_task()
    runner = LocalStepRunner(docker_bin=str(tmp_path / "docker"))
    (result,) = runner.run_tasks([doc], _desk(tmp_path, files))
    assert result.status == "success"
    calls = [json.loads(ln) for ln in said.read_text().splitlines()]
    tag = f"civex-step:{doc['environment']['sha256'][:24]}"
    assert ["build", "-t", tag, "-"] in calls
    run = next(c for c in calls if c[0] == "run")
    before, after = run[: run.index("--")], run[run.index("--") + 1 :]
    assert after[0] == tag  # an image is never read as an option
    assert before[before.index("--network") + 1] == "none"
    volumes = [before[i + 1] for i, a in enumerate(before) if a == "--volume"]
    assert [v.split(":", 1)[1] for v in volumes] == [
        "/work",
        "/work/in:ro",
        "/civex/sdk:ro",
    ]
    env = [before[i + 1] for i, a in enumerate(before) if a == "--env"]
    assert [e for e in env if e.startswith("CIVEX")] == [
        f"{k}={v}" for k, v in doc["env"].items()
    ]


def test_docker_that_never_answers_is_a_timeout(tmp_path, monkeypatch) -> None:
    _fake_docker(tmp_path)

    def stuck(argv, **kw):
        assert kw["timeout"]
        raise subprocess.TimeoutExpired(argv, kw["timeout"])

    from civex.domain.exceptions import StepTimeoutError

    doc, files = contract.golden_task()
    monkeypatch.setattr("civex.workflows.step_runner.subprocess.run", stuck)
    with pytest.raises(StepTimeoutError, match="docker"):
        LocalStepRunner(docker_bin=str(tmp_path / "docker")).run_tasks(
            [doc], _desk(tmp_path, files)
        )
