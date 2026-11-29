"""The `civex` step command and the format of what a step leaves (`workflows.step_cli`):
the command itself, the plain files, and a shell step's changes applied through
civex, in a job where a later step sees an earlier one's."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from civex.domain.exceptions import PluginExecutionError
from civex.workflows.workflow_context import WorkflowContext
from civex.workflows import executor, step_cli
from civex.workflows.definition import StepRun, WorkflowDef
from civex.workflows.step_contract import parse_response, preview_step
from civex.workflows.step_runner import LocalStepRunner
from civex.workflows.step_sdk import CLI_PATH, sdk_files

R1, R2 = "rec-one", "rec-two"


@pytest.fixture
def step_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A step's world: records.jsonl, input files, an out folder, the env."""
    (tmp_path / "in" / R1 / "audio").mkdir(parents=True)
    (tmp_path / "in" / R1 / "audio" / "a.wav").write_bytes(b"wav")
    with (tmp_path / "in" / "_records.jsonl").open("w") as f:
        for rid, title in ((R1, "one"), (R2, "two")):
            f.write(
                json.dumps(
                    {"id": rid, "schema": "doc", "fields": {"title": title, "n": 1}}
                )
                + "\n"
            )
    monkeypatch.setenv("CIVEX_RECORDS", str(tmp_path / "in" / "_records.jsonl"))
    monkeypatch.setenv("CIVEX_INPUT_DIR", str(tmp_path / "in"))
    monkeypatch.setenv("CIVEX_OUT", str(tmp_path / "out" / "step-0"))
    monkeypatch.delenv("CIVEX_PRIOR_OUT", raising=False)
    return tmp_path


def cli(*args: str) -> int:
    return step_cli.main(list(args))


def changes(step_dir: Path) -> list[dict[str, Any]]:
    path = step_dir / "out" / "step-0" / "changes.jsonl"
    return [json.loads(x) for x in path.read_text().splitlines()]


def test_records_list_and_get(step_dir, capsys) -> None:
    assert cli("records", "list") == 0
    lines = capsys.readouterr().out.splitlines()
    assert [json.loads(x)["id"] for x in lines] == [R1, R2]
    assert cli("records", "list", "--ids") == 0
    assert capsys.readouterr().out.split() == [R1, R2]
    assert cli("records", "get", R2, "--field", "title") == 0
    assert capsys.readouterr().out.strip() == "two"
    assert cli("records", "get", "nope") == 1
    assert "no record nope" in capsys.readouterr().err


def test_set_appends_a_change_in_each_value_form(step_dir, tmp_path) -> None:
    (tmp_path / "t.txt").write_text("from a file")
    assert (
        cli(
            "records",
            "set",
            R1,
            "title=a=b",
            "n:=3",
            "tags:=[1,2]",
            "body@=" + str(tmp_path / "t.txt"),
        )
        == 0
    )
    assert changes(step_dir) == [
        {"set": {R1: {"title": "a=b", "n": 3, "tags": [1, 2], "body": "from a file"}}}
    ]
    assert cli("records", "set", "ghost", "a=b") == 1  # a record it was not given
    assert cli("records", "set", R1, "oops") == 1


def test_create_log_and_output(step_dir, capsys) -> None:
    assert cli("records", "create", "doc", "title=new", "--parent", R1) == 0
    assert cli("log", "hello", "there") == 0
    assert cli("output", "version=1.2") == 0
    assert cli("output", "bad-name=1") == 1
    assert cli("output", "log=1") == 1  # a name civex keeps
    assert changes(step_dir) == [
        {"create": [{"schema": "doc", "fields": {"title": "new"}, "parent": R1}]},
        {"output": {"version": "1.2"}},
    ]
    assert "hello there" in capsys.readouterr().err
    assert cli("output", "get", "version") == 0
    assert capsys.readouterr().out.strip() == "1.2"
    assert cli("output", "get", "missing") == 1


def test_file_put_and_get(step_dir, tmp_path, capsys) -> None:
    src = tmp_path / "t.txt"
    src.write_text("words")
    assert cli("file", "put", R1, "transcript_file", str(src), "--name", "x.txt") == 0
    stored = step_dir / "out" / "step-0" / "files" / R1 / "transcript_file" / "x.txt"
    assert stored.read_text() == "words"
    assert changes(step_dir) == [
        {
            "files": [
                {
                    "record": R1,
                    "field": "transcript_file",
                    "path": f"files/{R1}/transcript_file/x.txt",
                    "filename": "x.txt",
                }
            ]
        }
    ]
    capsys.readouterr()
    assert cli("file", "get", R1, "audio") == 0
    assert capsys.readouterr().out.strip().endswith(f"{R1}/audio/a.wav")
    assert cli("file", "get", R1, "transcript_file") == 0  # its own pending file
    assert capsys.readouterr().out.strip() == str(stored)
    assert cli("file", "get", R2, "audio") == 1
    assert cli("file", "put", R1, "f", str(tmp_path / "missing")) == 1


