"""How each repository wants a deposit's metadata (pure).

`DepositMetadata` (`domain/deposit.py`) in, the repository's own JSON out.
Zenodo takes InvenioRDM's record form
(https://inveniordm.docs.cern.ch/reference/metadata/). Figshare (API v2:
`defined_type`, `categories`, numeric `licenses`, `authors[{name}]`) is the
next target and fits the same neutral metadata; its mapping lands with its
client.
"""

from __future__ import annotations

from typing import Any

from civex.domain.citation import ROR_URL, Licence, Party
from civex.domain.deposit import RESTRICTED, DepositMetadata, TargetLimits

# Zenodo's published limits (developers.zenodo.org): 50 GB a record, 100 files.
# A release larger than one record is split across several, each kept a
# margin under those limits (45 GB, 95 files).
ZENODO_LIMITS = TargetLimits(
    max_files=100,
    max_bytes=50 * 1000**3,
    max_file_bytes=50 * 1000**3,
    multi_record=True,
    record_bytes=45 * 1000**3,
    record_files=95,
)

# Licence ids InvenioRDM's vocabulary carries (lowercase SPDX). Others are sent
# as a licence with only a title, which a record accepts.
ZENODO_LICENCES = frozenset(
    {
        "cc-by-4.0",
        "cc-by-sa-4.0",
        "cc-by-nc-4.0",
        "cc-by-nc-sa-4.0",
        "cc-by-nd-4.0",
        "cc-by-nc-nd-4.0",
        "cc-by-3.0",
        "cc-by-sa-3.0",
        "cc0-1.0",
        "mit",
        "apache-2.0",
    }
)


# ISO 639-1 -> ISO 639-3 for the languages data is most often in: InvenioRDM
# takes ISO 639-3 ids. A language not here (and not already three letters) is
# left out of a Zenodo record rather than guessed.
_ISO639_3 = {
    "en": "eng",
    "fr": "fra",
    "de": "deu",
    "es": "spa",
    "it": "ita",
    "pt": "por",
    "nl": "nld",
    "sv": "swe",
    "da": "dan",
    "no": "nor",
    "nb": "nob",
    "fi": "fin",
    "pl": "pol",
    "cs": "ces",
    "el": "ell",
    "ru": "rus",
    "uk": "ukr",
    "tr": "tur",
    "ar": "ara",
    "he": "heb",
    "fa": "fas",
    "hi": "hin",
    "zh": "zho",
    "ja": "jpn",
    "ko": "kor",
    "id": "ind",
    "ms": "msa",
    "sw": "swa",
    "cy": "cym",
    "ga": "gle",
    "is": "isl",
}


def zenodo_language(tag: str | None) -> str | None:
    """A language tag as InvenioRDM's ISO 639-3 id (`en` -> `eng`), or None
    when civex does not know it."""
    if not tag:
        return None
    primary = tag.split("-")[0].lower()
    if len(primary) == 3:
        return primary
    return _ISO639_3.get(primary)


def zenodo_rights(licence: Licence | None) -> list[dict[str, Any]]:
    """A licence as InvenioRDM rights: its vocabulary id (the SPDX id
    lowercased) when Zenodo's vocabulary carries it, else a title alone
    (never both). The one place a licence is mapped for Zenodo."""
    if licence is None:
        return []
    if licence.spdx_id and licence.spdx_id.lower() in ZENODO_LICENCES:
        return [{"id": licence.spdx_id.lower()}]
    return [{"title": {"en": licence.label}}]


def zenodo_role(role: str) -> dict[str, str]:
    """A DataCite contributor type as an InvenioRDM role id: InvenioRDM's
    default roles vocabulary is DataCite's contributor types lowercased
    (inferred for Zenodo, whose own list is not published)."""
    return {"id": role.lower()}


