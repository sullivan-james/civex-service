"""The neutral parts of a deposit: package layout, metadata, licences, mapping."""

import csv
import dataclasses
import io

import pytest

from civex.domain import deposit as d
from civex.domain import deposit_targets as t
from civex.domain import release as rules
from civex.domain.exceptions import ValidationError


_CITED = dict(
    title="Lake cores",
    creators=[
        {
            "given": "Ada",
            "family": "Lovelace",
            "orcid": "0000-0002-1825-0097",
            "affiliations": [{"name": "Uni", "ror": "02mhbdp94"}, {"name": "Lab"}],
        },
        {"given": "Lars Holm", "family": "Nielsen"},
        {"type": "organisation", "name": "Core Team"},
        {"family": "Cher"},
    ],
    licence={"spdx_id": "CC-BY-4.0"},
    description="Cores from three lakes.",
    keywords=["lakes", "cores"],
)


def _facts(**over):
    """A release's facts; keys of a citation change its citation."""
    from civex.domain.citation import CITATION_KEYS, check_citation

    cited = _CITED | {k: v for k, v in over.items() if k in CITATION_KEYS}
    base = dict(
        name="v1",
        citation=check_citation(cited),
        year="2026",
        date="2026-12-04",
        content_hash="sha256:abc",
    )
    base.update({k: v for k, v in over.items() if k not in CITATION_KEYS})
    return rules.CitationFacts(**base)


def test_creators_are_sent_as_they_were_given():
    meta = d.metadata_from(_facts())
    ada, lars, team, cher = meta.creators
    assert (ada.family, ada.given, ada.orcid) == (
        "Lovelace",
        "Ada",
        "0000-0002-1825-0097",
    )
    assert (lars.family, lars.given) == ("Nielsen", "Lars Holm")
    assert not team.is_person and team.name == "Core Team"
    assert cher.is_person and (cher.family, cher.given) == ("Cher", "")


def test_a_release_without_authors_or_licence_is_not_ready():
    meta = d.metadata_from(_facts(creators=[], licence=None))
    assert len(d.readiness(meta)) == 2
    assert d.readiness(d.metadata_from(_facts())) == []


def test_the_description_falls_back_to_the_title_and_an_embargo_needs_restriction():
    assert d.metadata_from(_facts(description=None)).description == "Lake cores"
    with pytest.raises(ValidationError):
        d.metadata_from(_facts(), embargo_until="2027-01-01")
    with pytest.raises(ValidationError):
        d.metadata_from(_facts(), access="secret")


def test_split_is_stable_greedy_and_never_empty():
    assert d.split_parts([], 10) == [range(0, 0)]
    assert d.split_parts([4, 4, 4, 4, 4], 10) == [range(0, 2), range(2, 4), range(4, 5)]
    assert d.split_parts([50, 1], 10) == [range(0, 1), range(1, 2)]
    assert d.split_parts([4, 4, 4, 4, 4], 10) == d.split_parts([4, 4, 4, 4, 4], 10)
    # Never more files in a part than a zip should hold in memory at once.
    assert d.split_parts([1] * 5, 100, part_files=2) == [
        range(0, 2),
        range(2, 4),
        range(4, 5),
    ]
    assert d.split_parts(iter([1, 1, 1]), 100) == [range(0, 3)]
    with pytest.raises(ValueError):
        d.split_parts([1], 0)


def test_part_size_grows_to_stay_within_the_file_limit():
    gib = 1024**3
    assert d.part_size_for(10 * gib, 90) == d.DEFAULT_PART_BYTES
    assert d.part_size_for(900 * gib, 90) == 10 * gib


def test_part_and_table_names():
    assert d.part_name(1, 1) == "files.zip"
    assert d.part_name(2, 3) == "files-002.zip"
    taken: set[str] = set()
    assert d.table_name("Samples.csv", taken) == "data-Samples.csv"
    assert d.table_name("Samples.csv", taken) == "data-Samples (2).csv"
    assert d.table_name("A/Cores/Samples.csv", taken) == "data-A - Cores - Samples.csv"


