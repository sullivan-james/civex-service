"""A project's citation: who made the data, under what licence, who paid.

One typed model (`Citation`) and one checker (`check_citation`). A host keeps
a project's citation (never synced to a device); each release freezes a copy
when it is made, and everything a release says about itself is written from
that copy: `release.json`, CITATION.cff, BibTeX, the DataCite record, a
deposit's metadata. Nothing is guessed from free text: a person's given and
family names are stored apart, an ORCID and a ROR id are checked, a licence
is an SPDX id (its syntax only: civex ships no SPDX list) or a name.

The controlled lists are DataCite Metadata Schema 4.6's
(https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/), the
version the DataCite adapter writes. Pure: no imports from the rest of civex
but its exceptions.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

from civex.domain.exceptions import ValidationError

#: How a change to the project's citation is kept in history: a kind of its
#: own, never synced (`domain.sync.NOT_SYNCED_KINDS`), always this id.
CITATION_KIND = "citation"
CITATION_ID = uuid.uuid5(uuid.NAMESPACE_URL, "civex:project-citation")

# -- DataCite 4.6 controlled lists ---------------------------------------------
# https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/contributor/
CONTRIBUTOR_TYPES: tuple[str, ...] = (
    "ContactPerson",
    "DataCollector",
    "DataCurator",
    "DataManager",
    "Distributor",
    "Editor",
    "HostingInstitution",
    "Producer",
    "ProjectLeader",
    "ProjectManager",
    "ProjectMember",
    "RegistrationAgency",
    "RegistrationAuthority",
    "RelatedPerson",
    "Researcher",
    "ResearchGroup",
    "RightsHolder",
    "Sponsor",
    "Supervisor",
    "Translator",
    "WorkPackageLeader",
    "Other",
)
# .../4.6/properties/relatedidentifier/ (relationType)
RELATION_TYPES: tuple[str, ...] = (
    "IsCitedBy",
    "Cites",
    "IsSupplementTo",
    "IsSupplementedBy",
    "IsContinuedBy",
    "Continues",
    "IsDescribedBy",
    "Describes",
    "HasMetadata",
    "IsMetadataFor",
    "HasVersion",
    "IsVersionOf",
    "IsNewVersionOf",
    "IsPreviousVersionOf",
    "IsPartOf",
    "HasPart",
    "IsPublishedIn",
    "IsReferencedBy",
    "References",
    "IsDocumentedBy",
    "Documents",
    "IsCompiledBy",
    "Compiles",
    "IsVariantFormOf",
    "IsOriginalFormOf",
    "IsIdenticalTo",
    "IsReviewedBy",
    "Reviews",
    "IsDerivedFrom",
    "IsSourceOf",
    "IsRequiredBy",
    "Requires",
    "IsObsoletedBy",
    "Obsoletes",
    "IsCollectedBy",
    "Collects",
    "IsTranslationOf",
    "HasTranslation",
)
# .../4.6/properties/relatedidentifier/ (relatedIdentifierType)
IDENTIFIER_TYPES: tuple[str, ...] = (
    "ARK",
    "arXiv",
    "bibcode",
    "CSTR",
    "DOI",
    "EAN13",
    "EISSN",
    "Handle",
    "IGSN",
    "ISBN",
    "ISSN",
    "ISTC",
    "LISSN",
    "LSID",
    "PMID",
    "PURL",
    "RRID",
    "UPC",
    "URL",
    "URN",
    "w3id",
)
# What a release is (ResourceType, resourceTypeGeneral). civex publishes
# data sets; the list grows only with a mapping for every deposit target.
RESOURCE_TYPES: tuple[str, ...] = ("Dataset",)

# -- identifiers ---------------------------------------------------------------

ORCID_URL = "https://orcid.org/"
ROR_URL = "https://ror.org/"
DOI_URL = "https://doi.org/"
# Crossref's Open Funder Registry lives under this DOI prefix.
FUNDREF_PREFIX = "10.13039/"

_ORCID = re.compile(r"^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$")
# https://ror.readme.io/docs/identifier: a leading 0, six Crockford base32
# characters (no i, l, o, u), two checksum digits.
_ROR = re.compile(r"^0[a-hj-km-np-tv-z0-9]{6}[0-9]{2}$")
_FUNDREF = re.compile(r"^10\.13039/\d+$")
_DOI = re.compile(r"^10\.\d{4,9}/\S+$")
# An SPDX licence id: letters, digits, '.' and '-', an optional '+' (or
# later), or a `LicenseRef-` of the same characters. Syntax only.
_SPDX = re.compile(r"^(?:LicenseRef-)?[A-Za-z0-9][A-Za-z0-9.-]*\+?$")
# A language tag (BCP 47 shape: a 2-3 letter language, then subtags).
_LANGUAGE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{1,8})*$")
_URL = re.compile(r"^https?://\S+$", re.IGNORECASE)


def _strip(value: str, prefixes: tuple[str, ...]) -> str:
    for prefix in prefixes:
        if value.lower().startswith(prefix):
            return value[len(prefix) :]
    return value


def orcid_checksum(base: str) -> str:
    """The ISO 7064 MOD 11-2 check character of an ORCID's first 15 digits."""
    total = 0
    for digit in base:
        total = (total + int(digit)) * 2
    result = (12 - total % 11) % 11
    return "X" if result == 10 else str(result)


