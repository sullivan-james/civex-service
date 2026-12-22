# Releases

A **release** is a frozen, citable copy of a project's data. A paper, a thesis
or a data deposit can say exactly which data it used ("release `v1`, content
hash `sha256:4f1c…`"), and that data can be had back later, however much the
project has changed since.

!!! note "Releases are published on a server"
    A release made on a personal computer would be neither authentic nor
    reachable by anyone else, so **a release is made, kept and shared by a host
    (a server), and is never synced**. Only a host switches it on (the
    `releases` feature); the app on your computer has no Releases pages, and
    `civex release` only says so: there is no command to create, list, read or
    export one here. A bundle (`civex bundle export`) is the free, local copy;
    a release is the host's layer over it: a permanent name, frozen content, a
    citation, a public page and access control. To take a server's release, use
    `civex clone <repo-url> --release NAME` (see below). Releases an older civex
    made on a computer are no longer shown there.

A release has:

- a **version** you choose (`v1`, `2026-thesis`): letters, digits, `.`, `_`
  and `-`; it can't be changed later;
- its own **title**, **description** and, if it has one, a **DOI**;
- a **frozen copy of the project's citation** (see below): who made the
  data, its licence, funding and the rest, as they were when the release was
  made;
- what it **covers**: the whole project, some collections, a saved list, or
  records chosen in the explorer (each with the records above it and everything inside it, so a book comes with its copies and it reads
  back whole);
- a small **bundle of records**: schemas, collections and records with their
  ids (and, only if you tick **Include workflows**, their code:
  it is left out by default, since code may not be yours to publish), plus a
  `release.json` manifest, a `CITATION.cff` and, when the citation names a
  publisher, a `datacite.json`;
- the **files** its records cite, which it keeps where they are. Nothing is
  copied: the release becomes one more owner of each file, like the records
  that use it.

Because only the records are written, making a release of a project with
terabytes of files across many drives takes moments, and needs none of those
drives plugged in.

## The project's citation

What a citation of the data says is kept once, for the whole project, on the
host (it is never synced to a computer): **Releases → Citation**, or
`GET`/`PATCH /citation`. It has:

- a **title** and **description**, which a release takes unless it is given
  its own;
- the **authors**, in citation order, and **contributors** (others who helped,
  each with one role from DataCite's list: Data collector, Editor, ...). A
  person has given names and a family name, kept apart and never split from
  one name, and an ORCID (its check character is verified); an organisation
  has a name. Each may list where they work, with the organisation's ROR id
  (`https://ror.org/...`);
- a **licence**: one civex knows by its SPDX id (`CC-BY-4.0`, `CC0-1.0`,
  `ODbL-1.0`, ...; `GET /citation/lists`), which brings its own name and
  address, or another licence by its name and address;
- **keywords**, the data's **language** (a tag: `en`, `pt-BR`), **funding**
  (the funder, with a ROR id or a Crossref Funder ID, and the grant's number,
  title and address), **related works** (a paper this data supplements, data
  it was derived from: a DataCite relation and identifier), and the
  **publisher** you choose.

A release copies the citation when it is made and keeps that copy: changing
the project's citation later changes no release. Its `release.json`,
`CITATION.cff`, BibTeX, citation text and `datacite.json` are written from
the copy. A release's copy can be corrected on its own, on the release's
**Citation** page (`PATCH /releases/{name}` with `citation`).

## Making one

civex's own app has no screen that makes a release: the host does (a host can offer its own
full-page wizard). In civex's records list, **Release these…**
(on a host that mounts the app with an `onRelease` handler; otherwise it is
not shown) hands the host the chosen records, or the query behind them, and
the host takes it from there. The handler receives the JSON of the API's
`ReleaseScopeRequest`: `{ "records": [ids] }` for ticked records or
`{ "query": {...} }` for every match, and the query can select by
`created_after` / `created_before` (ISO 8601; no offset means UTC) as well as
by collection, kind (`schema_name`), `filter`, `where` and `search`.

A host written in Python builds the scope without private imports:

```python
from civex.domain.release import ReleaseScope           # or
from civex.server.models import ReleaseScopeRequest

body = ReleaseScopeRequest.model_validate(scope_json)    # what onRelease gave
ctx.release_svc.create("v1", "Seal survey", scope=body.scope(),
                       include_workflows=body.include_workflows)
```

`ctx.release_svc.plan(scope)` counts what it would hold first. A host that
does not use Python can call `POST /releases/plan` and `POST /releases`
with the same JSON.

### Frozen when asked for (captures)

A host that makes the release later, in the background, takes a capture when
the release is asked for, so the release is the data at that moment and not
when the work runs:

```python
taken = ctx.release_svc.capture(body.scope())    # at the request; commits
...                                              # later, in a job:
ctx.release_svc.create("v1", "Seal survey", capture=taken.id)
```

The capture copies the records in scope (with those above them, and beneath
them when asked) as they are, in the database, with the kinds, collections and
field names of that moment, all on one snapshot. The release made from it
holds exactly that, whatever changed meanwhile, and is dated when the capture
was taken (`created_at`; `published_at` is when it became citable); two captures of the same data give the same content hash. A capture
is used up by its release (making it holds the capture, so a discard or a second
release from it waits and then finds it gone); if making it fails, it stays for
another try.
`discard_capture(id)` gives one up and `discard_captures(before)` every one
older (run it on a schedule: open captures keep their files from clean-up and
take database space the size of their records). Over HTTP:
`POST /releases/captures` with the scope's JSON, then `POST /releases` with
`capture`; `DELETE /releases/captures/{id}` to give one up.

Taking and making both need `release` and the right to read every collection.
A capture holds no code (`include_workflows`), and no scope is given beside
one. Taking a large one takes a while (about 10 seconds a million records on a
test machine); the caller should hold no open write transaction on SQLite, as
the capture writes from a session of its own.

If a capture's rows are found incomplete when the release is made, it is
refused; taking it again freezes a later moment.

### Leaving things out (rules)

Beside which records go in, a scope can say what of them is published. `rules`
in the scope JSON (`ReleaseRulesRequest`):

| key | what it does |
| --- | --- |
| `only_kinds` | publish only these kinds of file: extensions (`.wav`) or `image/*`, `audio/*`, `video/*` |
| `not_kinds` | leave these kinds of file out |
| `max_file_bytes` | leave out files larger than this |
| `only_file_fields` | publish files only from these fields (`field` or `kind.field`) |
| `leave_out_fields` | leave these fields out altogether: their values, the files in them and their place in the data dictionary |

A file left out is not silently dropped: the record has no value there, and
the release carries `omitted-files.jsonl` with each file's record, field, name,
size, checksum and the reason, so it says what it does not hold and anyone
who has the file can match it. The rules are saved in the release's `scope`
(so "publish the next version the same way" repeats them), and the notes and
the rules are covered by the content hash.

`POST /releases/plan` takes the same JSON and answers with the records, files
and bytes after the rules, what they leave out by kind, and what stays by kind
of file. Add `"target": "zenodo"` (or `max_bytes` / `max_file_bytes`) and the
answer says whether it fits and, if not, which kinds of file to leave out,
largest first.

There is no command that makes one: `civex release create` was removed, and
`civex release` says "Releases are published on a server".

Making, correcting, withdrawing and yanking a release need the **release**
permission (`release`). A role that could change the project's structure
(`change_structure`) has it too, unless the host withholds it, so a
self-hosted authority that enables the feature behaves as it did.

## The content hash

Each record in a release has a hash of its own: of its id, its collection,
its kind, the record it sits inside and its values, with each value keyed by
the field's id rather than its name. Renaming a field or changing its name
on screen changes no record's hash. The release keeps these, sorted by
record id, in `records.hashes`, beside `structure.json` (its schemas, fields
and collections with their ids).

The content hash is a sha256 over what the release **holds**, not over the
zip's bytes (a zip records the time it was written). It covers, in a fixed
order: the structure, every record's hash (by record id), the sha256 of
every file the records cite (sorted), and any workflows it
was made with. A file
is covered by its own hash, so no file is read to make or check it. Making a
release of the same data again gives the same hash; changing one value, or
the file a record cites, gives a different one.

## Its files

A release keeps every file its records cite, so a clean-up never removes one
while the release exists, even after the records have let it go. A file's
details (**More details** on a file, or `civex store where`) name the
releases keeping it, and permanently deleting a record says which releases
keep its files.

When files move between drives, a release goes with its records: emptying a
drive moves everything on it, and gathering a collection onto another drive
moves the release's copy too once every record using that copy has moved. A
release never holds a copy back on its own; if some record still uses the
copy where it was, the release stays with that one.

To get a release out, its page has one button, **Export…**, with the same
two ways as any export:

- **Save to a folder**: any folder of this computer (**Choose…**), with the
  files laid out as the records were (a folder per record). The folder also
  holds the release's records as one file (`data/bundle.civex.zip`), which
  **Bring in from another project…** (or `civex bundle import`) reads;
- **Download a zip**: offered only while the release is small enough
  (2000 files, 500 MB).

### Formats

A release is kept once: its records, its frozen citation and its files by
hash. Each format it comes in is made from that when it is asked for, the
same bytes every time, and never kept beside it. **Formats** on the release's
page says which ones it offers (all four for a new release); the choice is
saved on the release, so every folder, zip and deposit of it gives the same
set:

- **Civex copy**: the records, for another Civex project to open
  (`data/bundle.civex.zip`);
- **BagIt**: checksums so an archive can check every file (the folder is a
  bag);
- **Data Package**: tables with their columns described, for any data tool
  (`data/tables/`, `data/datapackage.json`);
- **DataCite**: the citation as DOI registries read it (`data/datacite.json`;
  left out, and the page says why, until the citation names a publisher).

**Include field descriptions** (on by default) is one switch for the whole
release: with it off, no kind's or field's description or term goes with any
format, its Civex copy or a deposit. The Civex copy carries everything that
describes the data, the release's workflows and their scripts included;
what stays behind is history, accounts, where the project syncs, and any
workflow file that looks like it holds a password or key, unless whoever
made the release said it holds none (see below). The same goes for every way a release leaves the project: its
bundle download, a saved copy, a deposit. Where something was left out,
the copy's `release.json` says so (`left_out`), as its content then
differs from the release's hash.

**Code in this release.** A release that holds workflow code is held back
until whoever makes it has read the files (each opens on its own page;
those the check flagged come first, with the line and what it found) and
confirmed no password, key or token is written in them: the check can't
catch everything. A flagged file is left out unless they choose "Include,
not a secret" for it. A file that is not text, or over 1 MiB, is not
checked, and says so. It can't be published or deposited until then
(answered 409, `code_review_needed`). The confirmation names who, when,
the files seen and the choices made. A release made before code was listed
asks for the same look.

`release.json` and `CITATION.cff` always come. `release.json` names each
format given (`views`: its version and a `sha256` over its files, as
`<sha256>  <path>` lines sorted by path), so a download can be checked
against it.

With BagIt ticked, each folder and zip is a
[BagIt](https://www.rfc-editor.org/rfc/rfc8493) bag, so it stands alone and
any BagIt tool (`bagit.py --validate release-v1`) can check it:

```
release-v1/
  bagit.txt, bag-info.txt      what the bag is; its date, size and identifier
  manifest-sha256.txt          every file under data/ with its sha256
  tagmanifest-sha256.txt       the three files above with theirs
  data/
    files/...                  the files, a folder per record
    tables/<kind>.csv          a table per kind of record
    datapackage.json           the tables and files as a Frictionless Data Package
    release.json, CITATION.cff (and datacite.json, bundle.civex.zip)
```

`datapackage.json` is a [Frictionless Data Package](https://datapackage.org/)
(version 2): each table's columns with their types and rules (choices,
limits, required, a kind's parent and references as foreign keys, its unique
keys), each file with its sha256, size and media type, and the release's
title, version, licence, authors and keywords. What Table Schema has no word
for (a unit, a date's precision, a field's id) is a `civex:` property beside
it; [Open standards](../reference/standards.md) lists every one. A
reference to a record the release doesn't hold gets no foreign key (that
would make the package invalid); its column says so
(`civex:outsideRelease`). Each table has a
row per record: its `id`, its parent's (`parent_record_id`), its fields (a
location also as `<field>_lat` and `<field>_lon`).

