"""A release laid out to leave the project: a BagIt bag (RFC 8493).

Every way a release's files come out as a folder or a zip makes the same
bag: the tag files at the top, everything else under `data/`, each stored
file once under `data/files/` at its path in the record hierarchy, and what
the release says about itself (`release.json`, `CITATION.cff`, ...) beside
them in `data/`:

    release-v1/
      bagit.txt, bag-info.txt
      manifest-sha256.txt        every payload file: data/files/... and data/*
      tagmanifest-sha256.txt     the three tag files above
      data/
        files/...                the files, a folder per record
        release.json, CITATION.cff, ...

The manifest is written a line at a time from the plan (a release's plan
may be on disk, `file_plan_spill`), so memory does not grow with the files.
Nothing here depends on today: the bag of a release is the same bag whenever
it is made (`Bagging-Date` is the release's own date).
"""

from __future__ import annotations

import dataclasses
import hashlib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from civex.domain.crosswalk import bagit
from civex.domain.file_access import FilePlan

#: Where the stored files go in a bag, and what `FileAccessService.export`
#: is given as its prefix.
FILES = bagit.PAYLOAD + "files/"
_CHUNK = 1 << 20


@dataclass(frozen=True)
class Generated:
    """A payload file made for the release (not a stored file): where it is
    in the bag, where it was written, its sha256 and size."""

    rel: str
    path: Path
    sha256: str
    size: int


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(_CHUNK):
            h.update(chunk)
    return h.hexdigest()


def generated(rel: str, path: Path) -> Generated:
    return Generated(rel, path, sha256_of(path), path.stat().st_size)


def file_rows(plan: FilePlan) -> Iterator[tuple[str, str, int]]:
    """(sha256, path, size) of each reachable file of the plan, by path: from
    its scratch file a page at a time for a whole plan, else from memory."""
    items: Any = plan.items
    if hasattr(items, "bag_rows"):
        yield from items.bag_rows()
        return
    yield from sorted(
        ((i.sha256, i.path, i.size) for i in items if i.available),
        key=lambda r: r[1],
    )


def write_manifest(
    path: Path,
    plan: FilePlan,
    prefix: str = "",
    extra: Iterable[Generated] = (),
) -> tuple[int, int]:
    """Write `path`: a sha256 manifest of the plan's reachable files (each
    path under `prefix`) and then `extra`. Returns (bytes, files) of what it
    names, for Payload-Oxum."""
    size = count = 0
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for sha, rel, n in file_rows(plan):
            f.write(bagit.manifest_line(sha, prefix + rel) + "\n")
            size += n
            count += 1
        for g in extra:
            f.write(bagit.manifest_line(g.sha256, g.rel) + "\n")
            size += g.size
            count += 1
    return size, count


def write_bag(
    dest: Path, plan: FilePlan, payload: list[Generated], info: bagit.BagInfo
) -> list[tuple[str, Path]]:
    """Make `dest` a bag: the stored files are (or will be, for a zip) under
    `data/files/` as the plan lays them out; `payload` are the files already
    written under `dest/data/`. Writes the manifest over both, `bag-info.txt`
    with the payload counted (`info`'s own counts are replaced), `bagit.txt`
    and the tag manifest. Returns (path in the bag, file) for every file
    written, the payload's included, to put beside the stored files in a
    zip."""
    manifest = dest / bagit.MANIFEST
    size, count = write_manifest(manifest, plan, FILES, payload)
    info = dataclasses.replace(info, payload_bytes=size, payload_files=count)
    out = [(g.rel, g.path) for g in payload]
    tags = [(bagit.MANIFEST, manifest)]
    for member, data in bagit.BAGIT.export("release", info).items():
        (dest / member).write_bytes(data)
        tags.append((member, dest / member))
    tagmanifest = dest / bagit.TAG_MANIFEST
    with open(tagmanifest, "w", encoding="utf-8", newline="\n") as f:
        for member, file in sorted(tags):
            f.write(bagit.manifest_line(sha256_of(file), member) + "\n")
    return out + sorted(tags) + [(bagit.TAG_MANIFEST, tagmanifest)]
