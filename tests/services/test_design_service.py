"""A copy follows its original's design: what the original changed since the
copy (its design then is `base`), with how many of the copy's records each
harmful change could affect, made here a chosen few at a time. Nothing held is
deleted: a removed field is hidden and can be restored."""

from __future__ import annotations

from pathlib import Path

import pytest

from civex.context import AppContext
from civex.domain.bundle import ExportOptions
from civex.domain.query import RecordQuery
from civex.domain.exceptions import NotFoundError
from civex.config import FileConfigStore, load_config_at
from civex.context import build_context, build_local_context
from civex.domain.permissions import CHANGE_STRUCTURE, EVERYTHING
from civex.project import Project, scaffold_project
from civex.testing.projects import Projects


@pytest.fixture()
def copy(tmp_path: Path):
    projects = Projects(tmp_path / "copies")
    yield projects("copy")
    projects.close()


def _origin(ctx: AppContext) -> None:
    ctx.schema_svc.create("sample")
    ctx.schema_svc.add_field("sample", "code", "string")
    ctx.schema_svc.add_field("sample", "depth", "float", restrictions={"max": 100})
    ctx.schema_svc.add_field(
        "sample", "kind", "string", restrictions={"choices": ["a", "b"]}
    )
    ctx.schema_svc.add_field("sample", "note", "string")
    ctx.collection_svc.create("field")
    ctx.collection_svc.create("spare")
    ctx.commit()


def _copy_of(ctx: AppContext, into: AppContext, tmp_path: Path) -> dict:
    """`into` made from `ctx` as a host copies a project (a bundle with its
    records), and the design it was copied at."""
    base = ctx.design_svc.current()
    path = tmp_path / "copy.civex.zip"
    ctx.bundle_svc.export(path, ExportOptions(include_files=False))
    into.bundle_svc.import_bundle(path)
    into.commit()
    return base


def test_current_carries_ids_and_matches_the_bundle_shape(ctx: AppContext) -> None:
    _origin(ctx)
    design = ctx.design_svc.current()
    sample = design["schemas"][0]
    assert sample["name"] == "sample" and sample["id"]
    assert [f["name"] for f in sample["fields"]] == ["code", "depth", "kind", "note"]
    assert all(f["id"] for f in sample["fields"])
    assert {c["name"] for c in design["collections"]} == {"field", "spare"}


def test_changes_since_the_copy_with_what_they_affect(
    ctx: AppContext, copy: AppContext, tmp_path: Path
) -> None:
    _origin(ctx)
    ctx.record_svc.add(
        "field", "sample", {"code": "x1", "depth": 80, "kind": "b", "note": "n"}
    )
    ctx.record_svc.add("field", "sample", {"code": "x2", "depth": 20, "kind": "a"})
    ctx.record_svc.add("field", "sample", {"code": "x2", "depth": 5})
    ctx.commit()
    base = _copy_of(ctx, copy, tmp_path)

    ctx.schema_svc.add_field("sample", "site", "string")
    ctx.schema_svc.update_field("sample", "code", new_name="sample_code")
    ctx.schema_svc.update_field("sample", "depth", restrictions={"max": 50})
    ctx.schema_svc.update_field("sample", "kind", restrictions={"choices": ["a"]})
    ctx.schema_svc.delete_field("sample", "note")
    ctx.collection_svc.delete("spare")
    ctx.collection_svc.create("lab")
    ctx.commit()
    wanted = ctx.design_svc.current()

    found = {
        c.key.split(":", 1)[0] + ":" + (c.field or c.collection or ""): c
        for c in copy.design_svc.changes(base, wanted)
    }
    assert found["field+:site"].safe
    assert found["field:code"].kind == "rename" and found["field:code"].safe
    assert found["collection+:lab"].safe
    depth = next(c for c in found.values() if c.field == "depth")
    assert not depth.safe and depth.records == 1  # 80 > 50
    kind = next(c for c in found.values() if c.field == "kind" and c.kind == "change")
    assert kind.records == 1  # 'b'
    assert found["field-:note"].records == 1
    spare = found["collection-:spare"]
    assert spare.records == 0 and spare.applicable