`bag-info.txt` gives the release's own date (so the same release always makes
the same bag), its DOI (else the project's id), the citation's publisher, its
first author as the contact and its description. A folder made with a part
of the files missing names in its manifest only the files it holds.

The page's menu has the two things that are not an export: **Copy to another
project…** (the records alone, as one file) and **Change storage drive…**
(which drive civex itself keeps the release's files on; only the release's
own copies move).


## Checking a release

**Verify** (on the release's page) checks that:

- the bundle's bytes still match the sha256 it is kept under;
- every record's hash in `records.hashes` matches its record, hashed again;
- the content hash, recomputed, is the one it was made with;
- every file it cites is recorded on a drive here (on a computer that leaves
  files to the server, missing files are only noted).

It reads no file, so it is quick however large the release.

**Read every file back** (the deep check) also reads every
file against its hash, with its progress in the status bar. A copy whose
bytes don't match is reported and removed, as a clean-up's check does.

## Citing it

The release's page has its citation as plain text, BibTeX and `CITATION.cff`,
each with a copy button. A release whose citation names a publisher also
holds `datacite.json`: its DataCite metadata record (DataCite Metadata Schema
4.6, in the shape of DataCite's REST API), with the data dictionary as
technical information. What it carries of each part of civex is in
[Standards](../reference/standards.md).

## What changed since

**Changed since** compares the release with the
data now, record by record: each record it holds is hashed again as it is
now and compared with its hash in the release. For each collection it counts
the records:

- **added**: in what the release covers now, and not in the release;
- **changed**: in both, with a different value or in a different place;
- **removed**: in the release, and deleted or permanently deleted since.

A record is in only one of these. An edit that was undone counts as
unchanged, and every computer gives the same answer, since history is not
read. Schemas and fields added, removed or changed since (a rename among
them) are listed separately. Deleting a field since makes the records that
held a value for it count as changed.

Each number opens the records it means; a changed record shows which fields
differ, with the value in the release and the value now. A large release is
compared in the background, with its progress in the status bar.


## Correcting, withdrawing and yanking

A release's content never changes. Its title, description and DOI can be
corrected (a typo, a DOI issued later: **Edit details…**); so can its frozen
copy of the citation, on its **Citation** page.

It can be **withdrawn** with a reason (**Withdraw…**): it says so wherever it
is shown, and keeps its data, so work that cited it can still be checked.

It can be **yanked** with a reason (**Yank…**) when its data must go. It
stops keeping its files and its bundle, so the next clean-up removes whatever
nothing else uses. You are told first how many files that is, and how many
stay for the records that still use them. What is left is the release's
record: its name, content hash, citation, and who yanked it, when and why, so
a citation still finds it. A yank can't be undone.

Corrections, withdrawals and yanks are recorded in history.

## Getting the records back

A host serves each release as one bundle **with its files**
(`GET /releases/{name}/bundle`, built on disk and streamed). Over plain HTTPS
that is a download you read into a new project with `civex bundle import`; or
let civex do both:

```bash
civex clone https://data.example.org/ada/seals/data --release v1
```

This makes a new project from the release: nothing is joined or synced, and
it starts **read-only** (a copy to read and cite; `--writable` allows
changes). The new project has an id of its own and remembers where it came
from: the original project's id and the release's name. `release.json` names
the project too (`project_id`, as `bundle.json` does). A private repository needs the host's token (`--token`, or
`CIVEX_TOKEN`). Workflows in the bundle are not installed.


## On a project that syncs

**Releases are never synced** (sync protocol 6). A device does not send them,
the authority does not feed or snapshot them and refuses one it is sent (the
refusal code is `not_synced`), and the files a release keeps are not something
a device sends or fetches. The files a release keeps stay on the host that
made it (it owns them in its catalogue, so they are never cleaned up while the
release is not yanked).
