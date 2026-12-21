"""The views a release offers: open standards it can be had in.

A release is stored once (its bundle of records, its frozen citation, its
files by hash). Each *view* is that release in one form, generated from it
whenever it is asked for and never stored beside it: the same release gives
the same bytes every time (`release_package`). The person ticks the views a
release offers; the choice is saved on the release (`ReleaseDTO.views`), so
every download, folder and deposit of it gives the same set. `release.json`
and `CITATION.cff` come with every one.

A view is a registered crosswalk adapter (`crosswalk.ADAPTERS`), named by its
standard, or the Civex copy (civex's own bundle format). Adding one (RO-Crate,
Darwin Core) is a line in `VIEWS` and its writer in `release_package`.

Pure: no I/O.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from civex.domain.exceptions import ValidationError

CIVEX = "civex"
BAGIT = "bagit"
DATAPACKAGE = "datapackage"
DATACITE = "datacite"

#: The Civex copy's file name, in a folder, a zip and a deposit.
COPY_NAME = "bundle.civex.zip"

#: Bumped when what a view generates changes for the same release, so no
#: cached copy made by older code is handed out.
GENERATION = 1


@dataclass(frozen=True)
class View:
    key: str
    label: str
    #: One plain line: what it is for.
    line: str
    #: The crosswalk standard it is written by; None for the Civex copy.
    standard: str | None = None

    @property
    def version(self) -> str:
        # Imported here: the DTOs read this module, and the bundle and the
        # adapters read the DTOs.
        from civex.domain.bundle import FORMAT as BUNDLE_FORMAT
        from civex.domain.crosswalk import adapter_for

        if self.standard is None:
            return str(BUNDLE_FORMAT)
        adapter = adapter_for(self.standard)
        return adapter.version if adapter is not None else ""


VIEWS: tuple[View, ...] = (
    View(CIVEX, "Civex copy", "The records, for another Civex project to open"),
    View(BAGIT, "BagIt", "Checksums so an archive can check every file", "bagit"),
    View(
        DATAPACKAGE,
        "Data Package",
        "Tables with their columns described, for any data tool",
        "frictionless",
    ),
    View(DATACITE, "DataCite", "The citation as DOI registries read it", "datacite"),
)
#: Where each view's files are in a release's `data/` folder, for a reader
#: (a deposit's README).
FILES_OF = {
    CIVEX: f"`{COPY_NAME}`",
    BAGIT: "`bagit.txt`, `bag-info.txt` and the manifests",
    DATAPACKAGE: "`datapackage.json` and `tables/`",
    DATACITE: "`datacite.json`",
}
BY_KEY = {v.key: v for v in VIEWS}

#: What a new release offers.
DEFAULT: tuple[str, ...] = (CIVEX, BAGIT, DATAPACKAGE, DATACITE)


def check(views: Any) -> list[str]:
    """`views` as a release keeps them: known keys only, each once, in
    `VIEWS` order."""
    if not isinstance(views, (list, tuple)):
        raise ValidationError("A release's views are a list")
    unknown = [v for v in views if v not in BY_KEY]
    if unknown:
        raise ValidationError(
            f"Unknown view {', '.join(map(str, unknown))}: a release offers "
            f"{', '.join(BY_KEY)}"
        )
    return [v.key for v in VIEWS if v.key in views]


def cache_key(**parts: Any) -> str:
    """The key a generated copy of a release's views is kept under: a hash
    of everything it is made from (the release's content hash, its citation
    and DOI, the views and their versions, which files could be reached), so
    a changed citation or a corrected DOI is never served from an old copy."""
    body = {
        **parts,
        "generation": GENERATION,
        "versions": {v.key: v.version for v in VIEWS},
    }
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def view_hash(files: list[tuple[str, str]]) -> str:
    """One hash for a view's files: (path in the bag, sha256) of each,
    sorted, one `<sha256>  <path>` line each, as a manifest has them."""
    lines = "".join(f"{sha}  {path}\n" for path, sha in sorted(files))
    return "sha256:" + hashlib.sha256(lines.encode("utf-8")).hexdigest()
