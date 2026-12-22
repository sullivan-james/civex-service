"""BagIt (RFC 8493): a release's export as a bag.

A bag is a folder: the tag files at its top (`bagit.txt`, `bag-info.txt`,
`manifest-sha256.txt`, `tagmanifest-sha256.txt`) and everything else, the
*payload*, under `data/`. `manifest-sha256.txt` names every payload file with
its sha256, `tagmanifest-sha256.txt` the tag files above it, so anyone can
check the whole folder with any BagIt tool (`bagit.py --validate`).

This module is pure: the tag files' text and the manifest's line rule. The
manifest of a large release has a line per file, so it is never a value here:
the service writes it a line at a time (`manifest_line`). Every bag-info
element written has a row in `registry.yaml`. Export only: civex reads no bag
back.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

VERSION = "1.0"
BAGIT_TXT = "bagit.txt"
BAG_INFO = "bag-info.txt"
MANIFEST = "manifest-sha256.txt"
TAG_MANIFEST = "tagmanifest-sha256.txt"
#: Where the payload is, in the bag (RFC 8493 2.1.2).
PAYLOAD = "data/"

_BAGIT_TEXT = f"BagIt-Version: {VERSION}\nTag-File-Character-Encoding: UTF-8\n"


@dataclass(frozen=True)
class BagInfo:
    """What `bag-info.txt` says: the reserved elements civex fills (RFC 8493
    2.2.2), each left out when it has no value."""

    #: YYYY-MM-DD. The release's own date, never today, so a bag of the same
    #: release is the same bag whenever it is made.
    bagging_date: str
    #: Payload-Oxum: the payload's bytes and files.
    payload_bytes: int
    payload_files: int
    #: The release's DOI, else the project's id.
    external_identifier: str | None = None
    #: The citation's publisher.
    source_organization: str | None = None
    #: The release's title (one line).
    external_description: str | None = None
    #: The first creator, for Contact-Name.
    contact_name: str | None = None


def _one_line(value: str) -> str:
    # A value may not run onto a line of its own (that would read as a new
    # element): whitespace, line breaks included, becomes one space.
    return " ".join(value.split())


def bag_info_text(info: BagInfo) -> str:
    rows: list[tuple[str, str | None]] = [
        ("Bagging-Date", info.bagging_date),
        ("Payload-Oxum", f"{info.payload_bytes}.{info.payload_files}"),
        ("External-Identifier", info.external_identifier),
        ("Source-Organization", info.source_organization),
        ("Contact-Name", info.contact_name),
        ("External-Description", info.external_description),
    ]
    return "".join(f"{k}: {_one_line(v)}\n" for k, v in rows if v and _one_line(v))


_ENCODE = re.compile(r"[%\r\n]")


def encode_path(path: str) -> str:
    """A path as a manifest line writes it: CR, LF and `%` percent-encoded
    (RFC 8493 2.1.3), so a file name holding any of them still reads back."""
    return _ENCODE.sub(lambda m: f"%{ord(m.group()):02X}", path)


def manifest_line(sha256: str, path: str) -> str:
    """`<sha256>  <path>`: one line of a manifest (no line break)."""
    return f"{sha256}  {encode_path(path)}"


class BagItAdapter:
    standard = "bagit"
    name = "BagIt"
    version = VERSION
    exports: frozenset[Literal["design", "data", "release"]] = frozenset({"release"})
    imports: frozenset[Literal["design", "data", "release"]] = frozenset()

    def export(self, part: Any, document: Any) -> dict[str, bytes]:
        """`bagit.txt` and `bag-info.txt` for a `BagInfo`; the manifests are
        written by whoever lays out the payload, a line at a time."""
        if part != "release" or not isinstance(document, BagInfo):
            raise ValueError("BagIt writes a release's bag only")
        return {
            BAGIT_TXT: _BAGIT_TEXT.encode("utf-8"),
            BAG_INFO: bag_info_text(document).encode("utf-8"),
        }

    def import_(self, part: Any, files: dict[str, bytes]) -> Any:
        raise ValueError("civex reads no bag")

    def validate(self, files: dict[str, bytes]) -> list[str]:
        """What RFC 8493 asks of the tag files given: `bagit.txt` exactly as
        version 1.0 writes it, and every `bag-info.txt` line a `Name: value`
        element. (The whole bag is checked with the `bagit` library in the
        tests.)"""
        out = []
        if files.get(BAGIT_TXT) != _BAGIT_TEXT.encode("utf-8"):
            out.append(f"{BAGIT_TXT} is not BagIt {VERSION}'s")
        for line in files.get(BAG_INFO, b"").decode("utf-8").splitlines():
            if not re.match(r"^[A-Za-z][A-Za-z0-9-]*: \S", line):
                out.append(f"{BAG_INFO}: {line!r} is not an element")
        return out


BAGIT = BagItAdapter()