def test_apply_safe_then_a_removal_values_kept(
    ctx: AppContext, copy: AppContext, tmp_path: Path
) -> None:
    _origin(ctx)
    ctx.record_svc.add("field", "sample", {"code": "x1", "note": "kept"})
    ctx.commit()
    base = _copy_of(ctx, copy, tmp_path)
    ctx.schema_svc.add_field("sample", "site", "string")
    ctx.schema_svc.update_field("sample", "code", new_name="sample_code", label="Code")
    ctx.schema_svc.delete_field("sample", "note")
    ctx.collection_svc.create("lab")
    ctx.commit()
    wanted = ctx.design_svc.current()

    changes = copy.design_svc.changes(base, wanted)
    safe = [c.key for c in changes if c.safe]
    result = copy.design_svc.apply(base, wanted, safe)
    assert result.failed == {} and sorted(result.applied) == sorted(safe)
    names = [f.name for f in copy.schema_svc.get("sample").fields]
    assert "site" in names and "sample_code" in names and "code" not in names
    assert (
        copy.schema_svc.get("sample").fields[names.index("sample_code")].label == "Code"
    )
    assert copy.collection_svc.get("lab")

    left = copy.design_svc.changes(result.base, wanted)
    assert [(c.kind, c.field) for c in left] == [("remove", "note")]
    removal = left[0]
    done = copy.design_svc.apply(result.base, wanted, [removal.key])
    assert done.applied == [removal.key]
    assert copy.design_svc.changes(done.base, wanted) == []
    # Hidden, not deleted: restored, the record shows its value again.
    gone = copy.schema_svc.get("sample").deleted_fields
    assert [f.name for f in gone] == ["note"]
    copy.schema_svc.restore_field("sample", gone[0].id)
    copy.commit()
    page = next(copy.record_svc.stream_records(RecordQuery(schema="sample")))
    assert page[0].data.get("note") == "kept"


def test_a_type_change_hides_the_old_values(
    ctx: AppContext, copy: AppContext, tmp_path: Path
) -> None:
    _origin(ctx)
    ctx.record_svc.add("field", "sample", {"code": "x1"})
    ctx.commit()
    base = _copy_of(ctx, copy, tmp_path)
    ctx.schema_svc.delete_field("sample", "code")
    ctx.schema_svc.add_field("sample", "code", "integer")
    ctx.commit()
    wanted = ctx.design_svc.current()
    # Removed and added again is not the same field (new id): two changes.
    kinds = sorted(
        c.kind for c in copy.design_svc.changes(base, wanted) if c.target == "field"
    )
    assert kinds == ["add", "remove"]

    # A type change in place (as a design document can say).
    retyped = ctx.design_svc.current()
    base2 = copy.design_svc.current()
    wanted2 = {**base2, "schemas": [dict(s) for s in base2["schemas"]]}
    sample = wanted2["schemas"][0]
    sample["fields"] = [
        {**f, "type": "integer"} if f["name"] == "depth" else f
        for f in sample["fields"]
    ]
    del retyped
    change = next(c for c in copy.design_svc.changes(base2, wanted2))
    assert change.attr == "type" and not change.safe
    result = copy.design_svc.apply(base2, wanted2, [change.key])
    assert result.failed == {}
    fields = {f.name: f for f in copy.schema_svc.get("sample").fields}
    assert fields["depth"].dtype == "integer"
    assert "depth" in {f.name for f in copy.schema_svc.get("sample").deleted_fields}


def test_a_schema_or_collection_holding_records_is_kept(
    ctx: AppContext, copy: AppContext, tmp_path: Path
) -> None:
    _origin(ctx)
    ctx.record_svc.add("field", "sample", {"code": "x1"})
    ctx.commit()
    base = _copy_of(ctx, copy, tmp_path)
    wanted = {"schemas": [], "collections": []}
    changes = {c.key: c for c in copy.design_svc.changes(base, wanted)}
    held = [c for c in changes.values() if c.records]
    assert held and all(not c.applicable for c in held)
    result = copy.design_svc.apply(base, wanted, list(changes))
    assert set(result.failed) == {c.key for c in held}
    assert copy.schema_svc.get("sample")
    assert copy.collection_svc.get("field")


def test_apply_takes_the_permission_to_change_the_design(tmp_path: Path) -> None:
    root = tmp_path / "locked"
    scaffold_project(root)
    owner = build_local_context(load_config_at(root))
    _origin(owner)
    base = owner.design_svc.current()
    wanted = {**base, "collections": [*base["collections"], {"name": "lab"}]}
    locked = build_context(
        Project(
            config=load_config_at(root),
            config_store=FileConfigStore(root),
            actor="Dr Example",
            permissions=EVERYTHING.lacking(CHANGE_STRUCTURE),
        )
    )
    try:
        result = locked.design_svc.apply(None, wanted, ["collection+:lab"])
        assert set(result.failed) == {"collection+:lab"}
        with pytest.raises(NotFoundError):
            locked.collection_svc.get("lab")
    finally:
        locked.close()
        owner.close()


