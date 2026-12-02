"""The `civex` step command and the format of what a step leaves (`workflows.step_cli`):
the command itself, the plain files, and a shell step's changes applied through
civex, in a job where a later step sees an earlier one's."""

from __future__ import annotations

import json
import re
import os
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from civex.domain.exceptions import StepContractError, StepExecutionError
from civex.workflows.workflow_context import WorkflowContext
from civex.workflows import executor, step_cli
from civex.workflows.definition import StepRun, WorkflowDef

from workflows.may import anything_in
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
    path = step_dir / "out" / "step-0" / "changes.json"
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
        {
            "op": "update",
            "record": R1,
            "set": {"title": "a=b", "n": 3, "tags": [1, 2], "body": "from a file"},
        }
    ]
    assert cli("records", "set", "ghost", "a=b") == 1  # a record it was not given
    assert cli("records", "set", R1, "oops") == 1


def test_create_and_log(step_dir, capsys) -> None:
    assert cli("records", "create", "doc", "title=new", "--parent", R1) == 0
    assert cli("log", "hello", "there") == 0
    assert changes(step_dir) == [
        {"op": "create", "kind": "doc", "fields": {"title": "new"}, "parent": R1},
    ]
    assert "hello there" in capsys.readouterr().err


def test_there_is_no_output_command(step_dir) -> None:
    with pytest.raises(SystemExit):
        cli("output", "version=1.2")


def test_file_put_and_get(step_dir, tmp_path, capsys) -> None:
    src = tmp_path / "t.txt"
    src.write_text("words")
    assert cli("file", "put", R1, "transcript_file", str(src), "--name", "x.txt") == 0
    stored = step_dir / "out" / "step-0" / "files" / R1 / "transcript_file" / "x.txt"
    assert stored.read_text() == "words"
    assert changes(step_dir) == [
        {
            "op": "attach",
            "record": R1,
            "field": "transcript_file",
            "path": f"files/{R1}/transcript_file/x.txt",
            "filename": "x.txt",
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
    (out / "changes.json").write_text(
        json.dumps({"op": "update", "record": R1, "set": {"status": "final", "n": 2}})
        + "\n\n"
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
        ("1\n", "must be a JSON object"),
        ('{"nope": 1}\n', "'op' must be one of"),
        ('{"op": "update", "record": "a", "sett": {}}\n', "unknown keys"),
        ('{"op": "update", "record": "a", "set": 3}\n', "must map fields"),
    ],
)
def test_a_bad_changes_file_says_which_line(tmp_path, text, message) -> None:
    (tmp_path / "changes.json").write_text(text)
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
    assert (tmp_path / "o" / "changes.json").is_file()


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

    def go(
        steps: list[dict[str, Any]],
        record: Any = None,
        batch: Any = None,
        needs: dict[str, Any] | None = None,
        may_change: list[dict[str, Any]] | None = None,
    ):
        (ctx.config.civex_dir / "steps" / "w").mkdir(parents=True, exist_ok=True)
        for st in steps:  # declare what the commands write for later steps
            run = st.get("run")
            text = run if isinstance(run, str) else (run or {}).get("command", "")
            names = re.findall(r'> "\$CIVEX_OUT/([A-Za-z_]\w*)"', text or "")
            if isinstance(run, dict) and names and "outputs" not in run:
                run["outputs"] = list(dict.fromkeys(names))
        wf = WorkflowDef.model_validate(
            {
                "name": "w",
                "steps": steps,
                "may_change": anything_in("study")
                if may_change is None
                else may_change,
                **({"needs": needs} if needs else {}),
            }
        )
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
                        'printf %s 5 > "$CIVEX_OUT/size"\n'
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


def test_changes_json_unsets_creates_by_ref_and_attaches_to_the_new_record(
    world,
) -> None:
    go, recs, ctx = world
    rid = str(recs[0].id)
    ops = [
        {"op": "update", "record": rid, "set": {"note": "seen"}, "unset": ["title"]},
        {"op": "create", "kind": "doc", "fields": {"title": "made"}, "ref": "m"},
        {"op": "attach", "record": "@m", "field": "att", "path": "t.txt"},
    ]
    out, _ = go(
        [
            {
                "id": "a",
                "run": {
                    "command": (
                        'echo hi > "$CIVEX_OUT/t.txt"\n'
                        f"cat > \"$CIVEX_OUT/changes.json\" <<'EOF'\n"
                        f"{json.dumps(ops)}\nEOF\n"
                    )
                },
            }
        ]
    )
    assert out[0]["status"] == "success", out[0]
    data = _data(ctx, recs[0])
    assert data["note"] == "seen" and data.get("title") is None
    made = [
        r
        for r in ctx.record_svc.find("study", schema_name="doc")
        if (r.data or {}).get("title") == "made"
    ]
    assert len(made) == 1 and made[0].data["att"]["filename"] == "t.txt"


def test_a_leftover_changes_jsonl_says_the_new_name(tmp_path) -> None:
    (tmp_path / "changes.jsonl").write_text("{}\n")
    with pytest.raises(step_cli.ChangesError, match="now changes.json"):
        step_cli.read_out(tmp_path)


def test_the_command_does_not_append_to_a_list(step_dir, capsys) -> None:
    out = step_dir / "out" / "step-0"
    out.mkdir(parents=True)
    (out / "changes.json").write_text("[]")
    assert cli("records", "set", R1, "title=x") == 1
    assert "holds a JSON list" in capsys.readouterr().err


def test_a_ref_names_a_record_the_step_creates(tmp_path) -> None:
    request = {"records": [{"id": R1}]}
    (tmp_path / "changes.json").write_text(
        json.dumps({"op": "attach", "record": "@m", "field": "f", "path": "x"})
        + "\n"
        + json.dumps({"op": "create", "kind": "doc", "ref": "n"})
        + "\n"
    )
    with pytest.raises(Exception, match="one it creates"):
        parse_response(step_cli.read_out(tmp_path), request)
    (tmp_path / "changes.json").write_text(
        json.dumps(
            [
                {"op": "create", "kind": "doc", "ref": "m"},
                {"op": "create", "kind": "row", "parent": "@m", "ref": "r"},
                {"op": "attach", "record": "@r", "field": "f", "path": "x"},
            ]
        )
    )
    said = parse_response(step_cli.read_out(tmp_path), request)
    assert [c.get("parent") for c in said.create] == [None, "@m"]
    with pytest.raises(Exception, match="parent @n"):
        parse_response({"create": [{"schema": "x", "parent": "@n"}]}, request)
    with pytest.raises(Exception, match="give a new record's fields"):
        parse_response({"set": {"@m": {"a": 1}}}, request)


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
    assert [o["status"] for o in out] == ["success"] * 2  # saving is not a step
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
    with pytest.raises(StepExecutionError, match="step 'a'"):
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
    with pytest.raises(StepContractError, match=r"step 'b'.*refused") as raised:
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
        ("b", "success"),
        ("c", "success"),  # saving then names b (a real run keeps nothing)
    ]


