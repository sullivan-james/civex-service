"""The neutral parts of a deposit: package layout, metadata, licences, mapping."""

import csv
import io

import pytest

from civex.domain import deposit as d
from civex.domain import deposit_targets as t
from civex.domain import release as rules
from civex.domain.exceptions import ValidationError


def _facts(**over):
    base = dict(
        name="v1",
        title="Lake cores",
        authors=[
            {
                "name": "Ada Lovelace",
                "orcid": "0000-0002-1825-0097",
                "affiliation": "Uni",
            },
            {"name": "Nielsen, Lars Holm"},
            {"name": "Core Team"},
            {"name": "Cher"},
        ],
        year="2026",
        date="2026-12-04",
        content_hash="sha256:abc",
        licence="CC BY 4.0",
        description="Cores from three lakes.",
        keywords=["lakes", "cores"],
    )
    base.update(over)
    return rules.CitationFacts(**base)


@pytest.mark.parametrize(
    "text,want",
    [
        ("CC-BY-4.0", "CC-BY-4.0"),
        ("cc by 4.0", "CC-BY-4.0"),
        ("CC BY-NC-SA 4.0", "CC-BY-NC-SA-4.0"),
        ("Creative Commons Attribution 4.0 International", "CC-BY-4.0"),
        ("Creative Commons Attribution-NonCommercial 3.0", "CC-BY-NC-3.0"),
        ("https://creativecommons.org/licenses/by-sa/4.0/", "CC-BY-SA-4.0"),
        ("https://creativecommons.org/publicdomain/zero/1.0/", "CC0-1.0"),
        ("CC0", "CC0-1.0"),
        ("cc by", "CC-BY-4.0"),
        ("MIT", "MIT"),
        ("ODbL", "ODbL-1.0"),
        ("All rights reserved", None),
        ("", None),
        (None, None),
    ],
)
def test_licences_written_as_people_write_them(text, want):
    assert d.licence_id(text) == want


def test_authors_become_people_or_organisations():
    meta = d.metadata_from(_facts())
    ada, lars, team, cher = meta.creators
    assert (ada.family, ada.given, ada.orcid) == (
        "Lovelace",
        "Ada",
        "0000-0002-1825-0097",
    )
    assert (lars.family, lars.given) == ("Nielsen", "Lars Holm")
    assert (team.family, team.given) == ("Team", "Core")  # two words read as a person
    assert not cher.is_person and cher.name == "Cher"


def test_a_release_without_authors_or_licence_is_not_ready():
    meta = d.metadata_from(_facts(authors=[], licence=None))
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
    assert rows[1] == ["Cores", "depth", "Depth", "number", "yes", "m", ""]
    assert rows[2][-1] == "peat; clay"


def test_the_readme_cites_with_the_doi_and_names_what_is_inside():
    text = d.render_readme(
        _facts(doi="10.5072/zenodo.1"),
        {"records": 1200, "files": 3},
        ["data-Cores.csv"],
        ["files.zip"],
        True,
    )
    assert "https://doi.org/10.5072/zenodo.1" in text
    assert "1,200 records, 3 files" in text
    assert "`data-Cores.csv`" in text and "`files.zip`" in text and "fields.csv" in text
    assert "civex-release.zip" in text and "sha256:abc" in text
    assert "hub" not in text.lower()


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
    assert first["affiliations"] == [{"name": "Uni"}]
    assert m["creators"][3]["person_or_org"] == {
        "type": "organizational",
        "name": "Cher",
    }
    assert body["access"] == {"record": "public", "files": "public"}
    assert "pids" not in body


def test_an_unknown_licence_is_sent_by_title_never_with_an_id():
    m = t.zenodo_record(d.metadata_from(_facts(licence="Our own terms")))["metadata"]
    assert m["rights"] == [{"title": {"en": "Our own terms"}}]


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