def test_what_does_not_fit_is_said_in_plain_sentences():
    files = [d.PackageFile("a", 10), d.PackageFile("b", 200)]
    limits = d.TargetLimits(max_files=1, max_bytes=100, max_file_bytes=100)
    problems = d.fit_problems(files, limits)
    assert len(problems) == 3
    assert d.fit_problems(files, d.TargetLimits()) == []


def test_the_data_dictionary_lists_every_field():
    structure = {
        "schemas": [
            {
                "name": "core",
                "label": "Cores",
                "fields": [
                    {
                        "name": "depth",
                        "label": "Depth",
                        "type": "number",
                        "required": True,
                        "restrictions": {"unit": "m"},
                    },
                    {
                        "name": "kind",
                        "label": "Kind",
                        "type": "choice",
                        "restrictions": {"choices": ["peat", "clay"]},
                    },
                ],
            }
        ]
    }
    rows = list(csv.reader(io.StringIO(d.render_fields_csv(structure))))
    assert rows[0][:2] == ["kind", "field"]
    assert rows[0][-2:] == ["description", "term"]
    assert rows[1] == ["Cores", "depth", "Depth", "number", "yes", "m", "", "", ""]
    assert rows[2][6] == "peat; clay"


def test_the_readme_cites_with_the_doi_and_names_what_is_inside():
    from civex.domain import release_views

    text = d.render_readme(
        _facts(doi="10.5072/zenodo.1"),
        {"records": 1200, "files": 3},
        ["files.zip"],
        True,
        views=list(release_views.DEFAULT),
    )
    assert "https://doi.org/10.5072/zenodo.1" in text
    assert "1,200 records, 3 files" in text
    assert "`files.zip`" in text and "fields.csv" in text
    assert "bundle.civex.zip" in text and "sha256:abc" in text
    # The same formats, in the same words, as the release's page.
    for v in release_views.VIEWS:
        assert f"**{v.label}**" in text and v.line in text
    assert "bagit.py --validate" in text
    assert "hub" not in text.lower()
    only = d.render_readme(_facts(), {}, ["files.zip"], False, views=["civex"])
    assert "**BagIt**" not in only and "bagit.py" not in only


def test_zenodo_record_for_a_dataset():
    body = t.zenodo_record(d.metadata_from(_facts()))
    m = body["metadata"]
    assert m["resource_type"] == {"id": "dataset"}
    assert m["version"] == "v1" and m["publication_date"] == "2026-12-04"
    assert m["publisher"] == "Zenodo"  # required for DOI registration
    assert m["rights"] == [{"id": "cc-by-4.0"}]
    assert m["subjects"] == [{"subject": "lakes"}, {"subject": "cores"}]
    first = m["creators"][0]
    assert first["person_or_org"]["identifiers"] == [
        {"scheme": "orcid", "identifier": "0000-0002-1825-0097"}
    ]
    # A ROR id goes as InvenioRDM's bare id, beside the name.
    assert first["affiliations"] == [
        {"id": "02mhbdp94", "name": "Uni"},
        {"name": "Lab"},
    ]
    assert m["creators"][2]["person_or_org"] == {
        "type": "organizational",
        "name": "Core Team",
    }
    assert m["creators"][3]["person_or_org"] == {
        "type": "personal",
        "family_name": "Cher",
    }
    assert body["access"] == {"record": "public", "files": "public"}
    assert "pids" not in body


def test_a_licence_zenodo_has_no_id_for_is_sent_by_title_never_with_an_id():
    m = t.zenodo_record(d.metadata_from(_facts(licence={"name": "Our own terms"})))[
        "metadata"
    ]
    assert m["rights"] == [{"title": {"en": "Our own terms"}}]
    eupl = d.metadata_from(_facts(licence={"spdx_id": "EUPL-1.2"})).licence
    assert t.zenodo_rights(eupl) == [{"title": {"en": "EUPL-1.2"}}]


def test_every_licence_civex_knows_has_a_zenodo_id():
    from civex.domain.citation import COMMON_LICENCES, check_licence

    assert {k.lower() for k in COMMON_LICENCES} <= t.ZENODO_LICENCES
    for k in COMMON_LICENCES:
        assert t.zenodo_rights(check_licence({"spdx_id": k})) == [{"id": k.lower()}]


