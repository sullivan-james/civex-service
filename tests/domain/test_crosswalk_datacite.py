"""The DataCite adapter: `datacite.json` for a release.

Its output is checked by its own `validate` and by Invenio's DataCite JSON
Schema (`datacite` package, schema v4.5, the newest JSON Schema there is:
DataCite publishes only an XSD). The registry's DataCite cells are held to
what the adapter writes: every concept graded other than `none` shows up in a
fully filled record, and nothing graded `none` is written.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from datacite import schema45

from civex.domain import citation as c
from civex.domain import crosswalk
from civex.domain.crosswalk.concepts import attribute_concepts, live_concepts
from civex.domain.crosswalk.datacite import DATACITE
from civex.domain.release import CitationFacts

PROJECT_ID = "6f1c1d3e-6c3c-4f7e-9a3e-0b8a6f6c2b11"


def full_facts(**over: Any) -> CitationFacts:
    """A release whose citation has every part, with values DataCite 4.5
    already had (so Invenio's 4.5 schema can judge it)."""
    cited = c.check_citation(
        {
            "title": "Reef survey",
            "description": "Counts of fish on three reefs.",
            "creators": [
                {
                    "given": "Ada",
                    "family": "Lovelace",
                    "orcid": "0000-0002-1825-0097",
                    "affiliations": [{"name": "A University", "ror": "02mhbdp94"}],
                },
                {"type": "organisation", "name": "Reef Lab"},
            ],
            "contributors": [
                {
                    "given": "Charles",
                    "family": "Babbage",
                    "roles": ["DataCollector", "DataCurator"],
                }
            ],
            "licence": {"spdx_id": "CC-BY-4.0"},
            "keywords": ["reef", "fish"],
            "language": "en",
            "funding": [
                {
                    "funder_name": "A Fund",
                    "funder_id": "10.13039/501100000780",
                    "award_number": "42",
                    "award_title": "Reefs",
                    "award_uri": "https://example.org/award/42",
                }
            ],
            "related_identifiers": [
                {
                    "relation": "IsSupplementTo",
                    "identifier": "10.1234/paper",
                    "scheme": "DOI",
                }
            ],
            "publisher": "Reef Lab",
        }
    )
    values: dict[str, Any] = {
        "name": "v1",
        "citation": cited,
        "year": "2026",
        "date": "2026-12-01",
        "content_hash": "sha256:" + "a" * 64,
        "doi": "10.5281/zenodo.123",
        "published": "2026-12-02",
        "withdrawn": "2026-12-03",
        "project_id": PROJECT_ID,
        "counts": {"records": 10, "files": 2, "file_bytes": 2048},
        "bundle_size": 1234,
        "structure": {
            "schemas": [
                {
                    "name": "fish",
                    "label": "Fish",
                    "fields": [
                        {
                            "name": "length",
                            "label": "Length",
                            "type": "float",
                            "required": True,
                            "restrictions": {"unit": "cm"},
                        }
                    ],
                }
            ]
        },
    }
    return CitationFacts(**(values | over))


def _record() -> dict[str, Any]:
    files = DATACITE.export("release", full_facts())
    return json.loads(files["datacite.json"])


def test_a_full_record_is_valid() -> None:
    files = DATACITE.export("release", full_facts())
    assert DATACITE.validate(files) == []
    rec = json.loads(files["datacite.json"])
    errors = sorted(e.message for e in schema45.validator.iter_errors(rec))
    assert errors == []


def test_the_shapes_datacite_wants() -> None:
    rec = _record()
    ada = rec["creators"][0]
    assert ada["name"] == "Lovelace, Ada"
    assert ada["nameType"] == "Personal"
    assert ada["nameIdentifiers"] == [
        {
            "nameIdentifier": "https://orcid.org/0000-0002-1825-0097",
            "nameIdentifierScheme": "ORCID",
            "schemeUri": "https://orcid.org/",
        }
    ]
    assert ada["affiliation"][0]["affiliationIdentifier"] == "https://ror.org/02mhbdp94"
    assert rec["creators"][1] == {"name": "Reef Lab", "nameType": "Organizational"}
    # One contributor entry per role.
    assert [p["contributorType"] for p in rec["contributors"]] == [
        "DataCollector",
        "DataCurator",
    ]
    assert rec["publisher"] == {"name": "Reef Lab"}
    assert rec["publicationYear"] == "2026"
    assert rec["rightsList"][0]["rightsIdentifier"] == "CC-BY-4.0"
    assert rec["fundingReferences"][0]["funderIdentifierType"] == "Crossref Funder ID"
    assert {d["descriptionType"] for d in rec["descriptions"]} == {
        "Abstract",
        "TechnicalInfo",
    }
    assert (
        "length (float, cm, required): Length" in rec["descriptions"][1]["description"]
    )
    assert rec["schemaVersion"] == "http://datacite.org/schema/kernel-4"


def test_what_datacite_requires_is_asked_for() -> None:
    bare = full_facts(citation=c.Citation(title="Reef survey"))
    assert DATACITE.problems(bare) == [
        "DataCite needs at least one author",
        "DataCite needs a publisher",
    ]
    assert DATACITE.problems(full_facts()) == []
    broken = json.dumps({"publisher": {"name": ""}, "types": {}}).encode()
    found = DATACITE.validate({"datacite.json": broken})
    assert "creators is missing" in found and "publisher has no name" in found


def test_the_lists_are_datacite_46() -> None:
    """civex's controlled lists are 4.5's plus exactly what 4.6 added
    (DataCite's version history), checked against Invenio's 4.5 schema."""
    defs = json.loads(
        (
            schema45.importlib_resources.files("datacite")
            / "schemas/datacite-v4.5.json"
        ).read_text(encoding="utf-8")
    )["definitions"]
    added_in_46 = {
        "contributorType": {"Translator"},
        "relationType": {"IsTranslationOf", "HasTranslation"},
        "relatedIdentifierType": {"CSTR", "RRID"},
    }
    ours = {
        "contributorType": set(c.CONTRIBUTOR_TYPES),
        "relationType": set(c.RELATION_TYPES),
        "relatedIdentifierType": set(c.IDENTIFIER_TYPES),
    }
    for key, values in ours.items():
        theirs = set(defs[key]["enum"])
        assert values - theirs == added_in_46[key], key
        assert theirs - values == set(), key
    assert set(c.RESOURCE_TYPES) <= set(defs["resourceTypeGeneral"]["enum"])


# Where each DataCite concept the registry grades other than `none` is in a
# record: a top-level attribute, or a key inside the creators.
_WHERE: dict[str, tuple[str, ...]] = {
    "project": ("relatedIdentifiers",),
    "project.id": ("relatedIdentifiers",),
    "release": ("types",),
    "release.name": ("version",),
    "release.title": ("titles",),
    "release.description": ("descriptions",),
    "release.doi": ("doi",),
    "release.created_at": ("dates",),
    "release.published_at": ("publicationYear", "dates"),
    "release.content_hash": ("alternateIdentifiers",),
    "release.bundle_size": ("sizes",),
    "release.counts": ("sizes",),
    "release.withdrawn_at": ("dates",),
    "release.yanked_at": ("dates",),
    "citation.creators": ("creators",),
    "citation.contributors": ("contributors",),
    "citation.licence": ("rightsList",),
    "citation.keywords": ("subjects",),
    "citation.language": ("language",),
    "citation.funding": ("fundingReferences",),
    "citation.related_identifiers": ("relatedIdentifiers",),
    "citation.publisher": ("publisher",),
    "citation.resource_type": ("types",),
    "creator.type": ("creators.nameType",),
    "creator.given": ("creators.givenName",),
    "creator.family": ("creators.familyName",),
    "creator.name": ("creators.name",),
    "creator.orcid": ("creators.nameIdentifiers",),
    "creator.affiliations": ("creators.affiliation",),
    "creator.roles": ("contributors.contributorType",),
}


def _present(rec: dict[str, Any], path: str) -> bool:
    top, _, inner = path.partition(".")
    if not inner:
        return bool(rec.get(top))
    return any(inner in item for item in rec.get(top) or [])


def test_every_graded_concept_is_written() -> None:
    reg = crosswalk.registry()
    live = live_concepts() - set(reg.unmapped)
    graded = {
        k for k in live if (cell := reg.cell(k, "datacite")) and cell.grade != "none"
    }
    assert graded == set(_WHERE), "say where each graded concept is written"
    rec = _record()
    missing = [
        k for k, paths in _WHERE.items() if not all(_present(rec, p) for p in paths)
    ]
    assert missing == []


def test_nothing_graded_none_is_written() -> None:
    reg = crosswalk.registry()
    written = {p.split(".")[0] for paths in _WHERE.values() for p in paths}
    # Every attribute of the record is accounted for by a graded concept,
    # or is DataCite's own bookkeeping (what it is, how it is formatted).
    assert set(_record()) - written == {"formats", "schemaVersion"}
    assert reg.cell("release.bundle_sha256", "datacite").grade == "none"  # type: ignore[union-attr]
    assert "checksum" not in json.dumps(_record()).lower()
    assert attribute_concepts()  # the registry reads the live model


def test_only_releases() -> None:
    with pytest.raises(ValueError):
        DATACITE.export("design", {})