def test_outputs_reach_later_segments(world) -> None:
    go, recs, ctx = world
    out, _ = go(
        [
            {"id": "a", "run": {"command": 'printf %s 7 > "$CIVEX_OUT/version"'}},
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
            command='civex records set "$CIVEX_RECORD_ID" note=peek\nprintf %s v > "$CIVEX_OUT/k"',
            outputs=["k"],
        ),
        [recs[0]],
    )
    assert changes.set == {str(recs[0].id): {"note": "peek"}}
    assert changes.outputs == {"k": "v"}
    assert "note" not in _data(ctx, recs[0])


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


# -- schemas, collections, delete (staged files, no server)


def test_schemas_and_collections_read_the_staged_files(
    step_dir, monkeypatch, capsys
) -> None:
    (step_dir / "in" / "_schemas.json").write_text(
        json.dumps(
            [
                {"name": "doc", "fields": [{"name": "title", "dtype": "string"}]},
                {"name": "note", "fields": []},
            ]
        )
    )
    (step_dir / "in" / "_collections.json").write_text(json.dumps([{"name": "study"}]))
    monkeypatch.setenv("CIVEX_SCHEMAS", str(step_dir / "in" / "_schemas.json"))
    monkeypatch.setenv("CIVEX_COLLECTIONS", str(step_dir / "in" / "_collections.json"))
    assert cli("schemas", "--names") == 0
    assert capsys.readouterr().out.split() == ["doc", "note"]
    assert cli("schemas") == 0
    assert len(capsys.readouterr().out.splitlines()) == 2
    assert cli("schemas", "get", "doc") == 0
    assert json.loads(capsys.readouterr().out)["fields"][0]["dtype"] == "string"
    assert cli("schemas", "get", "nope") == 1
    assert "no schema 'nope'" in capsys.readouterr().err
    assert cli("collections", "--names") == 0
    assert capsys.readouterr().out.split() == ["study"]