def test_every_kind_of_related_identifier_has_a_zenodo_scheme():
    from civex.domain.citation import IDENTIFIER_TYPES

    assert set(t.ZENODO_SCHEMES) == set(IDENTIFIER_TYPES)
    assert t.ZENODO_SCHEMES["bibcode"] == "ads"


def test_a_grant_half_given_or_an_identifier_zenodo_cannot_take_is_refused():
    meta = d.metadata_from(
        _facts(
            funding=[
                {"funder_name": "A Fund", "award_number": "42"},
                {"funder_name": "B Fund", "award_title": "Lakes"},
                {"funder_name": "C Fund"},
            ],
            related_identifiers=[
                {"relation": "Cites", "identifier": "RRID:AB_1", "scheme": "RRID"}
            ],
        )
    )
    limits = dataclasses.replace(
        t.ZENODO_LIMITS, related_schemes=frozenset(t.ZENODO_SCHEMES) - {"RRID"}
    )
    problems = d.readiness(meta, limits)
    assert (
        "Give the title of grant 42 (A Fund) on the release's Citation page."
        in problems
    )
    assert any("number of grant 'Lakes' (B Fund)" in p for p in problems)
    assert any("identified by RRID (RRID:AB_1)" in p for p in problems)
    assert len(problems) == 3
    assert d.readiness(meta, t.ZENODO_LIMITS)[-1].startswith("Give the number")


def test_an_update_takes_away_what_civex_sent_and_keeps_what_zenodo_has():
    # What civex sent with the deposit: a grant, a contributor, a related
    # work, a licence, a language and the data dictionary.
    full = dict(
        language="en",
        contributors=[{"given": "Bo", "family": "Li", "role": "DataCollector"}],
        funding=[{"funder_name": "G Fund", "award_number": "7", "award_title": "G"}],
        related_identifiers=[
            {"relation": "Cites", "identifier": "10.1234/civex", "scheme": "DOI"}
        ],
        structure={"schemas": [{"name": "core", "fields": [{"name": "d"}]}]},
    )
    first = t.zenodo_record(d.metadata_from(_facts(**full)))["metadata"]
    last = t.sent_summary(first)
    # At Zenodo since: an entry of its own in each list, a key of its own,
    # and its own additions to an entry civex sent.
    at_zenodo = {
        "funding": [{"funder": {"name": "Set at Zenodo"}}],
        "contributors": [{"person_or_org": {"name": "Z"}, "role": {"id": "other"}}],
        "related_identifiers": [{"identifier": "10.1234/z", "scheme": "doi"}],
        "additional_descriptions": [
            {"description": "How it was made", "type": {"id": "methods"}}
        ],
        "locations": {"features": []},
    }
    kept = {
        k: (list(v) + at_zenodo.get(k, [])) if isinstance(v, list) else v
        for k, v in first.items()
    } | {k: v for k, v in at_zenodo.items() if k not in first}
    kept["rights"] = [{**first["rights"][0], "title": {"en": "added by Zenodo"}}]
    # The release's citation loses its grant, contributor, related work,
    # licence and language, and its data dictionary changes.
    now = t.zenodo_record(
        d.metadata_from(
            _facts(
                licence=None,
                language=None,
                structure={"schemas": [{"name": "core", "fields": [{"name": "e"}]}]},
            )
        )
    )["metadata"]
    merged = t.merge_published(kept, now, last)
    for key in ("funding", "contributors", "related_identifiers"):
        assert merged[key] == at_zenodo[key], key
    assert "rights" not in merged and "languages" not in merged
    assert merged["locations"] == at_zenodo["locations"]
    assert [
        x["description"].split("\n")[0] for x in merged["additional_descriptions"]
    ] == [
        "How it was made",
        "Data dictionary",
    ]
    assert "- e" in merged["additional_descriptions"][1]["description"]
    # Sent again, nothing is doubled.
    again = t.merge_published(merged, now, t.sent_summary(now))
    assert again == merged


