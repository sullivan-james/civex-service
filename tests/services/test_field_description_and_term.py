"""A field has a description; fields and schemas may name a vocabulary term
(an absolute IRI). Both go wherever a field's label goes: the API, a
design, a bundle, a release's structure and sync."""

from __future__ import annotations

from pathlib import Path

import pytest

from civex.context import AppContext
from civex.domain import design as d
from civex.domain.bundle import ExportOptions
from civex.domain.exceptions import ValidationError
from civex.domain.release import structure_of
from civex.testing.projects import Projects

DEPTH = "http://vocab.nerc.ac.uk/collection/P01/current/ADEPZZ01/"
SAMPLE = "http://purl.obolibrary.org/obo/OBI_0000747"


def _made(ctx: AppContext) -> None:
    ctx.schema_svc.create("sample", term=SAMPLE)
    ctx.schema_svc.add_field(
        "sample", "depth", "float", description="Below the surface", term=DEPTH
    )
    ctx.commit()


def test_a_field_keeps_its_description_and_term(ctx: AppContext) -> None:
    _made(ctx)
    schema = ctx.schema_svc.get("sample")
    (depth,) = schema.fields
    assert (schema.term, depth.description, depth.term) == (
        SAMPLE,
        "Below the surface",
        DEPTH,
    )
    ctx.schema_svc.update_field("sample", "depth", description="")
    (depth,) = ctx.schema_svc.get("sample").fields
    assert depth.description is None and depth.term == DEPTH
    ctx.schema_svc.update_field("sample", "depth", term=None)
    ctx.schema_svc.update("sample", term="")
    schema = ctx.schema_svc.get("sample")
    assert schema.term is None and schema.fields[0].term is None


def test_a_term_that_is_not_an_iri_is_refused(ctx: AppContext) -> None:
    _made(ctx)
    with pytest.raises(ValidationError, match="IRI"):
        ctx.schema_svc.update_field("sample", "depth", term="depth in metres")
    with pytest.raises(ValidationError, match="IRI"):
        ctx.schema_svc.add_field("sample", "x", "string", term="nope")
    with pytest.raises(ValidationError, match="IRI"):
        ctx.schema_svc.update("sample", term="nope")


def test_a_description_longer_than_its_column_is_refused(ctx: AppContext) -> None:
    _made(ctx)
    long = "x" * 1001
    with pytest.raises(ValidationError, match="longer than 1000"):
        ctx.schema_svc.update_field("sample", "depth", description=long)
    with pytest.raises(ValidationError, match="longer than 1000"):
        ctx.schema_svc.add_field("sample", "x", "string", description=long)
    with pytest.raises(ValidationError, match="longer than 1000"):
        ctx.schema_svc.update("sample", description=long)
    ctx.schema_svc.update_field("sample", "depth", description="x" * 1000)


def test_the_api_reads_and_writes_them(client) -> None:
    assert (
        client.post("/api/schemas", json={"name": "s", "term": SAMPLE}).status_code
        == 201
    )
    made = client.post(
        "/api/schemas/s/fields",
        json={"name": "depth", "type": "float", "description": "d", "term": DEPTH},
    )
    assert made.status_code == 201, made.text
    assert (made.json()["description"], made.json()["term"]) == ("d", DEPTH)
    changed = client.patch("/api/schemas/s/fields/depth", json={"description": "e"})
    assert changed.status_code == 200 and changed.json()["description"] == "e"
    assert changed.json()["term"] == DEPTH  # left as it was
    refused = client.patch("/api/schemas/s/fields/depth", json={"term": "x"})
    assert refused.status_code == 422
    too_long = client.patch(
        "/api/schemas/s/fields/depth", json={"description": "x" * 1001}
    )
    assert too_long.status_code == 422
    assert client.get("/api/schemas/s").json()["term"] == SAMPLE


def test_a_design_carries_them_and_a_change_to_one_is_safe(ctx: AppContext) -> None:
    _made(ctx)
    base = ctx.design_svc.current()
    (depth,) = base["schemas"][0]["fields"]
    assert (depth["description"], depth["term"]) == ("Below the surface", DEPTH)
    wanted = d.normalise(base)
    wanted["schemas"][0]["term"] = None
    wanted["schemas"][0]["fields"][0]["description"] = "Metres down"
    changes = ctx.design_svc.changes(None, wanted)
    assert {(c.target, c.attr, c.safe) for c in changes} == {
        ("schema", "term", True),
        ("field", "description", True),
    }
    result = ctx.design_svc.apply(None, wanted, [c.key for c in changes])
    assert not result.failed
    schema = ctx.schema_svc.get("sample")
    assert schema.term is None and schema.fields[0].description == "Metres down"


def test_a_bundle_and_a_release_structure_carry_them(
    ctx: AppContext, tmp_path: Path
) -> None:
    _made(ctx)
    path = tmp_path / "b.civex.zip"
    ctx.bundle_svc.export(path, ExportOptions(include_files=False))
    projects = Projects(tmp_path / "others")
    try:
        other = projects("other")
        other.bundle_svc.import_bundle(path)
        other.commit()
        schema = other.schema_svc.get("sample")
        assert schema.term == SAMPLE
        assert (schema.fields[0].description, schema.fields[0].term) == (
            "Below the surface",
            DEPTH,
        )
    finally:
        projects.close()
    structure = structure_of(ctx.schema_svc.list_all(), [])
    (field,) = structure["schemas"][0]["fields"]
    assert structure["schemas"][0]["term"] == SAMPLE
    assert (field["description"], field["term"]) == ("Below the surface", DEPTH)