def test_records_delete_is_a_change_and_hides_the_record(step_dir, capsys) -> None:
    assert cli("records", "delete", R1, R1) == 0
    assert changes(step_dir) == [{"op": "delete", "record": R1}]
    assert cli("records", "list", "--ids") == 0
    assert capsys.readouterr().out.split() == [R2]
    assert cli("records", "get", R1) == 1
    assert cli("records", "delete", "nope") == 1
    assert "no record nope" in capsys.readouterr().err


def test_delete_is_part_of_the_answer_and_only_for_given_ids(tmp_path) -> None:
    out = tmp_path / "o"
    out.mkdir()
    (out / "changes.json").write_text(
        '{"op": "delete", "record": "a"}\n{"op": "delete", "record": "b"}\n'
        '{"op": "delete", "record": "b"}\n{"op": "delete", "record": "c"}\n'
    )
    assert step_cli.read_out(out)["delete"] == ["a", "b", "c"]
    request = {"records": [{"id": "a"}, {"id": "b"}]}
    with pytest.raises(Exception, match="'delete' names record c"):
        parse_response({"delete": ["a", "c"]}, request)
    assert parse_response({"delete": ["a", "a"]}, request).delete == ["a"]
    (out / "changes.json").write_text('{"op": "delete", "record": 3}\n')
    with pytest.raises(step_cli.ChangesError, match="must be a record id"):
        step_cli.read_out(out)


def test_find_without_a_socket_says_what_it_needs(
    step_dir, monkeypatch, capsys
) -> None:
    monkeypatch.delenv("CIVEX_SOCKET", raising=False)
    assert cli("records", "find", "doc") == 1
    assert "find_records" in capsys.readouterr().err


@pytest.fixture
def sock_dir():
    import shutil
    import tempfile

    path = Path(tempfile.mkdtemp(prefix="cvx-", dir="/tmp"))
    yield path
    shutil.rmtree(path, ignore_errors=True)


def _fake_host(path: Path, handler, requests: list[dict[str, Any]]):
    """A host answering each connection with `handler(request) -> lines`."""
    import socket
    import threading

    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(path))
    server.listen(4)

    def loop() -> None:
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn, conn.makefile("rb") as f:
                req = json.loads(f.readline())
                requests.append(req)
                conn.sendall("".join(line + "\n" for line in handler(req)).encode())

    threading.Thread(target=loop, daemon=True).start()
    return server


