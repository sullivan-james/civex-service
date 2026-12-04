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

`README.md`, `data-<table>.csv` (loose, so they preview), `fields.csv` (the data
dictionary), `files.zip` or `files-001.zip`... (the cited files, in record
folders; split so the file count fits the repository), `manifest-sha256.txt`,
`release.json`, `CITATION.cff` and `civex-release.zip` (the records in Civex's
own format). Each zip is built in a scratch folder, sent and removed, so disk
and memory stay bounded.

## Order of a deposit

Check (authors, licence, fit, every file here) -> account -> draft -> reserve
DOI -> put the DOI into the README, `CITATION.cff` and `release.json` -> send
files -> metadata -> publish (or stop at the draft) -> write the DOI to the
release's `doi`. The DOI is written back only once published: a DOI that does
not resolve yet is not a citation.

## Testing

Never against the real service. `tests/deposit/fake_zenodo.py` is a small
InvenioRDM server on a local port (tokens, drafts, files, DOI, publish,
failures on demand).

## What leaves the project

A deposit is made from allowlists (`domain/deposit.py`): `public_copy` writes the copy of the records member by member from named fields only (the structure, the records, the release's details; unknown members, the audit and workflows are left out), `release.json` is the release's name, title, description, authors (name, ORCID, affiliation), licence, DOI, keywords, scope, content hash, counts and dates, and nothing about people or where it is kept. Files go loose (flat names plus `files-index.csv`) when the whole package fits the repository's file limit, else in zip parts. How the data was processed is opt in (`processing.md`: step commands and built-in step settings, not triggers, setup, image, secrets, permissions, resources or logs) and a secret scan refuses a deposit whose steps look like they hold one.
