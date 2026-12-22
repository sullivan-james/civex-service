"""The civex concepts a crosswalk must account for, read from civex's model.

Nothing here is a hand-kept list of types or attributes: a new field type,
restriction key or DTO attribute appears in `live_concepts()` by itself, and
the registry check then fails until `registry.yaml` says what each standard
does with it (or, for an attribute, why it needs no row).

Keys:

* `field.<type>` for every type in `FIELD_TYPES`;
* `field.<type>.restriction.<key>` for every restriction a type takes;
* `<entity>.<attribute>` for every attribute of the DTOs in `ENTITIES`;
* `project.id` and `record.iri`, read from the bundle manifest and `iris`;
* the few concepts with no attribute of their own (`STRUCTURAL`).
"""

from __future__ import annotations

import dataclasses

from civex.domain import bundle, citation, dtos, iris
from civex.domain.field_descriptors import FIELD_TYPES, restriction_keys

#: Registry prefix -> the DTO whose attributes it covers.
ENTITIES: dict[str, type] = {
    "field": dtos.FieldDTO,
    "schema": dtos.SchemaDTO,
    "collection": dtos.DatasetDTO,
    "record": dtos.RecordDTO,
    "file": dtos.FileRef,
    "release": dtos.ReleaseDTO,
    # The project's citation, frozen into each release (`release.citation`).
    "citation": citation.Citation,
    # A creator or a contributor of the citation (the same model).
    "creator": citation.Party,
}

#: Concepts no attribute stands for: the things themselves, and what civex
#: holds outside the DTOs above.
STRUCTURAL: frozenset[str] = frozenset(
    {
        "project",
        "schema",
        "collection",
        "record",
        "record.missing_value",
        "file",
        "release",
        "release.citation_file",
        "bundle",
        "history",
        "workflow",
        # A workflow step's ports (`civex.workflows.ports`) and their kinds.
        "workflow.port",
        "workflow.port.table",
        "workflow.port.files",
        "workflow.port.value",
        "note",
    }
)


def field_type_concepts() -> frozenset[str]:
    return frozenset(f"field.{t}" for t in FIELD_TYPES)


def restriction_concepts() -> frozenset[str]:
    return frozenset(
        f"field.{t}.restriction.{key}"
        for t, keys in restriction_keys().items()
        for key in keys
    )


def attribute_concepts() -> frozenset[str]:
    return frozenset(
        f"{prefix}.{f.name}"
        for prefix, cls in ENTITIES.items()
        for f in dataclasses.fields(cls)
    )


def identity_concepts() -> frozenset[str]:
    """Global names civex writes outside the DTOs: the project's id in a
    bundle (and release), a record's IRI."""
    out = set()
    if "project_id" in {f.name for f in dataclasses.fields(bundle.Manifest)}:
        out.add("project.id")
    if callable(getattr(iris, "record_iri", None)):
        out.add("record.iri")
    return frozenset(out)


def live_concepts() -> frozenset[str]:
    """Every concept civex has today."""
    return (
        field_type_concepts()
        | restriction_concepts()
        | attribute_concepts()
        | identity_concepts()
        | STRUCTURAL
    )