def test_find_pages_until_the_limit_and_sends_the_query(
    step_dir, sock_dir, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(step_cli, "MAX_PAGE", 2)
    seen: list[dict[str, Any]] = []

    def handler(req: dict[str, Any]) -> list[str]:
        start = int(req["cursor"] or 0)
        n = req["limit"]
        recs = [
            json.dumps({"id": f"r{i}", "schema": "doc", "fields": {}})
            for i in range(start, start + n)
        ]
        return [
            *recs,
            json.dumps({"v": 1, "ok": True, "count": n, "next": str(start + n)}),
        ]

    server = _fake_host(sock_dir / "s", handler, seen)
    monkeypatch.setenv("CIVEX_SOCKET", str(sock_dir / "s"))
    try:
        assert (
            cli(
                "records",
                "find",
                "doc",
                "--where",
                "a=1",
                "-w",
                "b=x",
                "-n",
                "5",
                "--fields",
                "a,b",
            )
            == 0
        )
    finally:
        server.close()
    assert [json.loads(x)["id"] for x in capsys.readouterr().out.splitlines()] == [
        f"r{i}" for i in range(5)
    ]
    assert [r["limit"] for r in seen] == [2, 2, 1]
    assert seen[0] == {
        "v": 1,
        "op": "find",
        "schema": "doc",
        "where": ["a=1", "b=x"],
        "fields": ["a", "b"],
        "limit": 2,
        "cursor": None,
    }
    assert seen[1]["cursor"] == "2"


def test_find_reports_a_refusal_and_a_dead_socket(
    step_dir, sock_dir, monkeypatch, capsys
) -> None:
    server = _fake_host(
        sock_dir / "s",
        lambda req: [json.dumps({"v": 1, "ok": False, "error": "no such schema"})],
        [],
    )
    monkeypatch.setenv("CIVEX_SOCKET", str(sock_dir / "s"))
    try:
        assert cli("records", "find", "doc") == 1
    finally:
        server.close()
    assert "no such schema" in capsys.readouterr().err
    monkeypatch.setenv("CIVEX_SOCKET", str(sock_dir / "gone"))
    assert cli("records", "find", "doc") == 1
    assert "can't reach" in capsys.readouterr().err
    assert cli("records", "find", "doc", "-n", "0") == 1


# -- through civex: find and delete in a shell step

FIND = (
    'civex records find doc --where "title=t1" --fields title > "$CIVEX_OUT/found.txt"\n'
    'printf %s "$(cat "$CIVEX_OUT/found.txt")" > "$CIVEX_OUT/found"\n'
)


def test_a_shell_step_finds_records_live_through_the_socket(world) -> None:
    go, recs, ctx = world
    out, _ = go(
        [{"id": "a", "run": {"command": FIND}}],
        needs={"capabilities": ["find_records"]},
    )
    found = [json.loads(x) for x in out[0]["outputs"]["found"].splitlines()]
    assert [f["id"] for f in found] == [str(recs[1].id)]
    assert found[0]["fields"] == {"title": "t1"}
    assert found[0]["schema"] == "doc"


def test_find_needs_the_capability(world) -> None:
    go, recs, ctx = world
    step = [{"id": "a", "run": {"command": FIND}}]
    with pytest.raises(StepExecutionError, match="find_records"):
        go(step)  # not declared
    with pytest.raises(StepExecutionError, match="find_records"):
        go(step, needs={"capabilities": ["write_records"]})
    out, _ = go(step, needs={"capabilities": ["read"]})  # `read` grants it
    assert out[0]["status"] == "success"


def test_find_refuses_a_bad_query_without_ending_the_run(world) -> None:
    go, recs, ctx = world
    cmd = (
        'civex records find doc --fields nope || printf %s refused > "$CIVEX_OUT/err"\n'
    )
    out, _ = go(
        [{"id": "a", "run": {"command": cmd}}],
        needs={"capabilities": ["find_records"]},
    )
    assert out[0]["outputs"]["err"] == "refused"


def test_a_shell_step_reads_the_staged_schemas_and_collections(world) -> None:
    go, recs, ctx = world
    out, _ = go(
        [
            {
                "id": "a",
                "run": {
                    "command": (
                        'printf %s "$(civex schemas --names)" > "$CIVEX_OUT/kinds"\n'
                        'printf %s "$(civex schemas get doc | tr "," "\\n" | grep -c title)" > "$CIVEX_OUT/title"\n'
                        'printf %s "$(civex collections --names)" > "$CIVEX_OUT/places"\n'
                    )
                },
            }
        ]
    )
    assert "doc" in out[0]["outputs"]["kinds"].split()
    assert out[0]["outputs"]["places"] == "study"
    assert int(out[0]["outputs"]["title"]) >= 1


def test_a_shell_step_deletes_its_records_through_civex(world) -> None:
    go, recs, ctx = world
    out, wf_ctx = go(
        [
            {
                "id": "a",
                "run": {
                    "command": (
                        'civex records set "$CIVEX_RECORD_ID" note=gone\n'
                        'civex records delete "$CIVEX_RECORD_ID"\n'
                    )
                },
            }
        ],
        needs={"capabilities": ["delete"]},
    )
    assert out[0]["outputs"]["records_deleted"] == 1
    with pytest.raises(Exception, match="not found|Not found|deleted"):
        ctx.record_svc.get(str(recs[0].id))
    assert ctx.record_svc.get(str(recs[1].id)).data["title"] == "t1"
    assert [(a["record_id"], a["action"]) for a in wf_ctx.affected_records][-1] == (
        str(recs[0].id),
        "deleted",
    )


def test_deleting_needs_may_change_and_any_capabilities_declared(world) -> None:
    go, recs, ctx = world
    step = [
        {
            "id": "a",
            "run": {
                "command": 'civex records set "$CIVEX_RECORD_ID" note=x\n'
                'civex records delete "$CIVEX_RECORD_ID"\n'
            },
        }
    ]
    with pytest.raises(Exception, match="needs.capabilities"):
        go(step, needs={"capabilities": ["read", "write_records"]})
    assert ctx.record_svc.get(str(recs[0].id)).data.get("note") is None
    _, wf_ctx = go(step, may_change=[{"kind": "doc", "can": ["update"]}])
    assert ctx.record_svc.get(str(recs[0].id)).data["note"] == "x"  # not deleted
    assert [r["op"] for r in wf_ctx.gate.refused] == ["delete"]


def test_a_step_cannot_delete_a_record_it_was_not_given(world) -> None:
    go, recs, ctx = world
    cmd = f"civex records delete {recs[1].id}\n"
    with pytest.raises(StepExecutionError, match="no record"):
        go([{"id": "a", "run": {"command": cmd}}], needs={"capabilities": ["delete"]})
    assert ctx.record_svc.get(str(recs[1].id)).data["title"] == "t1"


def test_find_pages_through_the_server(world, monkeypatch, capsys) -> None:
    """The server and the command together, a page of two at a time."""
    from civex.workflows import step_find

    go, recs, ctx = world
    for i in range(4):
        ctx.record_svc.add("study", "doc", {"title": f"more{i}"})
    ctx.commit()
    monkeypatch.setattr(step_cli, "MAX_PAGE", 2)
    monkeypatch.setattr(step_find, "MAX_PAGE", 2)
    wf_ctx = WorkflowContext(record=recs[0], dataset=None, _app_ctx=ctx)
    wf_ctx.capabilities = ["find_records"]
    import tempfile

    folder = Path(tempfile.mkdtemp(prefix="cvx-", dir="/tmp"))
    try:
        with step_find.offered(wf_ctx) as token:
            assert token
            request = {"context": {"find": token}}
            assert step_find.wanted(request)

            def run() -> int:
                os.environ["CIVEX_SOCKET"] = str(folder / "s")
                try:
                    return cli("records", "find", "doc", "-n", "5", "--fields", "title")
                finally:
                    del os.environ["CIVEX_SOCKET"]

            assert step_find.serve_find(request, folder / "s", run) == 0
        assert not step_find.wanted(request)  # the offer ends with the step
    finally:
        import shutil

        shutil.rmtree(folder, ignore_errors=True)
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 5 and len({json.loads(x)["id"] for x in lines}) == 5


# -- civex warn / civex fail -----------------------------------------------------------------


def test_warn_and_fail_write_notes_and_fail_exits_1(step_dir, capsys) -> None:
    assert cli("warn", "low", "volume") == 0
    assert cli("warn", "odd", "--record", R2) == 0
    assert cli("fail", "bad", "file", "--record", R1) == 1
    assert "failed: bad file" in capsys.readouterr().err
    answer = step_cli.read_out(step_dir / "out" / "step-0")
    assert answer["warn"] == [
        {"message": "low volume", "record": None},
        {"message": "odd", "record": R2},
    ]
    assert answer["fail"] == [{"message": "bad file", "record": R1}]


def test_a_note_needs_a_message_and_a_record_id(step_dir) -> None:
    out = step_dir / "out" / "step-0"
    out.mkdir(parents=True)
    for bad in (
        {"op": "warn", "message": " "},
        {"op": "fail", "message": "x", "record": 3},
    ):
        (out / "changes.json").write_text(json.dumps(bad) + "\n")
        with pytest.raises(step_cli.ChangesError):
            step_cli.read_out(out)


def _notes(outputs: dict[str, Any]) -> list[tuple[str, str, Any]]:
    return [(w["level"], w["message"], w["record"]) for w in outputs["warnings"]]


def test_a_warning_lets_the_step_go_on_and_is_recorded(world) -> None:
    go, recs, ctx = world
    out, _ = go(
        [
            {
                "id": "a",
                "run": {
                    "command": (
                        'civex warn "careful"\n'
                        'civex warn "this one" --record "$CIVEX_RECORD_ID"\n'
                        'civex records set "$CIVEX_RECORD_ID" note=kept\n'
                    )
                },
            }
        ]
    )
    assert out[0]["status"] == "success"
    assert _notes(out[0]["outputs"]) == [
        ("warn", "careful", None),
        ("warn", "this one", str(recs[0].id)),
    ]
    assert _data(ctx, recs[0])["note"] == "kept"  # the step's change was applied


def test_a_failure_stops_the_step_with_its_own_message(world) -> None:
    go, recs, ctx = world
    with pytest.raises(StepExecutionError, match="bad audio") as e:
        go(
            [
                {
                    "id": "a",
                    "run": {
                        "command": (
                            'civex records set "$CIVEX_RECORD_ID" note=x\n'
                            'civex warn "earlier"\n'
                            'civex fail "bad audio" --record "$CIVEX_RECORD_ID"\n'
                            "echo not-reached > /dev/null\n"
                        )
                    },
                }
            ]
        )
    assert "exited with" not in str(e.value)
    assert _data(ctx, recs[0]).get("note") is None  # its changes are not applied
    steps = e.value.step_executions  # type: ignore[attr-defined]
    assert _notes(steps[0]["outputs"]) == [
        ("warn", "earlier", None),
        ("fail", "bad audio", str(recs[0].id)),
    ]


def test_a_failure_counts_even_if_the_script_carries_on(world) -> None:
    go, recs, ctx = world
    with pytest.raises(StepExecutionError, match="stop here"):
        go([{"id": "a", "run": {"command": 'civex fail "stop here" || true'}}])


def test_a_failure_under_continue_on_error_goes_on(world) -> None:
    go, recs, ctx = world
    out, _ = go(
        [
            {
                "id": "a",
                "run": {"command": 'civex fail "meh"', "continue-on-error": True},
            },
            {"id": "b", "run": {"command": "true"}},
        ]
    )
    assert [s["status"] for s in out] == ["failed", "success"]
    assert _notes(out[0]["outputs"]) == [("fail", "meh", None)]


def test_a_lookup_that_skips_a_record_leaves_a_warning(world, make_collection) -> None:
    go, recs, ctx = world
    out, _ = go(
        [
            {
                "id": "a",
                "run": {
                    "command": "true",
                    "lookup": {
                        "m": {
                            "from": "study",
                            "where": {"title": "nothing-has-this"},
                            "file": "att",
                            "schema": "doc",
                            "missing": "skip",
                        }
                    },
                },
            }
        ]
    )
    assert out[0]["status"] == "success"
    [(level, message, record)] = _notes(out[0]["outputs"])
    assert (level, record) == ("warn", str(recs[0].id))
    assert message.startswith("skipped: no ")


def test_a_run_with_warnings_is_its_own_outcome_and_notes_are_kept(
    ctx, make_schema, make_collection
) -> None:
    from civex.domain.dtos import WorkflowJobDTO

    make_schema("doc", fields=[("title", "string")])
    make_collection("study")
    rec = ctx.record_svc.add("study", "doc", {"title": "t"})
    job = ctx.job_svc.enqueue_manual("w", rec)
    steps = [
        {
            "step_id": "a",
            "plugin": "run",
            "status": "success",
            "outputs": {
                "warnings": [{"level": "warn", "message": "hm", "record": str(rec.id)}]
            },
        }
    ]
    ctx.job_svc.mark_completed(job.id, step_executions=steps)
    ctx.commit()
    dto = ctx.job_svc.get_job(job.id)
    assert isinstance(dto, WorkflowJobDTO)
    assert dto.outcome == "completed_with_warnings" and dto.warning_count == 1
    assert dto.warnings[0]["record"] == str(rec.id)
    assert ctx.job_svc.warnings_for_record(str(rec.id))[0]["message"] == "hm"


def test_a_file_whose_bytes_are_not_here_skips_its_record_with_a_warning(world) -> None:
    go, recs, ctx = world
    ctx.schema_svc.update_field("doc", "att", restrictions={"upload_to_host": False})
    kept = ctx.file_svc.store_bytes(b"a,b\n1,2\n", "kept.csv").to_dict()
    ctx.record_svc.update(str(recs[0].id), {"title": "t0", "att": kept})
    ctx.commit()
    assert ctx.file_svc.discard(kept["sha256"])  # a device holds it, this host doesn't
    ctx.commit()
    assert not ctx.file_svc.exists(kept["sha256"])
    out, _ = go(
        [
            {
                "id": "a",
                "run": {
                    "command": 'civex records set "$CIVEX_RECORD_ID" note=ran',
                    "files": ["att"],
                },
            }
        ],
        record=ctx.record_svc.get(str(recs[0].id)),
    )
    assert out[0]["status"] == "success"  # the run carries on
    assert _notes(out[0]["outputs"]) == [
        ("warn", "skipped: kept.csv is not on the host yet", str(recs[0].id))
    ]
    assert _data(ctx, recs[0]).get("note") is None  # that record was skipped


def test_a_file_that_is_here_is_staged_as_always(world) -> None:
    go, recs, ctx = world
    here = ctx.file_svc.store_bytes(b"x,y\n", "here.csv").to_dict()
    ctx.record_svc.update(str(recs[0].id), {"title": "t0", "att": here})
    ctx.commit()
    out, _ = go(
        [
            {
                "id": "a",
                "run": {
                    "command": 'civex records set "$CIVEX_RECORD_ID" note=ran',
                    "files": ["att"],
                },
            }
        ],
        record=ctx.record_svc.get(str(recs[0].id)),
    )
    assert _notes(out[0]["outputs"]) == []
    assert _data(ctx, recs[0])["note"] == "ran"


def test_nothing_is_written_until_apply_and_later_steps_see_it(world) -> None:
    go, recs, ctx = world
    with pytest.raises(StepExecutionError) as raised:
        go(
            [
                {"id": "a", "run": 'civex records set "$CIVEX_RECORD_ID" note=first'},
                # another job (a condition ends the job): sees the pending value
                {
                    "id": "b",
                    "if": "a.records_set == 1",
                    "run": {
                        "command": 'civex records get "$CIVEX_RECORD_ID"'
                        ' --field note > "$CIVEX_OUT/seen"'
                    },
                },
                {"id": "c", "if": "a.records_set == 1", "run": "exit 3"},
                {"id": "save", "plugin": "civex.apply@1"},
            ]
        )
    out = raised.value.step_executions
    assert out[1]["outputs"]["seen"].strip() == "first"
    assert out[2]["status"] != "success"
    assert _data(ctx, recs[0]).get("note") is None  # failed before Apply


def test_an_old_save_to_record_step_is_ignored_and_the_run_still_saves(world) -> None:
    go, recs, ctx = world
    out, _ = go(
        [
            {"id": "a", "run": 'civex records set "$CIVEX_RECORD_ID" note=kept'},
            {"id": "save", "plugin": "civex.apply@1"},
        ]
    )
    assert [o["step_id"] for o in out] == ["a"]
    assert _data(ctx, recs[0])["note"] == "kept"


def test_saving_is_logged_after_the_steps(world) -> None:
    from civex.workflows.logs import capture_output

    go, recs, ctx = world
    with capture_output() as buf:
        out, _ = go(
            [
                {
                    "id": "a",
                    "run": {
                        "command": 'civex records set "$CIVEX_RECORD_ID" note=hi\n'
                    },
                }
            ]
        )
    assert [o["step_id"] for o in out] == ["a"]
    lines = [line.strip() for line in buf.getvalue().splitlines()]
    said = "[saving] Saved from a: changed 1 record (note)"
    assert said in lines
    assert lines.index(said) > lines.index(
        next(x for x in lines if x.startswith("[a] ✓"))
    )


def test_a_change_outside_may_change_is_not_saved_and_the_rest_is(world) -> None:
    go, recs, ctx = world
    out, wf_ctx = go(
        [
            {
                "id": "a",
                "run": 'civex records set "$CIVEX_RECORD_ID" note=kept title=nope',
            }
        ],
        may_change=[{"kind": "doc", "fields": ["note"], "can": ["update"]}],
    )
    data = _data(ctx, recs[0])
    assert data["note"] == "kept" and data["title"] == "t0"
    [refused] = wf_ctx.gate.refused
    assert refused["field"] == "title" and refused["op"] == "update"
    assert refused["reason"] == "changes Title, which this workflow may not change"