def test_the_design_routes(client, tmp_path: Path) -> None:
    client.post("/api/schemas", json={"name": "sample"})
    design = client.get("/api/design").json()
    assert [s["name"] for s in design["schemas"]] == ["sample"]
    wanted = {**design, "collections": [*design["collections"], {"name": "lab"}]}
    found = client.post("/api/design/changes", json={"wanted": wanted}).json()[
        "changes"
    ]
    assert [(c["key"], c["safe"]) for c in found] == [("collection+:lab", True)]
    done = client.post(
        "/api/design/apply", json={"wanted": wanted, "keys": ["collection+:lab"]}
    ).json()
    assert done["applied"] == ["collection+:lab"] and done["failed"] == {}
    assert (
        client.post("/api/design/changes", json={"wanted": wanted}).json()["changes"]
        == []
    )


def test_applying_again_with_the_old_base_catches_up(
    ctx: AppContext, copy: AppContext, tmp_path: Path
) -> None:
    """A caller that lost the base `apply` returned asks again with the old
    one: what was made counts as made, nothing fails, and it catches up."""
    _origin(ctx)
    base = _copy_of(ctx, copy, tmp_path)
    ctx.schema_svc.update("sample", new_name="specimen")
    ctx.schema_svc.update_field("specimen", "code", new_name="specimen_code")
    ctx.schema_svc.add_field("specimen", "site", "string")
    ctx.schema_svc.delete_field("specimen", "note")
    ctx.collection_svc.create("lab")
    ctx.commit()
    wanted = ctx.design_svc.current()
    keys = [c.key for c in copy.design_svc.changes(base, wanted)]
    first = copy.design_svc.apply(base, wanted, keys)
    assert first.failed == {}
    again = copy.design_svc.apply(base, wanted, keys)
    assert again.failed == {} and sorted(again.applied) == sorted(keys)
    assert copy.design_svc.changes(again.base, wanted) == []


def test_an_addition_of_something_here_otherwise_is_harmful(
    ctx: AppContext, copy: AppContext, tmp_path: Path
) -> None:
    _origin(ctx)
    ctx.record_svc.add("field", "sample", {"code": "x1", "note": "kept"})
    ctx.record_svc.add("field", "sample", {"code": "x2"})
    ctx.commit()
    base = _copy_of(ctx, copy, tmp_path)
    # The original removes `note` (the copy keeps it, not applied) and adds
    # a new `note` of another type.
    ctx.schema_svc.delete_field("sample", "note")
    ctx.schema_svc.add_field("sample", "note", "integer")
    ctx.commit()
    wanted = ctx.design_svc.current()
    found = copy.design_svc.changes(base, wanted)
    add = next(c for c in found if c.kind == "add" and c.field == "note")
    assert not add.safe and "already here" in add.reason
    assert add.records == 1  # the one record holding a value in the field hidden
    result = copy.design_svc.apply(base, wanted, [add.key])
    assert result.applied == [add.key]
    fields = {f.name: f for f in copy.schema_svc.get("sample").fields}
    assert fields["note"].dtype == "integer"
    assert "note" in {f.name for f in copy.schema_svc.get("sample").deleted_fields}


def test_new_schemas_go_in_together_so_references_find_each_other(
    ctx: AppContext, copy: AppContext, tmp_path: Path
) -> None:
    _origin(ctx)
    base = _copy_of(ctx, copy, tmp_path)
    wanted = ctx.design_svc.current()
    wanted["schemas"] = [
        *wanted["schemas"],
        {
            "name": "visit",
            "fields": [
                {
                    "name": "site",
                    "type": "reference",
                    "restrictions": {"schema": "place"},
                }
            ],
        },
        {"name": "place", "fields": [{"name": "title", "type": "string"}]},
    ]
    keys = [c.key for c in copy.design_svc.changes(base, wanted)]
    result = copy.design_svc.apply(base, wanted, keys)
    assert result.failed == {}
    assert copy.schema_svc.get("visit").fields[0].restrictions == {"schema": "place"}


def test_a_change_response_carries_why_it_failed() -> None:
    from civex.server.models import DesignChangeResponse

    r = DesignChangeResponse(
        key="k", kind="add", target="field", safe=False, reason="x", failed="no room"
    )
    assert r.failed == "no room"