def test_the_whole_citation_reaches_zenodo():
    from civex.services.deposit_zenodo import MANAGED_FIELDS

    meta = d.metadata_from(
        _facts(
            contributors=[{"given": "Bo", "family": "Li", "role": "DataCollector"}],
            language="pt-BR",
            funding=[
                {
                    "funder_name": "A Fund",
                    "funder_id": "https://ror.org/00k4n6c32",
                    "award_number": "42",
                    "award_title": "Lakes",
                },
                {"funder_name": "Other", "funder_id": "10.13039/501100000780"},
            ],
            related_identifiers=[
                {
                    "relation": "IsSupplementTo",
                    "identifier": "10.1234/p",
                    "scheme": "DOI",
                }
            ],
            publisher="Lake Lab",
            structure={
                "schemas": [
                    {"name": "core", "fields": [{"name": "depth", "type": "float"}]}
                ]
            },
        )
    )
    m = t.zenodo_record(meta)["metadata"]
    assert m["publisher"] == "Lake Lab"
    assert m["contributors"] == [
        {
            "person_or_org": {
                "type": "personal",
                "family_name": "Li",
                "given_name": "Bo",
            },
            "role": {"id": "datacollector"},
        }
    ]
    assert m["languages"] == [{"id": "por"}]
    assert m["funding"] == [
        {
            "funder": {"name": "A Fund", "id": "00k4n6c32"},
            "award": {"title": {"en": "Lakes"}, "number": "42"},
        },
        {"funder": {"name": "Other"}},
    ]
    assert m["related_identifiers"] == [
        {
            "identifier": "10.1234/p",
            "scheme": "doi",
            "relation_type": {"id": "issupplementto"},
        }
    ]
    (dictionary,) = m["additional_descriptions"]
    assert dictionary["type"] == {"id": "technical-info"}
    assert "- depth (float)" in dictionary["description"]
    # Everything civex sends is civex's to keep in line on an update.
    assert set(m) <= MANAGED_FIELDS


def test_a_language_civex_cannot_name_for_zenodo_is_left_out():
    assert t.zenodo_language("en") == "eng"
    assert t.zenodo_language("gsw") == "gsw"
    assert t.zenodo_language("xx") is None
    assert t.zenodo_language(None) is None


def test_restricted_files_and_an_embargo_and_an_existing_doi():
    meta = d.metadata_from(
        _facts(doi="10.1234/x"), access=d.RESTRICTED, embargo_until="2027-06-01"
    )
    body = t.zenodo_record(meta)
    assert body["access"]["files"] == "restricted"
    assert body["access"]["embargo"]["until"] == "2027-06-01"
    assert body["pids"] == {"doi": {"identifier": "10.1234/x", "provider": "external"}}


def test_a_title_under_three_characters_is_refused_before_depositing():
    import dataclasses

    meta = dataclasses.replace(d.metadata_from(_facts()), title=" a ")
    assert d.readiness(meta) == ["Give the release a title of at least 3 characters."]
    assert d.readiness(dataclasses.replace(meta, title="abc")) == []


def test_records_take_whole_parts_within_their_limits():
    group = d.group_records
    # Record 1 has the small files; each next record takes what fits.
    assert group(10, 7, [40, 40, 40], record_bytes=100, record_files=9) == [
        [0, 1],
        [2],
    ]
    assert group(0, 0, [10] * 5, record_bytes=1000, record_files=2) == [
        [0, 1],
        [2, 3],
        [4],
    ]
    # A part larger than a record's share goes in a record of its own.
    assert group(5, 2, [500, 10], record_bytes=100, record_files=9) == [[], [0], [1]]


def test_parts_are_titled_and_related_by_doi():
    assert d.part_title("Cores", 2, 3) == "Cores (part 2 of 3)"
    assert d.part_title("Cores", 1, 1) == "Cores"
    dois = ["d1", "d2", "d3"]
    assert d.part_relations(1, dois) == [("haspart", "d2"), ("haspart", "d3")]
    assert d.part_relations(2, dois) == [("ispartof", "d1"), ("continues", "d1")]
    assert d.part_relations(3, dois) == [("ispartof", "d1"), ("continues", "d2")]
    assert d.part_relations(1, ["d1"]) == []


def test_related_identifiers_go_to_zenodo():
    meta = d.metadata_from(_facts())
    meta.related = [("ispartof", "10.5072/zenodo.1")]
    (rel,) = t.zenodo_record(meta)["metadata"]["related_identifiers"]
    assert rel["relation_type"] == {"id": "ispartof"} and rel["scheme"] == "doi"