def zenodo_creator(p: Party, role: str | None = None) -> dict[str, Any]:
    """A creator or contributor. An affiliation with a ROR id is sent with
    the bare id and its name (InvenioRDM's example form); Zenodo shows its
    own name for a known id."""
    who: dict[str, Any]
    if p.is_person:
        who = {"type": "personal", "family_name": p.family}
        if p.given:
            who["given_name"] = p.given
        if p.orcid:
            who["identifiers"] = [{"scheme": "orcid", "identifier": p.orcid}]
    else:
        who = {"type": "organizational", "name": p.name}
    out: dict[str, Any] = {"person_or_org": who}
    if p.affiliations:
        out["affiliations"] = [
            {"id": a.ror.removeprefix(ROR_URL), "name": a.name}
            if a.ror
            else {"name": a.name}
            for a in p.affiliations
        ]
    if role:
        out["role"] = zenodo_role(role)
    return out


def zenodo_funding(meta: DepositMetadata) -> list[dict[str, Any]]:
    """Funding: a funder with a ROR id by that id (bare, as affiliations),
    any other by name; an award by its title and number when it has both
    (InvenioRDM wants either a vocabulary id or both)."""
    out = []
    for f in meta.funding:
        funder: dict[str, Any] = {"name": f.funder_name}
        if f.funder_id and f.funder_id_type == "ROR":
            funder["id"] = f.funder_id.removeprefix(ROR_URL)
        item: dict[str, Any] = {"funder": funder}
        if f.award_title and f.award_number:
            award: dict[str, Any] = {
                "title": {"en": f.award_title},
                "number": f.award_number,
            }
            if f.award_uri:
                award["identifiers"] = [{"scheme": "url", "identifier": f.award_uri}]
            item["award"] = award
        out.append(item)
    return out


def zenodo_record(
    meta: DepositMetadata, pids: dict[str, Any] | None = None
) -> dict[str, Any]:
    """The body of `POST /api/records` (and `PUT .../draft`) for a dataset.
    `rights` is an id or a title, never both. `pids` is the DOI Zenodo
    reserved for the draft (kept in every update, or the update drops it); a
    DOI the release already has and none reserved is declared as external."""
    metadata: dict[str, Any] = {
        "resource_type": {"id": "dataset"},
        "title": meta.title,
        "publication_date": meta.date,
        # Zenodo refuses to register a DOI without one ("Missing publisher field
        # required for DOI registration"); its own form fills in "Zenodo",
        # which stays the default when the citation names none.
        "publisher": meta.publisher or "Zenodo",
        "creators": [zenodo_creator(p) for p in meta.creators],
        "description": meta.description,
        "version": meta.version,
    }
    contributors = [
        zenodo_creator(p, role) for p in meta.contributors for role in p.roles[:1]
    ]
    if contributors:
        metadata["contributors"] = contributors
    rights = zenodo_rights(meta.licence)
    if rights:
        metadata["rights"] = rights
    if meta.keywords:
        metadata["subjects"] = [{"subject": k} for k in meta.keywords]
    language = zenodo_language(meta.language)
    if language:
        metadata["languages"] = [{"id": language}]
    funding = zenodo_funding(meta)
    if funding:
        metadata["funding"] = funding
    if meta.technical_info:
        metadata["additional_descriptions"] = [
            {
                "description": "Data dictionary\n\n" + meta.technical_info,
                "type": {"id": "technical-info"},
            }
        ]
    related = [
        {
            "identifier": doi,
            "scheme": "doi",
            "relation_type": {"id": relation},
            "resource_type": {"id": "dataset"},
        }
        for relation, doi in meta.related
    ] + [
        {
            "identifier": r.identifier,
            "scheme": r.scheme.lower(),
            "relation_type": {"id": r.relation.lower()},
        }
        for r in meta.related_identifiers
    ]
    if related:
        metadata["related_identifiers"] = related
    access: dict[str, Any] = {"record": "public", "files": "public"}
    if meta.access == RESTRICTED:
        access["files"] = "restricted"
        if meta.embargo_until:
            access["embargo"] = {
                "active": True,
                "until": meta.embargo_until,
                "reason": "Embargoed by the depositor",
            }
    body: dict[str, Any] = {
        "access": access,
        "files": {"enabled": True},
        "metadata": metadata,
    }
    if pids:
        body["pids"] = pids
    elif meta.doi:
        body["pids"] = {"doi": {"identifier": meta.doi, "provider": "external"}}
    return body