def check_orcid(raw: Any, who: str = "") -> str | None:
    """An ORCID as `0000-0002-1825-0097` (an orcid.org address is taken off),
    its check character verified; None when blank."""
    text = _strip(
        str(raw or "").strip(),
        ("https://orcid.org/", "http://orcid.org/", "orcid.org/"),
    ).upper()
    if not text:
        return None
    whose = f"{who}'s ORCID" if who else "An ORCID"
    if not _ORCID.match(text):
        raise ValidationError(f"{whose} looks like 0000-0002-1825-0097, not '{raw}'")
    digits = text.replace("-", "")
    if orcid_checksum(digits[:15]) != digits[15]:
        raise ValidationError(
            f"{whose} '{text}' has a typo: its last character is wrong"
        )
    return text


def check_ror(raw: Any) -> str | None:
    """A ROR id in its canonical form, `https://ror.org/02mhbdp94` (the bare id
    and `ror.org/...` are accepted); None when blank. The format is checked,
    not that the organisation exists."""
    text = _strip(
        str(raw or "").strip(), ("https://ror.org/", "http://ror.org/", "ror.org/")
    ).lower()
    if not text:
        return None
    if not _ROR.match(text):
        raise ValidationError(
            f"A ROR id looks like https://ror.org/02mhbdp94, not '{raw}'"
        )
    return ROR_URL + text


FunderScheme = Literal["ROR", "Crossref Funder ID"]


def check_funder_id(raw: Any) -> tuple[str, FunderScheme] | None:
    """A funder's id and its scheme: a ROR id, or a Crossref Funder ID (a DOI
    under 10.13039/, kept as its doi.org address); None when blank."""
    text = str(raw or "").strip()
    if not text:
        return None
    doi = _strip(text, ("https://doi.org/", "http://doi.org/", "doi:"))
    if _FUNDREF.match(doi):
        return DOI_URL + doi, "Crossref Funder ID"
    try:
        ror = check_ror(text)
    except ValidationError:
        ror = None
    if ror:
        return ror, "ROR"
    raise ValidationError(
        "A funder's id is a ROR id (https://ror.org/...) or a Crossref Funder ID "
        f"(10.13039/...), not '{text}'"
    )


def check_doi(raw: Any) -> str | None:
    """A DOI as `10.1234/abcd` (a doi.org address is taken off)."""
    text = _strip(
        str(raw or "").strip(), ("https://doi.org/", "http://doi.org/", "doi:")
    )
    if not text:
        return None
    if not _DOI.match(text):
        raise ValidationError("A DOI looks like 10.1234/abcd")
    return text


# -- licences ------------------------------------------------------------------

# The licences civex knows by SPDX id: the ones people choose for data. Not
# the SPDX list (not bundled): a licence civex doesn't know is given by its
# name and address. Each is in Zenodo's licence vocabulary as its id
# lowercased (zenodo-rdm app_data/vocabularies/licenses.csv, checked
# 2026-12-20; `deposit_targets.ZENODO_LICENCES`).
COMMON_LICENCES: dict[str, str] = {
    "CC-BY-4.0": "Creative Commons Attribution 4.0 International",
    "CC-BY-SA-4.0": "Creative Commons Attribution Share Alike 4.0 International",
    "CC-BY-NC-4.0": "Creative Commons Attribution Non Commercial 4.0 International",
    "CC-BY-NC-SA-4.0": "Creative Commons Attribution Non Commercial Share Alike 4.0 International",
    "CC-BY-ND-4.0": "Creative Commons Attribution No Derivatives 4.0 International",
    "CC-BY-NC-ND-4.0": "Creative Commons Attribution Non Commercial No Derivatives 4.0 International",
    "CC-BY-3.0": "Creative Commons Attribution 3.0 Unported",
    "CC-BY-SA-3.0": "Creative Commons Attribution Share Alike 3.0 Unported",
    "CC0-1.0": "Creative Commons Zero v1.0 Universal",
    "ODbL-1.0": "Open Data Commons Open Database License v1.0",
    "ODC-By-1.0": "Open Data Commons Attribution License v1.0",
    "PDDL-1.0": "Open Data Commons Public Domain Dedication & License 1.0",
    "MIT": "MIT License",
    "Apache-2.0": "Apache License 2.0",
}
SPDX_LICENCE_URL = "https://spdx.org/licenses/"


