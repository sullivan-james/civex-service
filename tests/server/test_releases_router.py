"""HTTP contract for releases."""

from __future__ import annotations

import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(releases_client: TestClient) -> TestClient:
    return releases_client


def _study(client: TestClient) -> None:
    client.post("/api/schemas", json={"name": "sample"})
    client.post("/api/schemas/sample/fields", json={"name": "site", "type": "string"})
    client.post("/api/schemas/sample/fields", json={"name": "photo", "type": "file"})
    photo = client.put(
        "/api/files/stream?filename=p.jpg",
        content=b"a photo",
        headers={"content-length": "7"},
    )
    assert photo.status_code in (200, 201), photo.text
    for name in ("north", "south"):
        client.post("/api/collections", json={"name": name})
        data = {"site": name, **({"photo": photo.json()} if name == "north" else {})}
        made = client.post(
            f"/api/collections/{name}/records",
            json={"schema_name": "sample", "data": data},
        )
        assert made.status_code == 201, made.text


def test_plan_make_read_cite_verify_and_download(client: TestClient):
    _study(client)
    plan = client.post("/api/releases/plan", json={"collections": ["north"]})
    assert plan.status_code == 200, plan.text
    body = plan.json()
    assert body["records"] == 1 and body["collections"] == {"north": 1}
    assert body["files"] == 1 and body["by_drive"][0]["files"] == 1

    cited = client.patch(
        "/api/citation",
        json={
            "creators": [
                {"given": "Ada", "family": "Lovelace", "orcid": "0000-0002-1825-0097"}
            ],
            "keywords": ["seals"],
        },
    )
    assert cited.status_code == 200, cited.text
    assert cited.json()["creators"][0]["family"] == "Lovelace"
    assert client.get("/api/citation").json()["keywords"] == ["seals"]
    bad = client.patch(
        "/api/citation", json={"creators": [{"family": "X", "orcid": "1234"}]}
    )
    assert bad.status_code == 422 or bad.status_code == 400, bad.text
    lists = client.get("/api/citation/lists").json()
    assert "DataCollector" in lists["roles"] and "CC-BY-4.0" in lists["licences"]

    preview = client.post(
        "/api/releases/citation-preview", json={"name": "v1", "title": "Survey"}
    )
    assert preview.status_code == 200 and "(Version v1)" in preview.json()["text"]
    assert preview.json()["text"].startswith("Lovelace, A. (")

    made = client.post(
        "/api/releases",
        json={
            "name": "v1",
            "title": "Survey",
            "doi": "10.1234/abc",
            "collections": ["north"],
        },
    )
    assert made.status_code == 201, made.text
    body = made.json()
    assert body["content_hash"].startswith("sha256:")
    assert body["scope"] == {"collections": ["north"]}
    assert body["citation"]["creators"][0]["orcid"] == "0000-0002-1825-0097"
    assert body["citation"]["keywords"] == ["seals"] and body["counts"]["files"] == 1
    assert body["file_name"] == "release-v1.civex.zip"

    assert [r["name"] for r in client.get("/api/releases").json()] == ["v1"]
    assert client.get("/api/releases/v1").json()["id"] == body["id"]
    assert (
        client.post("/api/releases", json={"name": "v1", "title": "x"}).status_code
        == 409
    )

    cite = client.get("/api/releases/v1/citation").json()
    assert "(Version v1)" in cite["text"] and cite["bibtex"].startswith("@misc{")
    assert "cff-version: 1.2.0" in cite["cff"] and "orcid" in cite["cff"]

    verified = client.post("/api/releases/v1/verify").json()
    assert verified["matches"] is True and verified["files"] == 1
    deep = client.post("/api/releases/v1/verify?deep=true").json()
    assert deep["matches"] is True and deep["files_read"] == 1

    download = client.get("/api/releases/v1/bundle")
    assert download.status_code == 200 and download.content[:2] == b"PK"
    assert "v1" in download.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(download.content)) as zf:
        names = zf.namelist()
        manifest = json.loads(zf.read("bundle.json"))
    # The records, the citation, and the files the records cite.
    assert "records.jsonl" in names and "CITATION.cff" in names
    assert manifest["files"]["included"] is True and manifest["files"]["count"] == 1
    (file_member,) = [n for n in names if n.startswith("files/")]
    assert file_member.startswith("files/")


