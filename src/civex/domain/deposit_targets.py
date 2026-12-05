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

from civex.domain.deposit import RESTRICTED, DepositMetadata, Person, TargetLimits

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


def zenodo_creator(p: Person) -> dict[str, Any]:
    who: dict[str, Any]
    if p.is_person:
        who = {
            "type": "personal",
            "given_name": p.given,
            "family_name": p.family,
        }
    else:
        who = {"type": "organizational", "name": p.name}
    if p.orcid:
        who["identifiers"] = [{"scheme": "orcid", "identifier": p.orcid}]
    out: dict[str, Any] = {"person_or_org": who}
    if p.affiliation:
        out["affiliations"] = [{"name": p.affiliation}]
    return out


def zenodo_record(
    meta: DepositMetadata, pids: dict[str, Any] | None = None
) -> dict[str, Any]:
    """The body of `POST /api/records` (and `PUT .../draft`) for a dataset.
    `rights` is an id or a title, never both. `pids` is the DOI Zenodo
    reserved for the draft (kept in every update, or the update drops it); a
    DOI the release already has and none reserved is declared as external."""
    rights: list[dict[str, Any]] = []
    if meta.licence:
        lid = meta.licence_id
        if lid and lid.lower() in ZENODO_LICENCES:
            rights.append({"id": lid.lower()})
        else:
            rights.append({"title": {"en": meta.licence}})
    metadata: dict[str, Any] = {
        "resource_type": {"id": "dataset"},
        "title": meta.title,
        "publication_date": meta.date,
        # Zenodo refuses to register a DOI without one ("Missing publisher field
        # required for DOI registration"); Zenodo's own form fills in "Zenodo".
        "publisher": "Zenodo",
        "creators": [zenodo_creator(p) for p in meta.creators],
        "description": meta.description,
        "version": meta.version,
    }
    if rights:
        metadata["rights"] = rights
    if meta.keywords:
        metadata["subjects"] = [{"subject": k} for k in meta.keywords]
    if meta.related:
        metadata["related_identifiers"] = [
            {
                "identifier": doi,
                "scheme": "doi",
                "relation_type": {"id": relation},
                "resource_type": {"id": "dataset"},
            }
            for relation, doi in meta.related
        ]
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
