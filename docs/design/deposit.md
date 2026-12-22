# Depositing a release in a research repository

A release is frozen and citable; a deposit puts a copy in a repository that
mints a DOI and keeps it (Zenodo first, then Figshare, including university
instances; Dataverse later). Civex builds the package, talks to the
repository and keeps the flow resumable. A host adds accounts, where tokens
are kept, a background run and the pages.

## Where things live

| What | Where |
|---|---|
| Neutral metadata, package layout, README, data dictionary, limits, licence names | `domain/deposit.py` (pure) |
| Each repository's metadata format | `domain/deposit_targets.py` (pure) |
| Zenodo client (InvenioRDM records API) | `services/deposit_zenodo.py` |
| The target protocol, the package builder and the resumable flow | `services/deposit_service.py`, `ctx.deposit_svc` |

Releases are made and kept on a server, never on a desktop (`civex release`
says so), so there is no desktop command and no route or page in civex's own
app: a host calls `ctx.deposit_svc` from its own run and shows its own pages.

## The target protocol

A `DepositTarget` is what one repository can do, shaped so that both Zenodo
(draft, files one by one, publish) and Figshare (article, files in parts with
md5 and size given first, publish) fit:

- `limits`: files, bytes, bytes per file, whether the md5 is needed first.
- `account()`: who the token belongs to (checks the token before any work).
- `create(meta)`: a draft; returns its id and address.
- `reserve_doi(draft)`: the DOI the deposit will have.
- `upload(draft, file, on_bytes)`: one file; returns the repository's checksum.
  Each file is independent, so a stopped deposit restarts at the first file
  not yet recorded.
- `set_metadata(draft, meta)`, `publish(draft)`, `discard(draft)`.

Resume state (`DepositState`) is plain data the host stores between attempts:
the target, the draft id, the DOI, and each file sent (key, size, checksum).
A retry skips what is recorded and sends the rest; a draft the repository no
longer has starts again.

## Package

A deposit is the release as its download gives it, in the formats it offers
(`domain/release_views.py`), written by the same writer
(`ReleaseService.write_bag`, `release_package`) and flattened by one rule
(`release_package.flatten`), so every file goes once and unzipping the zips
into the folder the rest were downloaded to gives the release's folder:

- With BagIt ticked: the bag's tag files (`bagit.txt`, `bag-info.txt`,
  `manifest-sha256.txt`, `tagmanifest-sha256.txt`) go as they are, and its
  whole payload (`data/`: the stored files under `data/files/`, the tables,
  `datapackage.json`, `datacite.json`, `bundle.civex.zip`, `release.json`,
  `CITATION.cff`) in `files.zip` or `files-001.zip`... The payload's small
  files are in the first zip, and `release.json`, `CITATION.cff`,
  `datacite.json` and `datapackage.json` also go as they are, copies the
  repository previews (`release_package.PREVIEWED`; a few KB; the data and
  tables go once).
- Without it: the files at the top of `data/` go as they are (they preview)
  and its folders (`tables/`, `files/`) in the zips, so `datapackage.json`'s
  paths resolve once they are unzipped beside it.
- With neither BagIt nor a Data Package, and few enough files for the
  repository, the stored files go as they are too, with `files-index.csv`.

Beside them go the deposit's own `README.md` (the formats, in the words of
the release's page, and how the files go together), `fields.csv` (the data
dictionary) and, when asked for, `processing.md`. Each zip is built in a
scratch folder, sent and removed, so disk and memory stay bounded.

## Order of a deposit

Check (authors and licence in the release's citation, fit, every file here)
-> account -> draft -> reserve DOI -> put the DOI into the README,
`CITATION.cff`, `datacite.json` and `release.json` -> send
files -> metadata -> publish (or stop at the draft) -> write the DOI to the
release's `doi`. The DOI is written back only once published: a DOI that does
not resolve yet is not a citation.

## Metadata

Made from the release's frozen citation (`domain/citation.py`), never from
free text: `deposit.metadata_from` gives the neutral `DepositMetadata`,
`deposit_targets.zenodo_record` InvenioRDM's record. For Zenodo:

- creators and contributors as `person_or_org` with `given_name` and
  `family_name` as stored, the ORCID bare under scheme `orcid`, affiliations
  as `{id: <bare ROR id>, name}` (InvenioRDM's documented form; Zenodo shows
  its own name for a known id). A contributor has one role, sent as the
  role id DataCite's contributor type lowercased (InvenioRDM's default roles
  vocabulary; Zenodo's own list is not published, so this is inferred);
- funding: a funder with a ROR id by that id, any other by name; a grant by
  its title and number when it has both (else the funder alone);
- the person's related works, the kind of identifier mapped to InvenioRDM's
  scheme id (`ZENODO_SCHEMES`: `bibcode` is `ads`) and the relation
  lowercased, beside
  the relations between the parts of a split deposit;
- `languages` as ISO 639-3 (`zenodo_language`: a short table from the
  two-letter tags; one it does not know is left out);
- `publisher` as chosen, else `Zenodo` (a DOI is not registered without one);
- the licence through one function, `zenodo_rights`: its vocabulary id (the
  SPDX id lowercased; every licence civex knows by id is in Zenodo's
  vocabulary, a test holds it) or else its name alone, never both;
- the data dictionary as an additional description of type `technical-info`,
  written from `release.public_structure` (what may leave the project: no
  field descriptions).

Updating a published record changes only what civex sent
(`deposit_targets.merge_published`; every key it may send is in
`MANAGED_FIELDS`). Each record keeps with the deposit what civex last sent
(`sent_summary`, under `Draft.extra[SENT]`): a key, or for a list (creators,
funding, related works, descriptions, ...) which entries. An update removes
what civex sent then and sends no more (a grant taken off the release's
citation goes), replaces what it sends now, and keeps everything set at
Zenodo: a key civex never sent, an entry of a list civex didn't send (a
related work beside a split deposit's part relations, a methods
description). An update runs the same readiness as a deposit first.

Readiness (`deposit.readiness`) refuses, naming what to fix on the release's
Citation page, rather than drop anything: no author, no licence, a grant with
only a number or only a title, a related work whose kind of identifier the
repository can't take (`TargetLimits.related_schemes`; Zenodo's from
`ZENODO_SCHEMES`, InvenioRDM's identifier schemes).

## Testing

Never against the real service. `tests/deposit/fake_zenodo.py` is a small
InvenioRDM server on a local port (tokens, drafts, files, DOI, publish,
failures on demand).

## What leaves the project

A deposit is made from allowlists (`domain/deposit.py`): `public_copy` writes the copy of the records member by member from named fields only (the structure, the records, the release's details; unknown members, the audit and workflows are left out), `release.json` is the release's name, title, description, DOI, its frozen citation (written through the `Citation` model, `release.public_citation`, so only what a citation has leaves), scope, content hash, counts and dates, and nothing about people beyond the citation or where it is kept. Files go loose (flat names plus `files-index.csv`) when the whole package fits the repository's file limit, else in zip parts. How the data was processed is opt in (`processing.md`: step commands and built-in step settings, not triggers, setup, image, secrets, permissions, resources or logs) and a secret scan refuses a deposit whose steps look like they hold one.