@dataclass
class Licence:
    """An SPDX id, a name, or both, and where its text is."""

    spdx_id: str | None = None
    name: str | None = None
    url: str | None = None

    @property
    def label(self) -> str:
        return self.name or self.spdx_id or ""

    def to_dict(self) -> dict[str, Any]:
        return _compact({"spdx_id": self.spdx_id, "name": self.name, "url": self.url})


def known_licence(spdx_id: str) -> str | None:
    """The id as civex knows it (its usual casing), or None."""
    return next((k for k in COMMON_LICENCES if k.lower() == spdx_id.lower()), None)


def licence_of(spdx_id: str | None, name: str | None, url: str | None) -> Licence:
    """The one rule for what a licence says: a licence civex knows by id has
    that id's name and address, whatever was sent with it (a name or address
    left from another id is never kept); any other has the name and address
    it was given, and no SPDX id."""
    known = known_licence(spdx_id or "")
    if known:
        return Licence(
            spdx_id=known,
            name=COMMON_LICENCES[known],
            url=SPDX_LICENCE_URL + known + ".html",
        )
    return Licence(name=name or spdx_id or None, url=url or None)


def check_licence(raw: Any) -> Licence | None:
    """A licence from `{spdx_id, name, url}` (`licence_of`): an id civex
    knows brings its own name and address; an id it doesn't know is taken as
    the licence's name. One of id and name is needed. None when all are
    blank."""
    if raw is None or raw == "":
        return None
    if not isinstance(raw, dict):
        raise ValidationError("A licence is {spdx_id, name, url}")
    spdx = str(raw.get("spdx_id") or "").strip()
    name = str(raw.get("name") or "").strip()
    url = str(raw.get("url") or "").strip()
    if not (spdx or name or url):
        return None
    if spdx:
        if not _SPDX.match(spdx) or len(spdx) > 100:
            raise ValidationError(
                f"'{spdx}' is not an SPDX licence id (like CC-BY-4.0): give the "
                "licence's name instead"
            )
        if known_licence(spdx):
            return licence_of(spdx, None, None)
    elif not name:
        raise ValidationError("A licence needs an SPDX id or a name")
    if url and not _URL.match(url):
        raise ValidationError(f"A licence's address is a web address, not '{url}'")
    if len(name) > 300 or len(url) > 500:
        raise ValidationError("A licence's name or address is too long")
    return licence_of(None, name or spdx, url)


# -- people and organisations --------------------------------------------------

PERSON = "person"
ORGANISATION = "organisation"


@dataclass
class Affiliation:
    name: str
    ror: str | None = None  # https://ror.org/0xxxxxxxx

    def to_dict(self) -> dict[str, Any]:
        return _compact({"name": self.name, "ror": self.ror})


@dataclass
class Party:
    """A creator (an author) or a contributor: a person, with given and
    family names, or an organisation, with a name. A contributor has one
    `role`, a DataCite contributor type (DataCite gives a contributor one
    type; Zenodo one role); a creator has none."""

    type: str = PERSON  # PERSON or ORGANISATION
    given: str = ""
    family: str = ""
    name: str = ""  # an organisation's
    orcid: str | None = None  # a person's, bare: 0000-0002-1825-0097
    affiliations: list[Affiliation] = field(default_factory=list)
    role: str | None = None

    @property
    def is_person(self) -> bool:
        return self.type == PERSON

    @property
    def display(self) -> str:
        """As a reference list writes it: `Family, Given`, or the name."""
        if not self.is_person:
            return self.name
        if self.family and self.given:
            return f"{self.family}, {self.given}"
        return self.family or self.given

    @property
    def full_name(self) -> str:
        """As it is said: `Given Family`, or the name."""
        if not self.is_person:
            return self.name
        return " ".join(p for p in (self.given, self.family) if p)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"type": self.type}
        if self.is_person:
            out |= _compact(
                {"given": self.given, "family": self.family, "orcid": self.orcid}
            )
        else:
            out["name"] = self.name
        if self.affiliations:
            out["affiliations"] = [a.to_dict() for a in self.affiliations]
        if self.role:
            out["role"] = self.role
        return out


