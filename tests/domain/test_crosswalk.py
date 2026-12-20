"""The crosswalk registry accounts for every civex concept, honestly.

`problems()` is the enforcing check; the tests below run it on the shipped
registry, then prove each rule on a small broken registry so a check that
silently stopped checking would show.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from civex.domain import crosswalk
from civex.domain.crosswalk.checks import problems
from civex.domain.crosswalk.concepts import (
    ENTITIES,
    attribute_concepts,
    live_concepts,
    restriction_concepts,
)
from civex.domain.crosswalk.docs import PAGE, render
from civex.domain.crosswalk.registry import RegistryError, parse
from civex.domain.field_descriptors import FIELD_TYPES, restriction_keys
from civex.services.schema_service import VALID_DTYPES

ROOT = Path(__file__).resolve().parents[2]


def test_the_shipped_registry_has_no_problems() -> None:
    reg = crosswalk.registry()
    found = problems(
        reg,
        live_concepts(),
        crosswalk.supported_standards(),
        attribute_concepts(),
        covered=reg.standards,
    )
    assert found == []


def test_concepts_come_from_the_model() -> None:
    live = live_concepts()
    assert set(FIELD_TYPES) == VALID_DTYPES
    assert {f"field.{t}" for t in VALID_DTYPES} <= live
    for dtype, keys in restriction_keys().items():
        for key in keys:
            assert f"field.{dtype}.restriction.{key}" in restriction_concepts()
    assert "citation.creators" in live and "creator.orcid" in live
    assert "file.media_type" in live


def test_field_types_and_field_attributes_do_not_share_a_name() -> None:
    import dataclasses

    attrs = {f.name for f in dataclasses.fields(ENTITIES["field"])}
    assert not attrs & set(FIELD_TYPES)


def test_the_docs_page_is_generated_from_the_registry() -> None:
    page = (ROOT / PAGE).read_text(encoding="utf-8")
    wanted = render(crosswalk.registry(), crosswalk.supported_standards())
    assert page == wanted, "regenerate with: uv run python docs/_gen/standards.py"


def test_the_docs_page_is_in_the_nav() -> None:
    assert "reference/standards.md" in (ROOT / "mkdocs.yml").read_text()


# ---------------------------------------------------------------- the rules, one by one


def _doc(concepts: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "sources": {"spec": "https://example.org/spec"},
        "standards": {"std": {"title": "A standard"}, "other": {"title": "Another"}},
        "concepts": concepts,
        **extra,
    }


_OK = {"grade": "exact", "term": "t", "source": "spec", "verified": True}
LIVE = frozenset({"field.string", "record.id", "record.data"})
ATTRS = frozenset({"record.id", "record.data"})


def _problems(
    doc: dict[str, Any], supported: tuple[str, ...] = ("std",), **kw: Any
) -> list[str]:
    return problems(parse(doc), kw.pop("live", LIVE), supported, ATTRS, **kw)


def _whole(**override: Any) -> dict[str, Any]:
    concepts: dict[str, Any] = {"field.string": {"std": _OK}, "record.id": {"std": _OK}}
    concepts.update(override)
    return _doc(concepts, unmapped={"record.data": "mapped elsewhere"})


def test_a_whole_registry_passes() -> None:
    assert _problems(_whole()) == []


def test_rule_1_a_new_concept_without_an_entry_fails() -> None:
    found = _problems(_whole(), live=LIVE | {"field.newtype"})
    assert any(p.startswith("field.newtype: civex has it") for p in found)


def test_rule_1_a_supported_standard_needs_a_cell() -> None:
    found = _problems(_whole(**{"record.id": {"other": _OK}}))
    assert "record.id / std: supported standard, no cell" in found
    # An unsupported, uncovered standard may have gaps.
    assert _problems(_whole(), supported=()) == []
    # A covered one may not.
    assert "record.id / other: no cell" in _problems(
        _whole(), supported=(), covered=("other",)
    )


def test_rule_1_a_default_counts_as_a_cell() -> None:
    doc = _whole(**{"record.id": {}})
    doc["defaults"] = {"std": [{"match": "record.*", "cell": _OK}]}
    assert _problems(doc) == []
    assert parse(doc).cell("record.id", "std").default  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("cell", "says"),
    [
        ({"grade": "extension"}, "names no `ext`"),
        ({"grade": "lossy", "term": "t"}, "says nothing about what is lost"),
        ({"grade": "none"}, "gives no reason"),
        ({"grade": "exact"}, "names no `term`"),
        ({"grade": "exact", "term": "t", "verified": True}, "names no `source`"),
    ],
)
def test_rule_2_a_cell_must_say_what_its_grade_promises(
    cell: dict[str, Any], says: str
) -> None:
    found = _problems(_whole(**{"record.id": {"std": _OK, "other": cell}}))
    assert any(says in p for p in found), found


def test_rule_3_an_entry_for_a_concept_civex_no_longer_has_fails() -> None:
    found = _problems(_whole(**{"field.gone": {"std": _OK}}))
    assert "field.gone: civex has no such concept (stale entry)" in found
    doc = _whole()
    doc["unmapped"]["record.gone"] = "x"
    assert any(
        p.startswith("record.gone: unmapped, but civex has no such")
        for p in _problems(doc)
    )


def test_rule_3_pending_concepts_until_they_land() -> None:
    pending = {"pending": "another branch", "std": _OK}
    assert _problems(_whole(**{"field.description": pending})) == []
    found = _problems(
        _whole(**{"field.description": pending}), live=LIVE | {"field.description"}
    )
    assert "field.description: has landed in civex; drop `pending`" in found


def test_rule_3_unmapped_is_only_for_attributes() -> None:
    doc = _whole()
    del doc["concepts"]["field.string"]
    doc["unmapped"]["field.string"] = "x"
    assert "field.string: `unmapped` is only for model attributes" in _problems(doc)


def test_rule_4_a_supported_standard_needs_verified_cells() -> None:
    unchecked = {"grade": "exact", "term": "t"}
    found = _problems(_whole(**{"record.id": {"std": unchecked}}))
    assert "record.id / std: supported standard, cell not verified" in found
    assert _problems(_whole(**{"record.id": {"std": unchecked}}), supported=()) == []


def test_an_adapter_for_an_unlisted_standard_fails() -> None:
    assert "adapter for 'nope', which the registry does not list" in _problems(
        _whole(), supported=("nope",)
    )


@pytest.mark.parametrize(
    "concepts",
    [
        {"record.id": {"std": {"grade": "great"}}},
        {"record.id": {"nope": _OK}},
        {"record.id": {"std": {**_OK, "source": "unlisted"}}},
        {"record.id": {"std": {**_OK, "colour": "red"}}},
    ],
)
def test_a_badly_shaped_registry_does_not_load(concepts: dict[str, Any]) -> None:
    with pytest.raises(RegistryError):
        parse(_doc(concepts))


# ---------------------------------------------------------------- queries


def test_queries() -> None:
    reg = crosswalk.registry()
    unit = reg.cell("field.float.restriction.unit", "frictionless")
    assert unit is not None and unit.grade == "extension" and unit.ext == "civex:unit"
    assert reg.cell("field.string", "datacite").default  # type: ignore[union-attr]
    assert "field.reference_list" in reg.lost_in("frictionless")
    assert "field.string" not in reg.lost_in("frictionless")
    assert set(reg.by_standard("json_schema")) <= set(reg.concepts)
    with pytest.raises(KeyError):
        reg.cell("field.string", "nope")
