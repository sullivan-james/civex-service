"""A term is an absolute IRI; a record's global name is its id as a URN, or
under the base address a host gives."""

from __future__ import annotations

import uuid

import pytest

from civex.domain.exceptions import ValidationError
from civex.domain.iris import record_iri, validate_term


@pytest.mark.parametrize(
    "term",
    [
        "http://vocab.nerc.ac.uk/collection/P01/current/ADEPZZ01/",
        "https://w3id.org/def/x#depth",
        "urn:example:depth",
        "http://purl.obolibrary.org/obo/ENVO_00002010",
        "https://example.org/sée",  # an IRI may hold non-ASCII
    ],
)
def test_an_absolute_iri_is_a_term(term: str) -> None:
    assert validate_term(f"  {term} ") == term


@pytest.mark.parametrize("blank", [None, "", "   "])
def test_blank_is_no_term(blank) -> None:
    assert validate_term(blank) is None


@pytest.mark.parametrize(
    "bad",
    ["depth", "/relative/path", "http://a b", "1http://x", "http://x<y>", 12],
)
def test_anything_else_is_refused(bad) -> None:
    with pytest.raises(ValidationError):
        validate_term(bad)


def test_a_term_has_a_length_limit() -> None:
    with pytest.raises(ValidationError, match="longer"):
        validate_term("https://x.org/" + "a" * 2048)


def test_a_record_is_named_by_its_id() -> None:
    rid = uuid.uuid4()
    assert record_iri(rid) == f"urn:uuid:{rid}"
    assert record_iri(str(rid).upper()) == f"urn:uuid:{rid}"
    assert (
        record_iri(rid, "https://host.example/ann/seals/")
        == f"https://host.example/ann/seals/records/{rid}"
    )