MAX_PARTIES = 100
MAX_AFFILIATIONS = 10
MAX_NAME = 200


def _text(raw: Any, key: str, limit: int = MAX_NAME) -> str:
    text = " ".join(str(raw.get(key) or "").split())
    if len(text) > limit:
        raise ValidationError(
            f"A {key.replace('_', ' ')} is at most {limit} characters"
        )
    return text


def check_party(raw: Any, *, contributor: bool = False) -> Party | None:
    """One creator or contributor, or None when it names nobody."""
    if not isinstance(raw, dict):
        raise ValidationError(
            "A person is {type, given, family, orcid, affiliations, role}; an "
            "organisation is {type: organisation, name, affiliations, role}"
        )
    kind = str(raw.get("type") or PERSON).strip().lower()
    if kind in ("organization", "org"):
        kind = ORGANISATION
    if kind not in (PERSON, ORGANISATION):
        raise ValidationError("A creator is a person or an organisation")
    affiliations: list[Affiliation] = []
    for a in raw.get("affiliations") or []:
        if isinstance(a, str):
            a = {"name": a}
        if not isinstance(a, dict):
            raise ValidationError("An affiliation is {name, ror}")
        name = _text(a, "name", 300)
        ror = check_ror(a.get("ror"))
        if not name and ror:
            raise ValidationError(f"Name the organisation with ROR id {ror}")
        if name:
            affiliations.append(Affiliation(name=name, ror=ror))
    if len(affiliations) > MAX_AFFILIATIONS:
        raise ValidationError(f"At most {MAX_AFFILIATIONS} affiliations each")
    role: str | None = None
    if contributor and str(raw.get("role") or "").strip():
        role = _pick(str(raw["role"]).strip(), CONTRIBUTOR_TYPES, "role")
    if kind == ORGANISATION:
        name = _text(raw, "name", 300)
        if not name:
            return None
        party = Party(
            type=ORGANISATION, name=name, affiliations=affiliations, role=role
        )
    else:
        given, family = _text(raw, "given"), _text(raw, "family")
        if not (given or family):
            return None
        if not family:
            raise ValidationError(
                f"Give {given}'s family name (a person known by one name: put it "
                "as the family name)"
            )
        party = Party(
            type=PERSON,
            given=given,
            family=family,
            orcid=check_orcid(
                raw.get("orcid"), " ".join(p for p in (given, family) if p)
            ),
            affiliations=affiliations,
            role=role,
        )
    if contributor and not party.role:
        raise ValidationError(f"Say what {party.full_name} did (a role)")
    return party


# -- funding and related works -------------------------------------------------


@dataclass
class Funding:
    funder_name: str
    funder_id: str | None = None  # https://ror.org/... or https://doi.org/10.13039/...
    funder_id_type: FunderScheme | None = None
    award_number: str | None = None
    award_title: str | None = None
    award_uri: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return _compact(
            {
                "funder_name": self.funder_name,
                "funder_id": self.funder_id,
                "funder_id_type": self.funder_id_type,
                "award_number": self.award_number,
                "award_title": self.award_title,
                "award_uri": self.award_uri,
            }
        )


_FUNDING_KEYS = (
    "funder_name",
    "funder_id",
    "funder_id_type",
    "award_number",
    "award_title",
    "award_uri",
)


def check_funding(raw: Any) -> Funding | None:
    if not isinstance(raw, dict):
        raise ValidationError(
            "Funding is {funder_name, funder_id, award_number, award_title, award_uri}"
        )
    name = _text(raw, "funder_name", 300)
    found = check_funder_id(raw.get("funder_id"))
    number = _text(raw, "award_number", 200)
    title = _text(raw, "award_title", 500)
    uri = str(raw.get("award_uri") or "").strip()
    if not (name or found or number or title or uri):
        return None
    if not name:
        raise ValidationError("Name the funder")
    if uri and not _URL.match(uri):
        raise ValidationError(f"An award's address is a web address, not '{uri}'")
    return Funding(
        funder_name=name,
        funder_id=found[0] if found else None,
        funder_id_type=found[1] if found else None,
        award_number=number or None,
        award_title=title or None,
        award_uri=uri or None,
    )


