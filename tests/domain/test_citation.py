"""The typed citation: one checker for every part of it."""

from __future__ import annotations

import pytest

from civex.domain import citation as c
from civex.domain.exceptions import ValidationError


def test_orcid_checksum_and_forms() -> None:
    # ORCID's own example identifier.
    assert (
        c.check_orcid("https://orcid.org/0000-0002-1825-0097") == "0000-0002-1825-0097"
    )
    assert c.check_orcid("") is None
    with pytest.raises(ValidationError, match="last character is wrong"):
        c.check_orcid("0000-0002-1825-0098")
    with pytest.raises(ValidationError, match="looks like"):
        c.check_orcid("1234")
    # An X check character (10) is normal; a lower-case x is read as X.
    base = next(
        f"{n:015d}"
        for n in range(10**14, 10**14 + 1000)
        if c.orcid_checksum(f"{n:015d}") == "X"
    )
    x = f"{base[:4]}-{base[4:8]}-{base[8:12]}-{base[12:15]}x"
    assert c.check_orcid(x) == x.upper()


def test_ror_is_kept_canonical() -> None:
    assert c.check_ror("02mhbdp94") == "https://ror.org/02mhbdp94"
    assert c.check_ror("ror.org/02MHBDP94") == "https://ror.org/02mhbdp94"
    assert c.check_ror(None) is None
    for bad in ("12mhbdp94", "0ilouxx94", "02mhbdp9"):
        with pytest.raises(ValidationError):
            c.check_ror(bad)


def test_funder_ids() -> None:
    assert c.check_funder_id("10.13039/501100000780") == (
        "https://doi.org/10.13039/501100000780",
        "Crossref Funder ID",
    )
    assert c.check_funder_id("https://ror.org/00k4n6c32") == (
        "https://ror.org/00k4n6c32",
        "ROR",
    )
    with pytest.raises(ValidationError):
        c.check_funder_id("10.1234/abc")


def test_a_known_licence_brings_its_own_name_and_address() -> None:
    lic = c.check_licence({"spdx_id": "cc-by-4.0"})
    assert lic is not None
    assert lic.spdx_id == "CC-BY-4.0"
    assert lic.name == "Creative Commons Attribution 4.0 International"
    assert lic.url == "https://spdx.org/licenses/CC-BY-4.0.html"
    # The name and address sent back from another id are never kept: the
    # editor sends what it showed for CC-BY-4.0 with the new id.
    changed = c.check_licence({"spdx_id": "ODbL-1.0", "name": lic.name, "url": lic.url})
    assert changed == c.Licence(
        spdx_id="ODbL-1.0",
        name="Open Data Commons Open Database License v1.0",
        url="https://spdx.org/licenses/ODbL-1.0.html",
    )
    # So is a stored copy read back.
    stored = c.Citation.from_dict(
        {"licence": {"spdx_id": "MIT", "name": "stale", "url": "https://x.org"}}
    )
    assert stored.licence is not None and stored.licence.name == "MIT License"
    # An id civex doesn't know is the licence's name: no SPDX id, no
    # made-up address.
    other = c.check_licence({"spdx_id": "EUPL-1.2"})
    assert other == c.Licence(name="EUPL-1.2")
    own = c.check_licence({"spdx_id": "LicenseRef-x", "url": "https://example.org/x"})
    assert own == c.Licence(name="LicenseRef-x", url="https://example.org/x")
    named = c.check_licence({"name": "Our own terms", "url": "https://example.org/t"})
    assert named is not None and named.spdx_id is None
    with pytest.raises(ValidationError, match="not an SPDX"):
        c.check_licence({"spdx_id": "CC BY 4.0"})
    with pytest.raises(ValidationError):
        c.check_licence({"url": "https://example.org"})
    assert c.check_licence({"spdx_id": "", "name": ""}) is None


def test_people_and_organisations() -> None:
    p = c.check_party(
        {
            "given": " Ada ",
            "family": "van der Berg",
            "orcid": "0000-0002-1825-0097",
            "affiliations": [{"name": "Somewhere", "ror": "02mhbdp94"}, "Elsewhere"],
            "role": "datacollector",
        },
        contributor=True,
    )
    assert p is not None
    assert p.display == "van der Berg, Ada"
    assert p.affiliations[0].ror == "https://ror.org/02mhbdp94"
    assert p.affiliations[1].name == "Elsewhere"
    assert p.role == "DataCollector"
    # A creator has no role.
    creator = c.check_party({"family": "Lovelace", "role": "Editor"})
    assert creator is not None and creator.role is None
    org = c.check_party({"type": "organization", "name": "A Lab"})
    assert org is not None and org.type == "organisation" and org.display == "A Lab"
    assert c.check_party({"given": "", "family": ""}) is None
    with pytest.raises(ValidationError, match="family name"):
        c.check_party({"given": "Ada"})
    with pytest.raises(ValidationError, match="role"):
        c.check_party({"family": "Lovelace"}, contributor=True)
    with pytest.raises(ValidationError, match="not a role"):
        c.check_party({"family": "Lovelace", "role": "Author"}, contributor=True)


def test_related_identifiers_use_datacite_lists() -> None:
    r = c.check_related(
        {
            "relation": "iscitedby",
            "identifier": "https://doi.org/10.1234/x",
            "scheme": "doi",
        }
    )
    assert r == c.RelatedIdentifier("IsCitedBy", "10.1234/x", "DOI")
    with pytest.raises(ValidationError, match="relation"):
        c.check_related({"relation": "Likes", "identifier": "x", "scheme": "URL"})
    with pytest.raises(ValidationError, match="web address"):
        c.check_related({"relation": "Cites", "identifier": "nope", "scheme": "URL"})


def test_check_citation_round_trips_and_only_changes_what_is_given() -> None:
    first = c.check_citation(
        {
            "title": "Reef  survey",
            "creators": [{"given": "Ada", "family": "Lovelace"}],
            "licence": {"spdx_id": "CC0-1.0"},
            "keywords": ["reef", "reef", " "],
            "language": "en",
            "funding": [{"funder_name": "A Fund", "award_number": "42"}],
            "publisher": "Our Lab",
        }
    )
    assert first.title == "Reef survey"
    assert first.keywords == ["reef"]
    assert c.Citation.from_dict(first.to_dict()) == first
    second = c.check_citation({"publisher": ""}, base=first)
    assert second.publisher is None and second.creators == first.creators
    assert "title" not in first.frozen()
    with pytest.raises(ValidationError, match="has no"):
        c.check_citation({"authors": []})
    with pytest.raises(ValidationError, match="language"):
        c.check_citation({"language": "english!"})
    with pytest.raises(ValidationError, match="resource type"):
        c.check_citation({"resource_type": "Software"})
