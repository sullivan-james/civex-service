"""DataCite: a release's metadata record, `datacite.json`.

Written in the shape of the DataCite REST API's `data.attributes` (the
JSON:API envelope left off), the form DataCite's own API and Invenio's
`datacite` library read, targeting Metadata Schema 4.6. Made from a release's
`CitationFacts` (its frozen citation, version, dates, sizes and data
dictionary). Export only: civex reads no DataCite record back.

Shapes, per https://support.datacite.org/docs/api-create-dois and the 4.6
property pages: `creators[].nameIdentifiers[]` and `affiliation[]` are lists
of objects, a scheme's address is `schemeUri`, `publisher` is an object with
a `name`, `publicationYear` is a four-digit string, `types` holds
`resourceTypeGeneral`, `schemaVersion` is `http://datacite.org/schema/kernel-4`.
Every term written here has a row in `registry.yaml`.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from civex.domain import citation as c
from civex.domain.release import DATACITE_JSON, CitationFacts, data_dictionary

SCHEMA_VERSION = "http://datacite.org/schema/kernel-4"
# What the release is in civex's own words, for an AlternateIdentifier.
CONTENT_HASH_TYPE = "civex content hash"
BUNDLE_FORMAT = "application/zip"

_ORCID_SCHEME = {"nameIdentifierScheme": "ORCID", "schemeUri": "https://orcid.org/"}
_ROR_SCHEME = {"affiliationIdentifierScheme": "ROR", "schemeUri": "https://ror.org/"}

#: The required properties (DataCite 4.6, obligation M) as the REST API
#: names them, besides `doi`, which the registration agency gives.
REQUIRED = ("creators", "titles", "publisher", "publicationYear", "types")


def _affiliations(p: c.Party) -> list[dict[str, Any]]:
    out = []
    for a in p.affiliations:
        item: dict[str, Any] = {"name": a.name}
        if a.ror:
            item |= {"affiliationIdentifier": a.ror, **_ROR_SCHEME}
        out.append(item)
    return out


def _name(p: c.Party) -> dict[str, Any]:
    if not p.is_person:
        out: dict[str, Any] = {"name": p.name, "nameType": "Organizational"}
    else:
        out = {"name": p.display, "nameType": "Personal", "familyName": p.family}
        if p.given:
            out["givenName"] = p.given
        if p.orcid:
            out["nameIdentifiers"] = [
                {"nameIdentifier": c.ORCID_URL + p.orcid, **_ORCID_SCHEME}
            ]
    affiliations = _affiliations(p)
    if affiliations:
        out["affiliation"] = affiliations
    return out


def _sizes(facts: CitationFacts) -> list[str]:
    counts = facts.counts or {}
    out = []
    if counts.get("records") is not None:
        out.append(f"{counts['records']} records")
    if counts.get("files"):
        out.append(f"{counts['files']} files")
    if counts.get("file_bytes"):
        out.append(f"{counts['file_bytes']} bytes of files")
    if facts.bundle_size:
        out.append(f"{facts.bundle_size} bytes of records (civex bundle)")
    return out


def record(facts: CitationFacts) -> dict[str, Any]:
    """The DataCite attributes for a release."""
    cited = facts.citation
    out: dict[str, Any] = {}
    if facts.doi:
        out["doi"] = facts.doi
    out["creators"] = [_name(p) for p in cited.creators]
    out["titles"] = [{"title": facts.title}]
    out["publisher"] = {"name": cited.publisher or ""}
    out["publicationYear"] = (facts.published or facts.date)[:4]
    out["types"] = {"resourceTypeGeneral": cited.resource_type}
    if cited.keywords:
        out["subjects"] = [{"subject": k} for k in cited.keywords]
    contributors = [
        _name(p) | {"contributorType": role}
        for p in cited.contributors
        for role in p.roles
    ]
    if contributors:
        out["contributors"] = contributors
    dates = [{"date": facts.date, "dateType": "Created"}]
    if facts.published:
        dates.append({"date": facts.published, "dateType": "Issued"})
    if facts.withdrawn:
        dates.append({"date": facts.withdrawn, "dateType": "Withdrawn"})
    out["dates"] = dates
    if cited.language:
        out["language"] = cited.language
    out["alternateIdentifiers"] = [
        {
            "alternateIdentifier": facts.content_hash,
            "alternateIdentifierType": CONTENT_HASH_TYPE,
        }
    ]
    related = [
        {
            "relatedIdentifier": r.identifier,
            "relatedIdentifierType": r.scheme,
            "relationType": r.relation,
        }
        for r in cited.related_identifiers
    ]
    if facts.project_id:
        # The project a release is a version of, by its id.
        related.append(
            {
                "relatedIdentifier": f"urn:uuid:{facts.project_id}",
                "relatedIdentifierType": "URN",
                "relationType": "IsVersionOf",
            }
        )
    if related:
        out["relatedIdentifiers"] = related
    sizes = _sizes(facts)
    if sizes:
        out["sizes"] = sizes
    out["formats"] = [BUNDLE_FORMAT]
    out["version"] = facts.name
    lic = cited.licence
    if lic:
        rights: dict[str, Any] = {"rights": lic.label}
        if lic.url:
            rights["rightsUri"] = lic.url
        if lic.spdx_id:
            rights |= {
                "rightsIdentifier": lic.spdx_id,
                "rightsIdentifierScheme": "SPDX",
                "schemeUri": c.SPDX_LICENCE_URL,
            }
        out["rightsList"] = [rights]
    descriptions = []
    if facts.description:
        descriptions.append(
            {"description": facts.description, "descriptionType": "Abstract"}
        )
    dictionary = data_dictionary(facts.structure)
    if dictionary:
        descriptions.append(
            {
                "description": "Data dictionary\n\n" + dictionary,
                "descriptionType": "TechnicalInfo",
            }
        )
    if descriptions:
        out["descriptions"] = descriptions
    funding = []
    for f in cited.funding:
        item: dict[str, Any] = {"funderName": f.funder_name}
        if f.funder_id:
            item |= {
                "funderIdentifier": f.funder_id,
                "funderIdentifierType": f.funder_id_type,
            }
        if f.award_number:
            item["awardNumber"] = f.award_number
        if f.award_uri:
            item["awardUri"] = f.award_uri
        if f.award_title:
            item["awardTitle"] = f.award_title
        funding.append(item)
    if funding:
        out["fundingReferences"] = funding
    out["schemaVersion"] = SCHEMA_VERSION
    return out


def _enum_problems(rec: dict[str, Any]) -> list[str]:
    out = []
    for p in rec.get("contributors") or []:
        if p.get("contributorType") not in c.CONTRIBUTOR_TYPES:
            out.append(
                f"contributorType {p.get('contributorType')!r} is not DataCite's"
            )
    for r in rec.get("relatedIdentifiers") or []:
        if r.get("relationType") not in c.RELATION_TYPES:
            out.append(f"relationType {r.get('relationType')!r} is not DataCite's")
        if r.get("relatedIdentifierType") not in c.IDENTIFIER_TYPES:
            out.append(
                f"relatedIdentifierType {r.get('relatedIdentifierType')!r} is not DataCite's"
            )
    if (rec.get("types") or {}).get("resourceTypeGeneral") not in c.RESOURCE_TYPES:
        out.append("types.resourceTypeGeneral is not one civex writes")
    return out


class DataCiteAdapter:
    standard = "datacite"
    name = "DataCite Metadata Schema"
    version = "4.6"
    exports: frozenset[Literal["design", "data", "release"]] = frozenset({"release"})
    imports: frozenset[Literal["design", "data", "release"]] = frozenset()

    def problems(self, facts: CitationFacts) -> list[str]:
        """What the release's citation lacks for a DataCite record, in plain
        words (empty: it can be written)."""
        out = []
        if not facts.title.strip():
            out.append("a title")
        if not facts.citation.creators:
            out.append("at least one author")
        if not facts.citation.publisher:
            out.append("a publisher")
        return [f"DataCite needs {what}" for what in out]

    def export(self, part: Any, document: Any) -> dict[str, bytes]:
        if part != "release" or not isinstance(document, CitationFacts):
            raise ValueError("DataCite writes a release's metadata only")
        text = json.dumps(record(document), indent=1, ensure_ascii=False)
        return {DATACITE_JSON: text.encode("utf-8")}

    def import_(self, part: Any, files: dict[str, bytes]) -> Any:
        raise ValueError("civex reads no DataCite record")

    def validate(self, files: dict[str, bytes]) -> list[str]:
        """DataCite's own rules this record must keep: its required
        properties present and filled, and every controlled value from the
        4.6 lists."""
        try:
            rec = json.loads(files[DATACITE_JSON])
        except (KeyError, ValueError) as e:
            return [f"no readable {DATACITE_JSON}: {e}"]
        out = [f"{key} is missing" for key in REQUIRED if not rec.get(key)]
        if not (rec.get("publisher") or {}).get("name"):
            out.append("publisher has no name")
        year = str(rec.get("publicationYear") or "")
        if not (len(year) == 4 and year.isdigit()):
            out.append("publicationYear is not a year")
        for p in rec.get("creators") or []:
            if not p.get("name"):
                out.append("a creator has no name")
        if rec.get("schemaVersion") != SCHEMA_VERSION:
            out.append("schemaVersion is not kernel-4")
        return out + _enum_problems(rec)


DATACITE = DataCiteAdapter()