@dataclass
class RelatedIdentifier:
    """Another work this one stands in a relation to: `relation` is a
    DataCite relationType, `scheme` a relatedIdentifierType."""

    relation: str
    identifier: str
    scheme: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "relation": self.relation,
            "identifier": self.identifier,
            "scheme": self.scheme,
        }


def check_related(raw: Any) -> RelatedIdentifier | None:
    if not isinstance(raw, dict):
        raise ValidationError("A related work is {relation, identifier, scheme}")
    identifier = str(raw.get("identifier") or "").strip()
    if not identifier:
        return None
    relation = _pick(str(raw.get("relation") or ""), RELATION_TYPES, "relation")
    scheme = _pick(str(raw.get("scheme") or ""), IDENTIFIER_TYPES, "kind of identifier")
    if scheme == "DOI":
        identifier = check_doi(identifier) or ""
    elif scheme == "URL" and not _URL.match(identifier):
        raise ValidationError(f"'{identifier}' is not a web address")
    if len(identifier) > 500:
        raise ValidationError("An identifier is at most 500 characters")
    return RelatedIdentifier(relation=relation, identifier=identifier, scheme=scheme)


def _pick(value: str, allowed: tuple[str, ...], what: str) -> str:
    found = next((a for a in allowed if a.lower() == value.strip().lower()), None)
    if found is None:
        raise ValidationError(
            f"'{value}' is not a {what} DataCite knows (one of {', '.join(allowed)})"
        )
    return found


# -- the citation --------------------------------------------------------------

MAX_TITLE = 300
MAX_DESCRIPTION = 10_000
MAX_KEYWORDS = 50
MAX_FUNDING = 50
MAX_RELATED = 100
MAX_PUBLISHER = 300


@dataclass
class Citation:
    """What a citation of the project's data says. Title and description are
    the project's; a release keeps its own (its title and description) beside
    a frozen copy of the rest."""

    title: str = ""
    description: str | None = None
    creators: list[Party] = field(default_factory=list)
    contributors: list[Party] = field(default_factory=list)
    licence: Licence | None = None
    keywords: list[str] = field(default_factory=list)
    language: str | None = None  # a language tag: en, fr, pt-BR
    funding: list[Funding] = field(default_factory=list)
    related_identifiers: list[RelatedIdentifier] = field(default_factory=list)
    # Who publishes it, chosen by the person; a deposit fills in its
    # repository's name when this is blank.
    publisher: str | None = None
    resource_type: str = "Dataset"

    def to_dict(self) -> dict[str, Any]:
        """The stored and served form: blank parts left out."""
        return _compact(
            {
                "title": self.title,
                "description": self.description,
                "creators": [p.to_dict() for p in self.creators],
                "contributors": [p.to_dict() for p in self.contributors],
                "licence": self.licence.to_dict() if self.licence else None,
                "keywords": list(self.keywords),
                "language": self.language,
                "funding": [f.to_dict() for f in self.funding],
                "related_identifiers": [r.to_dict() for r in self.related_identifiers],
                "publisher": self.publisher,
                "resource_type": self.resource_type,
            }
        )

    def frozen(self) -> dict[str, Any]:
        """What a release keeps of it beside its own title and description."""
        out = self.to_dict()
        out.pop("title", None)
        out.pop("description", None)
        return out

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "Citation":
        """A stored citation (already checked when it was saved)."""
        raw = raw or {}

        def party(p: dict[str, Any]) -> Party:
            return Party(
                type=ORGANISATION if p.get("type") == ORGANISATION else PERSON,
                given=str(p.get("given") or ""),
                family=str(p.get("family") or ""),
                name=str(p.get("name") or ""),
                orcid=p.get("orcid") or None,
                affiliations=[
                    Affiliation(name=str(a["name"]), ror=a.get("ror") or None)
                    for a in p.get("affiliations") or []
                    if isinstance(a, dict) and a.get("name")
                ],
                role=str(p["role"]) if p.get("role") else None,
            )

        def parties(key: str) -> list[Party]:
            return [party(p) for p in raw.get(key) or [] if isinstance(p, dict)]

        def only(raw: Any, keys: tuple[str, ...]) -> dict[str, Any]:
            return {k: raw[k] for k in keys if isinstance(raw, dict) and k in raw}

        lic = only(raw.get("licence"), ("spdx_id", "name", "url"))
        return cls(
            title=raw.get("title") or "",
            description=raw.get("description"),
            creators=parties("creators"),
            contributors=parties("contributors"),
            licence=licence_of(lic.get("spdx_id"), lic.get("name"), lic.get("url"))
            if lic
            else None,
            keywords=list(raw.get("keywords") or []),
            language=raw.get("language"),
            funding=[
                Funding(**only(f, _FUNDING_KEYS))
                for f in raw.get("funding") or []
                if isinstance(f, dict) and f.get("funder_name")
            ],
            related_identifiers=[
                RelatedIdentifier(**only(r, ("relation", "identifier", "scheme")))
                for r in raw.get("related_identifiers") or []
                if isinstance(r, dict)
                and all(r.get(k) for k in ("relation", "identifier", "scheme"))
            ],
            publisher=raw.get("publisher"),
            resource_type=raw.get("resource_type") or "Dataset",
        )