def test_the_files_come_out_as_a_folder_or_a_small_zip(client: TestClient):
    _study(client)
    client.post("/api/releases", json={"name": "v1", "title": "Survey"})
    plan = client.post("/api/releases/v1/files/plan").json()
    assert [i["path"] for i in plan["items"]] == [] or plan["files"] == 1
    assert plan["zip_allowed"] is True

    zipped = client.post("/api/releases/v1/files/zip")
    assert zipped.status_code == 200, zipped.text
    names = zipfile.ZipFile(io.BytesIO(zipped.content)).namelist()
    assert {"bagit.txt", "manifest-sha256.txt", "data/CITATION.cff"} <= set(names)
    assert any(n.startswith("data/files/") and n.endswith("p.jpg") for n in names)

    folder = client.post("/api/releases/v1/files/export", json={"mode": "copy"})
    assert folder.status_code == 200, folder.text
    assert folder.json()["copied"] == 1


def test_a_release_is_exported_into_any_folder_in_a_form_read_back_in(
    client: TestClient, tmp_path
):
    """Any folder of this computer, not only a drive set up in Settings; the
    files, and beside them the records as civex reads them back."""
    import pathlib

    _study(client)
    client.post("/api/releases", json={"name": "v1", "title": "Survey"})
    made = client.post(
        "/api/releases/v1/files/export",
        json={"mode": "link", "folder": str(tmp_path)},
    )
    assert made.status_code == 200, made.text
    dest = pathlib.Path(made.json()["dest"])
    assert dest.parent == tmp_path and dest.name == "release-v1"
    names = {p.name for p in dest.iterdir()}
    assert {"bagit.txt", "manifest-sha256.txt", "data"} <= names
    data = {p.name for p in (dest / "data").iterdir()}
    assert "CITATION.cff" in data
    (copy,) = [n for n in data if n.endswith(".civex.zip")]
    with zipfile.ZipFile(dest / "data" / copy) as zf:
        assert "records.jsonl" in zf.namelist()
    # Made again into the same folder, it is refreshed, not refused.
    again = client.post(
        "/api/releases/v1/files/export",
        json={"mode": "copy", "folder": str(tmp_path)},
    )
    assert again.status_code == 200, again.text


def test_correct_withdraw_yank_and_compare(client: TestClient):
    _study(client)
    client.post("/api/releases", json={"name": "v1", "title": "Survey"})
    fixed = client.patch("/api/releases/v1", json={"title": "The survey"})
    assert fixed.status_code == 200 and fixed.json()["title"] == "The survey"
    assert client.patch("/api/releases/v1", json={"doi": "nope"}).status_code == 422

    client.post(
        "/api/collections/south/records",
        json={"schema_name": "sample", "data": {"site": "more"}},
    )
    since = client.post("/api/releases/v1/compare").json()
    assert (since["added"], since["changed"], since["removed"]) == (1, 0, 0)
    assert since["collections"][0]["collection"] == "south"
    listed = client.get("/api/releases/v1/compare/records?kind=added").json()
    assert listed["total"] == 1 and listed["items"][0]["live"]
    assert client.get("/api/releases/v1/compare/records?kind=x").status_code == 422
    assert client.get("/api/releases/v1").json()["compare_in_background"] is False

    gone = client.post("/api/releases/v1/withdraw", json={"reason": "wrong units"})
    assert gone.status_code == 200 and gone.json()["withdrawn_reason"] == "wrong units"

    plan = client.get("/api/releases/v1/yank").json()
    assert plan["files"] == 2 and plan["kept_files"] == 1  # the photo is a record's
    # Can't be undone: only with the release's name typed.
    unsure = client.post("/api/releases/v1/yank", json={"reason": "consent"})
    assert unsure.status_code == 422, unsure.text
    yanked = client.post("/api/releases/v1/yank?confirm=v1", json={"reason": "consent"})
    assert yanked.status_code == 200 and yanked.json()["yanked_reason"] == "consent"
    assert client.get("/api/releases/v1/bundle").status_code == 404
    assert client.post("/api/releases/v1/files/plan").status_code == 422
    assert client.get("/api/releases/nope").status_code == 404


def test_a_purge_plan_names_the_releases_keeping_files(client: TestClient):
    _study(client)
    client.post("/api/releases", json={"name": "v1", "title": "Survey"})
    (rec,) = client.get("/api/collections/north/records").json()["items"]
    assert client.delete(f"/api/records/{rec['id']}").status_code in (200, 204)
    plan = client.get(f"/api/records/{rec['id']}/purge-plan").json()
    assert plan == {"records": 1, "kept_by_releases": {"v1": 1}}


