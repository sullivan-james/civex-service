"""How each repository wants a deposit's metadata (pure).

`DepositMetadata` (`domain/deposit.py`) in, the repository's own JSON out.
Zenodo takes InvenioRDM's record form
(https://inveniordm.docs.cern.ch/reference/metadata/). Figshare (API v2:
`defined_type`, `categories`, numeric `licenses`, `authors[{name}]`) is the
next target and fits the same neutral metadata; its mapping lands with its
client.
"""

from __future__ import annotations

import json
from typing import Any

from civex.domain.citation import ROR_URL, Licence, Party
from civex.domain.deposit import RESTRICTED, DepositMetadata, TargetLimits

# DataCite relatedIdentifierType -> InvenioRDM's related identifier scheme id
# (invenio-rdm-records config.py RDM_RECORDS_IDENTIFIERS_SCHEMES, each entry's
# `datacite`; read at commit e51da1ba5a, 2026-12-18). A kind not here is
# refused before a deposit (`readiness`, through ZENODO_LIMITS), never sent.
ZENODO_SCHEMES: dict[str, str] = {
    "ARK": "ark",
    "arXiv": "arxiv",
    "bibcode": "ads",
    "CSTR": "cstr",
    "DOI": "doi",
    "EAN13": "ean13",
    "EISSN": "eissn",
    "Handle": "handle",
    "IGSN": "igsn",
    "ISBN": "isbn",
    "ISSN": "issn",
    "ISTC": "istc",
    "LISSN": "lissn",
    "LSID": "lsid",
    "PMID": "pmid",
    "PURL": "purl",
    "RRID": "rrid",
    "UPC": "upc",
    "URL": "url",
    "URN": "urn",
    "w3id": "w3id",
}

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
    related_schemes=frozenset(ZENODO_SCHEMES),
)

# Licence ids in Zenodo's vocabulary (the SPDX id lowercased; zenodo-rdm
# app_data/vocabularies/licenses.csv, each checked 2026-12-20): every licence
# civex knows by id (`citation.COMMON_LICENCES`). Others are sent as a
# licence with only a title, which a record accepts.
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
        "odbl-1.0",
        "odc-by-1.0",
        "pddl-1.0",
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
    contributors = [zenodo_creator(p, p.role) for p in meta.contributors if p.role]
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
                "type": {"id": TECHNICAL_INFO},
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
            "scheme": ZENODO_SCHEMES[r.scheme],
            "relation_type": {"id": r.relation.lower()},
        }
        for r in meta.related_identifiers
        if r.scheme in ZENODO_SCHEMES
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


TECHNICAL_INFO = "technical-info"

# The metadata keys whose value is a list of entries: on an update each is
# merged entry by entry, so an entry set at Zenodo stays beside civex's own.
LIST_KEYS = frozenset(
    {
        "creators",
        "contributors",
        "rights",
        "subjects",
        "languages",
        "funding",
        "related_identifiers",
        "additional_descriptions",
    }
)


def _who(entry: dict[str, Any]) -> Any:
    p = entry.get("person_or_org") or {}
    return [p.get("name"), p.get("family_name"), p.get("given_name")]


def _title(entry: dict[str, Any]) -> Any:
    t = entry.get("title")
    return t.get("en") if isinstance(t, dict) else t


# What makes two entries the same entry, per key: what civex sends that
# Zenodo keeps as sent (Zenodo may add to an entry, e.g. a vocabulary's
# title, so whole entries are not compared).
_IDENTITY: dict[str, Any] = {
    "creators": _who,
    "contributors": _who,
    "rights": lambda e: [e.get("id"), None if e.get("id") else _title(e)],
    "subjects": lambda e: e.get("subject"),
    "languages": lambda e: e.get("id"),
    "funding": lambda e: [
        (e.get("funder") or {}).get("id") or (e.get("funder") or {}).get("name"),
        (e.get("award") or {}).get("number"),
    ],
    "related_identifiers": lambda e: [
        str(e.get("identifier") or "").lower(),
        e.get("scheme"),
    ],
    "additional_descriptions": lambda e: [_type_id(e), e.get("description")],
}


def _entry_id(key: str, entry: Any) -> str:
    if not isinstance(entry, dict):
        return json.dumps(entry, sort_keys=True, default=str)
    return json.dumps(_IDENTITY[key](entry), sort_keys=True, default=str)


def sent_summary(sent: dict[str, Any]) -> dict[str, Any]:
    """What civex sent of a record's metadata, to keep with the deposit: for
    a list, which entries (`_entry_id`); for any other key, that it sent
    one. `merge_published` reads it back on the next update."""
    return {
        key: [_entry_id(key, e) for e in value] if key in LIST_KEYS else True
        for key, value in sent.items()
    }


def merge_published(
    kept: dict[str, Any], sent: dict[str, Any], last: dict[str, Any] | None
) -> dict[str, Any]:
    """A published record's metadata after civex updates it. `kept` is the
    record as it is at Zenodo, `sent` what civex sends now, `last` what civex
    sent the time before (`sent_summary`). What civex sent before and sends
    no more is removed (a grant, a contributor, the licence taken off the
    release's citation); what was set at Zenodo stays: an entry of a list
    civex didn't send, and a key civex never sent."""
    last = last or {}
    out = dict(kept)
    for key in set(sent) | set(last):
        if key in LIST_KEYS:
            mine = set(last.get(key) or [])
            theirs = [e for e in kept.get(key) or [] if _entry_id(key, e) not in mine]
            value = theirs + list(sent.get(key) or [])
            if value:
                out[key] = value
            else:
                out.pop(key, None)
        elif key in sent:
            out[key] = sent[key]
        else:
            out.pop(key, None)
    return out


def _type_id(description: dict[str, Any]) -> str | None:
    kind = description.get("type")
    return kind.get("id") if isinstance(kind, dict) else None