#: The parts of a citation a request may give.
CITATION_KEYS = tuple(Citation.__dataclass_fields__)


def check_citation(raw: Any, *, base: Citation | None = None) -> Citation:
    """A citation from what a person gave, every part checked and tidied.
    Only the keys given change `base` (an empty citation when None)."""
    if not isinstance(raw, dict):
        raise ValidationError("A citation is a mapping of its parts")
    unknown = set(raw) - set(CITATION_KEYS)
    if unknown:
        raise ValidationError(
            f"A citation has no {', '.join(sorted(unknown))} (it has "
            f"{', '.join(CITATION_KEYS)})"
        )
    out = Citation.from_dict(base.to_dict()) if base else Citation()
    if "title" in raw:
        title = " ".join(str(raw["title"] or "").split())
        if len(title) > MAX_TITLE:
            raise ValidationError(f"A title is at most {MAX_TITLE} characters")
        out.title = title
    if "description" in raw:
        text = str(raw["description"] or "").strip()
        if len(text) > MAX_DESCRIPTION:
            raise ValidationError(
                f"A description is at most {MAX_DESCRIPTION} characters"
            )
        out.description = text or None
    if "creators" in raw:
        out.creators = _parties(raw["creators"], contributor=False)
    if "contributors" in raw:
        out.contributors = _parties(raw["contributors"], contributor=True)
    if "licence" in raw:
        out.licence = check_licence(raw["licence"])
    if "keywords" in raw:
        words = _list(raw["keywords"], "Keywords are a list of words")
        kept = list(
            dict.fromkeys(str(k).strip() for k in words if str(k or "").strip())
        )
        if len(kept) > MAX_KEYWORDS or any(len(w) > 100 for w in kept):
            raise ValidationError(
                f"At most {MAX_KEYWORDS} keywords, each at most 100 characters"
            )
        out.keywords = kept
    if "language" in raw:
        lang = str(raw["language"] or "").strip()
        if lang and not _LANGUAGE.match(lang):
            raise ValidationError(f"A language is a tag like en or pt-BR, not '{lang}'")
        out.language = lang or None
    if "funding" in raw:
        items = _list(raw["funding"], "Funding is a list")
        out.funding = [f for f in (check_funding(x) for x in items) if f]
        if len(out.funding) > MAX_FUNDING:
            raise ValidationError(f"At most {MAX_FUNDING} grants")
    if "related_identifiers" in raw:
        items = _list(raw["related_identifiers"], "Related works are a list")
        out.related_identifiers = [r for r in (check_related(x) for x in items) if r]
        if len(out.related_identifiers) > MAX_RELATED:
            raise ValidationError(f"At most {MAX_RELATED} related works")
    if "publisher" in raw:
        pub = " ".join(str(raw["publisher"] or "").split())
        if len(pub) > MAX_PUBLISHER:
            raise ValidationError(f"A publisher is at most {MAX_PUBLISHER} characters")
        out.publisher = pub or None
    if "resource_type" in raw:
        out.resource_type = _pick(
            str(raw["resource_type"] or "Dataset"), RESOURCE_TYPES, "resource type"
        )
    return out


def _list(raw: Any, message: str) -> list[Any]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValidationError(message)
    return raw


def _parties(raw: Any, *, contributor: bool) -> list[Party]:
    items = _list(raw, "People are a list")
    out = [p for p in (check_party(x, contributor=contributor) for x in items) if p]
    if len(out) > MAX_PARTIES:
        raise ValidationError(f"At most {MAX_PARTIES} people")
    return out


def _compact(values: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in values.items() if v not in (None, "", [], {})}