def test_a_release_is_written_straight_into_a_folder(client: TestClient, tmp_path):
    import zipfile

    _study(client)
    client.post("/api/releases", json={"name": "v1", "title": "Survey"})
    saved = client.post(
        "/api/releases/v1/save", json={"open": False, "folder": str(tmp_path)}
    )
    assert saved.status_code == 200, saved.text
    path = saved.json()["path"]
    assert path.startswith(str(tmp_path))
    with zipfile.ZipFile(path) as zf:
        assert "release.json" in zf.namelist()
    assert client.post("/api/releases/v9/save", json={"open": False}).status_code == 404
    assert (
        client.post(
            "/api/releases/v1/save",
            json={"folder": str(tmp_path / "nowhere"), "open": False},
        ).status_code
        == 404
    )


def test_the_bundle_lists_a_file_it_cannot_read_and_keeps_an_empty_one(
    client: TestClient,
):
    from civex.config import load_config
    from civex.context import build_local_context

    client.post("/api/schemas", json={"name": "sample"})
    client.post("/api/schemas/sample/fields", json={"name": "a", "type": "file"})
    client.post("/api/schemas/sample/fields", json={"name": "b", "type": "file"})
    gone = client.put(
        "/api/files/stream?filename=g.bin",
        content=b"gone",
        headers={"content-length": "4"},
    ).json()
    empty = client.put(
        "/api/files/stream?filename=e.bin",
        content=b"",
        headers={"content-length": "0"},
    ).json()
    client.post("/api/collections", json={"name": "c"})
    client.post(
        "/api/collections/c/records",
        json={"schema_name": "sample", "data": {"a": gone, "b": empty}},
    )
    made = client.post("/api/releases", json={"name": "v1", "title": "T"})
    assert made.status_code == 201
    ctx = build_local_context(load_config())
    ctx.file_svc.discard(gone["sha256"])
    ctx.commit()
    ctx.close()
    answer = client.get("/api/releases/v1/bundle")
    assert answer.status_code == 200
    with zipfile.ZipFile(io.BytesIO(answer.content)) as zf:
        manifest = json.loads(zf.read("bundle.json"))
        names = zf.namelist()
    assert manifest["files"]["missing"] == [gone["sha256"]]
    assert f"files/{empty['sha256']}" in names


def test_created_range_selects_records_and_scopes_a_release(client: TestClient):
    _study(client)
    past, future = "2000-01-01T00:00:00", "2999-01-01T00:00:00"
    url = "/api/collections/north/records"

    def listed(**params: str) -> list:
        res = client.get(url, params=params)
        assert res.status_code == 200, res.text
        return res.json()["items"]

    assert len(listed()) == 1
    assert len(listed(created_after=past)) == 1
    assert listed(created_after=future) == []
    assert listed(created_before=past) == []
    assert len(listed(created_before=future)) == 1
    plan = client.post(
        "/api/releases/plan",
        json={"query": {"schema_name": "sample", "created_after": past}},
    )
    assert plan.status_code == 200 and plan.json()["records"] == 2
    none = client.post(
        "/api/releases/plan",
        json={"query": {"schema_name": "sample", "created_before": past}},
    )
    assert none.status_code == 200 and none.json()["records"] == 0


def test_a_release_plan_counts_the_files_the_store_lacks(client: TestClient):
    from civex.config import load_config
    from civex.context import build_local_context

    client.post("/api/schemas", json={"name": "sample"})
    client.post("/api/schemas/sample/fields", json={"name": "a", "type": "file"})
    client.post("/api/schemas/sample/fields", json={"name": "b", "type": "file"})
    files = {}
    for name, body in (("kept", b"kept"), ("gone", b"gone!")):
        files[name] = client.put(
            f"/api/files/stream?filename={name}.bin",
            content=body,
            headers={"content-length": str(len(body))},
        ).json()
    client.post("/api/collections", json={"name": "c"})
    client.post(
        "/api/collections/c/records",
        json={
            "schema_name": "sample",
            "data": {"a": files["kept"], "b": files["gone"]},
        },
    )
    client.post("/api/releases", json={"name": "v1", "title": "T"})
    whole = client.post("/api/releases/v1/files/plan").json()
    assert whole["missing"] == {"files": 0, "bytes": 0}

    ctx = build_local_context(load_config())
    ctx.file_svc.discard(files["gone"]["sha256"])
    ctx.commit()
    ctx.close()
    plan = client.post("/api/releases/v1/files/plan").json()
    assert (plan["total"], plan["available"]) == (2, 1)
    assert plan["missing"] == {"files": 1, "bytes": 5}
    assert plan["complete"] is False