def test_a_later_step_sees_the_earlier_ones_changes(
    step_dir, monkeypatch, capsys
) -> None:
    assert cli("records", "set", R1, "title=changed") == 0
    prior = step_dir / "out" / "step-0"
    monkeypatch.setenv("CIVEX_PRIOR_OUT", str(prior))
    monkeypatch.setenv("CIVEX_OUT", str(step_dir / "out" / "step-1"))
    assert cli("records", "get", R1, "--field", "title") == 0
    assert capsys.readouterr().out.strip() == "changed"
    assert cli("records", "get", R2, "--field", "title") == 0
    assert capsys.readouterr().out.strip() == "two"
    # its own change shows at once too, and wins
    assert cli("records", "set", R1, "title=again") == 0
    assert cli("records", "get", R1, "--field", "title") == 0
    assert capsys.readouterr().out.strip() == "again"
    # the file is still the records as the job began
    first = (step_dir / "in" / "_records.jsonl").read_text().splitlines()[0]
    assert json.loads(first)["fields"]["title"] == "one"


def test_plain_files_are_an_answer_too(tmp_path) -> None:
    out = tmp_path / "out"
    (out / R1).mkdir(parents=True)
    (out / R1 / "transcript_file.txt").write_text("hi")
    (out / "scratch").mkdir()
    (out / "scratch" / "x.txt").write_text("not an answer")
    (out / "loose.txt").write_text("not an answer")
    (out / "set.json").write_text(json.dumps({R1: {"status": "done"}}))
    (out / "changes.jsonl").write_text(
        json.dumps({"set": {R1: {"status": "final", "n": 2}}}) + "\n\n"
    )
    answer = step_cli.read_out(out, {R1, R2})
    assert answer["set"] == {R1: {"status": "final", "n": 2}}  # lines after set.json
    assert answer["files"] == [
        {
            "record": R1,
            "field": "transcript_file",
            "path": f"{R1}/transcript_file.txt",
            "filename": "transcript_file.txt",
        }
    ]


@pytest.mark.parametrize(
    "text,message",
    [
        ("not json\n", "line 1 isn't JSON"),
        ("[1]\n", "must be a JSON object"),
        ('{"nope": 1}\n', "unknown keys"),
        ('{"output": {"log": "x"}}\n', "keeps for itself"),
        ('{"set": {"a": 3}}\n', "must be an object"),
    ],
)
def test_a_bad_changes_file_says_which_line(tmp_path, text, message) -> None:
    (tmp_path / "changes.jsonl").write_text(text)
    with pytest.raises(step_cli.ChangesError, match=message):
        step_cli.read_out(tmp_path)


def test_changes_reject_a_record_it_was_not_given() -> None:
    request = {"records": [{"id": R1}]}
    with pytest.raises(Exception, match="wasn't given"):
        parse_response({"set": {R2: {"a": 1}}}, request)


