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


def test_step_folders_are_listed_with_their_options(client: TestClient) -> None:
    assert client.get("/api/workflows/build/step-folders").json() == []
    put = client.put
    put(
        "/api/workflows/scripts/steps/build/stats/step.yaml",
        json={
            "content": "name: Stats\noptions:\n  n: {type: integer, label: N, default: 3}\n"
            "run: ls\n"
        },
    )
    put("/api/workflows/scripts/steps/build/bad/step.yaml", json={"content": "x: 1\n"})
    found = client.get("/api/workflows/build/step-folders").json()
    assert [f["path"] for f in found] == ["bad", "stats"]
    assert "isn't a key of a step" in found[0]["error"]
    assert found[1]["name"] == "Stats"
    assert found[1]["options"][0]["default"] == 3
    # saving a workflow that uses one checks it against the folder
    wf = "name: build\nsteps:\n  - id: s\n    uses: ./stats\n    with: {n: x}\n"
    bad = client.put("/api/workflows/build", json={"content": wf})
    assert bad.status_code == 422 and "whole number" in str(bad.json())
    ok = client.put("/api/workflows/build", json={"content": wf.replace("x", "5")})
    assert ok.status_code == 200


def test_a_file_of_the_workflows_folder_can_be_removed(client) -> None:
    path = "/api/workflows/scripts/steps/build/old.c"
    assert client.put(path, json={"content": "int main(){}"}).status_code == 200
    assert client.delete(path).status_code == 204
    assert client.get(path).json()["content"] is None
    assert client.delete(path).status_code == 404


def test_example_file_names_say_which_record_they_would_attach_to(
    client, ctx, make_schema, make_collection, make_record
) -> None:
    make_schema("rec", fields=[("title", "string")])
    ctx.schema_svc.create("sel", parent="rec")
    ctx.schema_svc.add_field("sel", "number", "integer")
    make_collection("c")
    parent = make_record("c", "rec", {"title": "p"})
    ctx.record_svc.add("c", "sel", {"number": 7}, parent_record_id=str(parent.id))
    ctx.commit()
    got = client.post(
        "/api/workflows/preview-files",
        json={
            "names": ["sel_07.wav", "sel_99.wav", "other.wav"],
            "schema": "sel",
            "match_on": "number",
            "pattern": r"sel_(\d+)",
            "workflow_schema": "rec",
        },
    )
    assert got.status_code == 200, got.text
    rows = {r["name"]: r for r in got.json()}
    assert rows["sel_07.wav"]["key"] == "7" and rows["sel_07.wav"]["record_id"]
    assert rows["sel_99.wav"]["key"] == "99" and rows["sel_99.wav"]["record_id"] is None
    assert rows["other.wav"]["key"] is None


def test_sources_and_input_columns_answer_without_a_try(
    client, ctx, make_schema, make_collection, make_record
) -> None:
    make_schema("doc", fields=[("title", "string")])
    make_collection("c")
    make_record("c", "doc", {"title": "t"})
    ctx.commit()
    yaml = (
        "name: w\nrecord_schema: doc\nsteps:\n"
        "  - id: a\n    run: ls\n    outputs: [rows]\n"
        "  - id: b\n    run: ls\n    inputs: {rows: a.rows}\n"
    )
    got = client.post(
        "/api/workflows/sources", json={"content": yaml, "step": 1, "want": "table"}
    )
    assert got.status_code == 200, got.text
    groups = got.json()
    assert groups[0]["origin"] == "record"
    (entry,) = next(g for g in groups if g.get("id") == "a")["entries"]
    assert entry["ref"] == "a.rows" and entry["used_by"] == 1 and entry["available"]
    cols = client.post(
        "/api/workflows/input-columns",
        json={"content": yaml, "step": 1, "input": "rows"},
    ).json()
    assert cols == {"source": "a.rows", "rows": None, "columns": None}


def test_a_made_up_input_is_listed_as_a_sample_input_and_can_be_removed(
    client, ctx, make_schema, make_collection, make_record
) -> None:
    make_schema("doc", fields=[("title", "string")])
    make_collection("c")
    make_record("c", "doc", {"title": "t"})
    ctx.commit()
    yaml = (
        "name: standin\nrecord_schema: doc\nsteps:\n"
        "  - id: a\n    run: ls\n    outputs: [rows]\n"
        "  - id: b\n    run: ls\n    inputs: {rows: a.rows}\n"
    )
    base = {"content": yaml, "step": 1, "input": "rows"}
    put = client.post(
        "/api/workflows/stand-in",
        json={**base, "kind": "table", "text": "n,x\n1,a\n2,b\n"},
    )
    assert put.status_code == 200, put.text
    groups = client.post(
        "/api/workflows/sources", json={"content": yaml, "step": 1}
    ).json()
    (entry,) = next(g for g in groups if g.get("id") == "a")["entries"]
    assert entry["stand_in"] is True and entry["preview"].startswith("2 rows")
    client.post("/api/workflows/stand-in", json={**base, "text": None})
    groups = client.post(
        "/api/workflows/sources", json={"content": yaml, "step": 1}
    ).json()
    (entry,) = next(g for g in groups if g.get("id") == "a")["entries"]
    assert entry["stand_in"] is False