def test_a_releases_files_can_be_listed_with_the_inventory(client: TestClient):
    from civex.config import load_config
    from civex.context import build_local_context

    _study(client)
    client.post("/api/releases", json={"name": "v1", "title": "Survey"})
    ctx = build_local_context(load_config())
    with ctx.release_svc.file_access("v1") as (access, selection):
        listed = access.listing(selection)
    ctx.close()
    assert listed.total == 1 and [i.filename for i in listed.items] == ["p.jpg"]
    assert sum(p.files for p in listed.summary) == 1


def test_discard_a_held_back_release_over_http(client: TestClient):
    _study(client)
    made = client.post(
        "/api/releases", json={"name": "v1", "title": "Survey", "publish": False}
    )
    assert made.status_code == 201 and made.json()["published_at"] is None
    assert client.get("/api/releases/v1/citation").status_code == 422
    assert client.post("/api/releases/v1/files/zip").status_code == 422
    assert (
        client.post("/api/releases/v1/files/plan").status_code == 200
    )  # the inventory
    assert (
        client.post(
            "/api/releases/v1/files/export", json={"mode": "copy", "folder": "/x"}
        ).status_code
        == 422
    )
    held = client.post("/api/releases/v1/yank?confirm=v1", json={"reason": "r"})
    assert held.status_code == 409
    assert (
        client.post("/api/releases/v1/withdraw", json={"reason": "r"}).status_code
        == 409
    )
    assert client.post("/api/releases/v1/discard").status_code == 204
    assert client.get("/api/releases/v1").status_code == 404
    client.post("/api/releases", json={"name": "v1", "title": "Survey"})
    refused = client.post("/api/releases/v1/discard")
    assert refused.status_code == 409
    assert "is published" in refused.json()["detail"]


def test_a_held_back_release_has_an_inventory_but_no_downloads(client: TestClient):
    _study(client)
    made = client.post(
        "/api/releases",
        json={
            "name": "v1",
            "title": "Survey",
            "collections": ["north"],
            "publish": False,
        },
    )
    assert made.status_code == 201, made.text
    plan = client.post("/api/releases/v1/files/plan")
    assert plan.status_code == 200, plan.text
    body = plan.json()
    assert (body["total"], body["available"], body["missing"]["files"]) == (1, 1, 0)
    for path in ("files/zip", "files/export"):
        assert client.post(f"/api/releases/v1/{path}").status_code in (422, 501)
    assert client.get("/api/releases/v1/bundle").status_code == 422


def test_the_editor_round_trips_and_blank_inputs_are_absent(client: TestClient):
    """What the app's Citation page sends: the citation as read, and a freshly
    added row whose inputs are still empty strings."""
    full = {
        "title": "Seal survey",
        "creators": [{"type": "person", "given": "Ada", "family": "Lovelace"}],
        "licence": {"spdx_id": "CC-BY-4.0"},
        "publisher": "Example Data",
    }
    assert client.patch("/api/citation", json=full).status_code == 200
    read = client.get("/api/citation").json()
    again = client.patch("/api/citation", json=read)
    assert again.status_code == 200, again.text
    assert again.json() == read

    blank = client.patch(
        "/api/citation",
        json={
            **read,
            "creators": [
                *read["creators"],
                {
                    "type": "person",
                    "given": "",
                    "family": "Hopper",
                    "orcid": "",
                    "affiliations": [{"name": "Navy", "ror": ""}],
                },
            ],
            "contributors": [],
            "language": "",
            "publisher": "",
            "licence": {"spdx_id": "", "name": "", "url": ""},
            "funding": [{"funder_name": "Fund", "funder_id": "", "award_number": ""}],
            "related_identifiers": [],
        },
    )
    assert blank.status_code == 200, blank.text
    got = blank.json()
    hopper = got["creators"][1]
    assert not hopper.get("given") and not hopper.get("orcid")
    assert not hopper["affiliations"][0].get("ror")
    assert got["language"] is None and got["publisher"] is None
    assert got["licence"] is None
    assert not got["funding"][0].get("funder_id")


def _kind_without_files(client: TestClient) -> None:
    _study(client)
    client.post("/api/schemas", json={"name": "visit"})
    client.post(
        "/api/schemas/visit/fields",
        json={"name": "notes", "type": "string", "description": "kept back"},
    )
    made = client.post(
        "/api/collections/north/records",
        json={"schema_name": "visit", "data": {"notes": "calm"}},
    )
    assert made.status_code == 201, made.text
    client.patch("/api/citation", json={"creators": [{"family": "Lovelace"}]})
    made = client.post(
        "/api/releases",
        json={
            "name": "v1",
            "title": "Survey",
            "views": ["civex", "bagit", "datapackage"],
        },
    )
    assert made.status_code in (200, 201), made.text