def test_the_command_is_staged_and_runs_as_a_script(tmp_path) -> None:
    files = sdk_files()
    assert CLI_PATH in files and files[CLI_PATH].startswith(b"#!")
    exe = tmp_path / "civex"
    exe.write_bytes(files[CLI_PATH])
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    env = {
        **os.environ,
        "CIVEX_OUT": str(tmp_path / "o"),
        "CIVEX_RECORDS": str(tmp_path / "r"),
    }
    (tmp_path / "r").write_text(
        json.dumps({"id": "x", "schema": "s", "fields": {}}) + "\n"
    )
    done = subprocess.run(
        [sys.executable, str(exe), "records", "set", "x", "a=1"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    assert (tmp_path / "o" / "changes.jsonl").is_file()


# -- through civex: a shell step that changes records


@pytest.fixture
def world(ctx, make_schema, make_collection):
    make_schema(
        "doc",
        fields=[
            ("title", "string"),
            ("note", "string"),
            ("att", "file"),
            ("n", "integer"),
        ],
    )
    ds = make_collection("study")
    recs = [ctx.record_svc.add("study", "doc", {"title": f"t{i}"}) for i in range(2)]
    ctx.commit()

    def go(steps: list[dict[str, Any]], record: Any = None, batch: Any = None):
        (ctx.config.civex_dir / "steps" / "w").mkdir(parents=True, exist_ok=True)
        wf = WorkflowDef.model_validate({"name": "w", "steps": steps})
        wf_ctx = WorkflowContext(
            record=record or recs[0],
            dataset=ds,
            _app_ctx=ctx,
            step_runner=LocalStepRunner(),
            workflow_name="w",
            batch=batch,
        )
        return executor.run(wf, wf_ctx, {}), wf_ctx

    return go, recs, ctx


def _data(ctx, rec) -> dict[str, Any]:
    return ctx.record_svc.get(str(rec.id)).data


def test_a_shell_step_sets_a_field_and_attaches_a_file(world) -> None:
    go, recs, ctx = world
    out, wf_ctx = go(
        [
            {
                "id": "a",
                "run": {
                    "command": (
                        'echo "words" > "$CIVEX_OUT/t.txt"\n'
                        'civex records set "$CIVEX_RECORD_ID" note="$(cat "$CIVEX_OUT/t.txt")"\n'
                        'civex file put "$CIVEX_RECORD_ID" att "$CIVEX_OUT/t.txt"\n'
                        "civex output size=5\n"
                    )
                },
            }
        ]
    )
    assert out[0]["status"] == "success"
    assert out[0]["outputs"]["records_set"] == 1
    assert out[0]["outputs"]["size"] == "5"
    data = _data(ctx, recs[0])
    assert data["note"] == "words"
    assert data["att"]["filename"] == "t.txt"
    assert [a["record_id"] for a in wf_ctx.affected_records] == [str(recs[0].id)]
    assert _data(ctx, recs[1]).get("note") is None


def test_the_env_describes_the_records(world, tmp_path) -> None:
    go, recs, ctx = world
    out, _ = go(
        [
            {
                "id": "a",
                "run": {
                    "command": (
                        'echo "count=$CIVEX_RECORD_COUNT id=$CIVEX_RECORD_ID"\n'
                        'wc -l < "$CIVEX_RECORDS"\n'
                        'test -d "$CIVEX_INPUT_DIR" && echo input-ok\n'
                        'echo "params=$CIVEX_PARAMS"\n'
                        'case "$CIVEX_OUT" in */out/step-0) echo out-ok;; esac\n'
                    ),
                    "params": {"k": "v"},
                },
            }
        ]
    )
    log = out[0]["outputs"]["log"]
    assert f"count=1 id={recs[0].id}" in log
    assert "1" in log and "input-ok" in log and "out-ok" in log
    assert 'params={"k": "v"}' in log


def test_batch_runs_get_every_record_and_no_single_id(world) -> None:
    go, recs, ctx = world
    out, _ = go(
        [
            {
                "id": "a",
                "run": {
                    "command": (
                        'echo "count=$CIVEX_RECORD_COUNT id=[${CIVEX_RECORD_ID:-}]"\n'
                        'for id in $(civex records list --ids); do civex records set "$id" note="done $id"; done\n'
                    )
                },
            }
        ],
        batch=recs,
    )
    assert "count=2 id=[]" in out[0]["outputs"]["log"]
    assert out[0]["outputs"]["records_set"] == 2
    assert [_data(ctx, r)["note"] for r in recs] == [f"done {r.id}" for r in recs]


def test_step_two_sees_step_ones_changes(world) -> None:
    go, recs, ctx = world
    out, _ = go(
        [
            {
                "id": "a",
                "run": {"command": 'civex records set "$CIVEX_RECORD_ID" note=first'},
            },
            {
                "id": "b",
                "run": {
                    "command": (
                        'echo "saw=$(civex records get "$CIVEX_RECORD_ID" --field note)"\n'
                        'echo "file still: $(grep -c first "$CIVEX_RECORDS")"\n'
                        'civex records set "$CIVEX_RECORD_ID" note="second after $(civex records get "$CIVEX_RECORD_ID" --field note)"'
                    )
                },
            },
        ]
    )
    assert [o["status"] for o in out] == ["success", "success"]
    assert out[1]["outputs"]["log"][:2] == ["saw=first", "file still: 0"]
    assert (
        out[0]["outputs"]["records_set"] == 1 and out[1]["outputs"]["records_set"] == 1
    )
    assert _data(ctx, recs[0])["note"] == "second after first"


def test_step_two_sees_step_ones_attached_file(world) -> None:
    go, recs, ctx = world
    out, _ = go(
        [
            {
                "id": "a",
                "run": {
                    "command": 'echo payload > f.bin; civex file put "$CIVEX_RECORD_ID" att f.bin'
                },
            },
            {
                "id": "b",
                "run": {"command": 'cat "$(civex file get "$CIVEX_RECORD_ID" att)"'},
            },
        ]
    )
    assert out[1]["outputs"]["log"] == ["payload"]


def test_plain_files_set_and_attach_with_no_command(world) -> None:
    go, recs, ctx = world
    out, _ = go(
        [
            {
                "id": "a",
                "run": {
                    "command": (
                        'echo \'{"\'"$CIVEX_RECORD_ID"\'": {"note": "from set.json"}}\' > "$CIVEX_OUT/set.json"\n'
                        'mkdir "$CIVEX_OUT/$CIVEX_RECORD_ID"\n'
                        'echo hi > "$CIVEX_OUT/$CIVEX_RECORD_ID/att.txt"\n'
                    )
                },
            }
        ]
    )
    assert out[0]["outputs"]["records_set"] == 1
    data = _data(ctx, recs[0])
    assert data["note"] == "from set.json"
    assert data["att"]["filename"] == "att.txt"


def test_a_failed_step_applies_nothing(world) -> None:
    go, recs, ctx = world
    with pytest.raises(PluginExecutionError, match="step 'a'"):
        go(
            [
                {
                    "id": "a",
                    "run": {
                        "command": 'civex records set "$CIVEX_RECORD_ID" note=x; exit 2'
                    },
                }
            ]
        )
    assert _data(ctx, recs[0]).get("note") is None


def test_an_invalid_change_names_the_step_and_the_reason(world) -> None:
    go, recs, ctx = world
    with pytest.raises(PluginExecutionError, match=r"step 'b'.*refused") as raised:
        go(
            [
                {
                    "id": "a",
                    "run": {"command": 'civex records set "$CIVEX_RECORD_ID" note=ok'},
                },
                {
                    "id": "b",
                    "run": {
                        "command": 'civex records set "$CIVEX_RECORD_ID" n=notanumber'
                    },
                },
                {
                    "id": "c",
                    "run": {
                        "command": 'civex records set "$CIVEX_RECORD_ID" note=never'
                    },
                },
            ]
        )
    done = raised.value.step_executions
    assert [(e["step_id"], e["status"]) for e in done] == [
        ("a", "success"),
        ("b", "failed"),
    ]


def test_outputs_reach_later_segments(world) -> None:
    go, recs, ctx = world
    out, _ = go(
        [
            {"id": "a", "run": {"command": "civex output version=7"}},
            {
                "id": "b",
                "run": {"command": "echo hello"},
                "if": "a.version == '7'",
            },
        ]
    )
    assert [(o["step_id"], o["status"]) for o in out] == [
        ("a", "success"),
        ("b", "success"),
    ]


def test_a_preview_shows_what_a_shell_step_would_change(world) -> None:
    go, recs, ctx = world
    wf_ctx = WorkflowContext(record=recs[0], dataset=None, _app_ctx=ctx)
    changes, _ = preview_step(
        wf_ctx,
        LocalStepRunner(),
        StepRun(
            command='civex records set "$CIVEX_RECORD_ID" note=peek\ncivex output k=v'
        ),
        [recs[0]],
    )
    assert changes.set == {str(recs[0].id): {"note": "peek"}}
    assert changes.outputs == {"k": "v"}
    assert "note" not in _data(ctx, recs[0])


def test_a_script_step_gets_the_env_and_may_leave_plain_files(world, tmp_path) -> None:
    go, recs, ctx = world
    d = ctx.config.civex_dir / "steps"
    d.mkdir(parents=True, exist_ok=True)
    (d / "s.py").write_text(
        "import json, os, sys\n"
        "req = json.load(sys.stdin)\n"
        "p = os.path.join(os.environ['CIVEX_OUT'], 'set.json')\n"
        "json.dump({os.environ['CIVEX_RECORD_ID']: {'note': 'via file'}}, open(p, 'w'))\n"
        "print(json.dumps({'set': {req['records'][0]['id']: {'title': 'via answer'}}}))\n"
    )
    out, _ = _run_script(ctx, recs, world)
    assert _data(ctx, recs[0])["note"] == "via file"
    assert _data(ctx, recs[0])["title"] == "via answer"


def _run_script(ctx, recs, world):
    wf = WorkflowDef.model_validate(
        {"name": "w", "steps": [{"id": "s", "run": {"script": "steps/s.py"}}]}
    )
    runner = LocalStepRunner(
        ctx.config.civex_dir, script_argv=lambda p: [sys.executable, str(p)]
    )
    wf_ctx = WorkflowContext(
        record=recs[0], dataset=None, _app_ctx=ctx, step_runner=runner
    )
    return executor.run(wf, wf_ctx, {}), wf_ctx