def test_a_zip_of_a_release_is_the_same_bytes_every_time(client: TestClient):
    _kind_without_files(client)
    first = client.post("/api/releases/v1/files/zip")
    second = client.post("/api/releases/v1/files/zip")
    assert first.status_code == 200, first.text
    assert first.content == second.content


def test_a_kind_without_files_has_its_table_beside_the_files(client: TestClient):
    _kind_without_files(client)
    zipped = zipfile.ZipFile(
        io.BytesIO(client.post("/api/releases/v1/files/zip").content)
    )
    names = set(zipped.namelist())
    assert {"data/tables/visit.csv", "data/tables/sample.csv"} <= names
    package = json.loads(zipped.read("data/datapackage.json"))
    assert {"visit", "sample"} <= {r["name"] for r in package["resources"]}
    assert any(n.startswith("data/files/") for n in names)


def test_the_bundle_download_leaves_descriptions_out_when_told(client: TestClient):
    _kind_without_files(client)
    whole = client.get("/api/releases/v1/bundle").content
    assert b"kept back" in zipfile.ZipFile(io.BytesIO(whole)).read("structure.json")
    assert (
        client.patch("/api/releases/v1", json={"descriptions": False}).status_code
        == 200
    )
    without = zipfile.ZipFile(io.BytesIO(client.get("/api/releases/v1/bundle").content))
    for name in without.namelist():
        assert b"kept back" not in without.read(name), name
    assert json.loads(without.read("release.json"))["left_out"] == ["descriptions"]
    assert json.loads(without.read("bundle.json"))["files"]["count"] == 1


def _client_as(project_dir, perms=None) -> TestClient:  # noqa: ANN001
    import dataclasses

    from civex.config import load_config_at
    from civex.domain.features import LOCAL_FEATURES, RELEASES
    from civex.domain.permissions import EVERYTHING
    from civex.project import Project
    from civex.server.app import create_app

    features = LOCAL_FEATURES | {RELEASES}
    app = create_app(features=features)
    app.state.project_resolver = lambda request: dataclasses.replace(
        Project.local(load_config_at(project_dir)),
        features=features,
        permissions=perms or EVERYTHING,
    )
    return TestClient(app, raise_server_exceptions=False)


def test_code_review_over_http(ctx, project_dir):  # noqa: ANN001
    from civex.domain import permissions as p
    from civex.domain.permissions import Permissions

    folder = ctx.config.civex_dir / "workflows"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "tidy.yaml").write_text("name: tidy\nenabled: true\nsteps: []\n")
    ctx.workflow_svc.write_script("steps/tidy/load.sh", "PGPASSWORD=hunter2 psql\n")
    ctx.release_svc.create("v1", "Survey", include_workflows=True, publish=False)
    ctx.commit()
    client = _client_as(project_dir)
    release = client.get("/api/releases/v1").json()
    code = release["code"]
    flagged = code["files"][0]
    assert code["needed"] and flagged["name"] == "steps/tidy/load.sh"
    assert flagged["line"] == 1 and flagged["flag"] and not flagged["included"]
    # Its maker reads each file; nothing but the listed files is shown.
    shown = client.get("/api/releases/v1/code/steps/tidy/load.sh")
    assert shown.status_code == 200 and "psql" in shown.json()["text"]
    assert client.get("/api/releases/v1/code/release.json").status_code == 404
    # Publishing waits for the look: 409, its own error.
    held = client.post("/api/releases/v1/publish")
    assert held.status_code == 409, held.text
    # Someone who may not make releases can neither read nor confirm.
    reader = _client_as(project_dir, Permissions.of(p.READ))
    body = {"hash": code["hash"], "include": [flagged["name"]]}
    assert reader.post("/api/releases/v1/code-review", json=body).status_code == 403
    assert reader.get("/api/releases/v1/code/steps/tidy/load.sh").status_code == 403
    stale = client.post("/api/releases/v1/code-review", json={**body, "hash": "x"})
    assert stale.status_code == 422, stale.text
    seen = client.post("/api/releases/v1/code-review", json=body)
    assert seen.status_code == 200, seen.text
    got = seen.json()["code"]
    assert not got["needed"] and got["files"][0]["included"]
    assert client.post("/api/releases/v1/publish").status_code == 200
