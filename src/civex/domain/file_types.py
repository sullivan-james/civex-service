"""Which kinds of file an authority stores ("Files this repo stores").

The rule is written the way a file field's "File types accepted" is: a
comma-separated list of extensions (`.raw`) and media types (`image/*`,
`application/pdf`); empty stores everything. It is judged by a file's name
alone (a file reference carries no type), through the table below, so a
device and its authority always agree whatever system each runs on.

Unlike a field's rule, it never refuses a record: a file of a kind the
authority doesn't store stays on the device that has it, and the record that
cites it syncs as usual.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import PurePath

from civex.domain.exceptions import ValidationError

# What a media type in the rule covers, by extension (lowercase, no dot).
# Fixed here, not read from the system's type tables: those differ between
# machines and Python versions, and the device and its authority must agree.
_MEDIA: dict[str, frozenset[str]] = {
    "image": frozenset(
        "jpg jpeg jpe jfif png gif bmp tif tiff webp heic heif avif svg ico "
        "dng cr2 cr3 nef arw orf rw2 raf".split()
    ),
    "audio": frozenset(
        "mp3 wav wave flac aac m4a ogg oga opus wma aif aiff mid midi amr".split()
    ),
    "video": frozenset("mp4 m4v mov avi mkv webm wmv mpg mpeg 3gp ogv flv".split()),
    "text": frozenset("txt csv tsv md html htm xml json".split()),
}
_EXACT: dict[str, frozenset[str]] = {
    "application/pdf": frozenset({"pdf"}),
    "application/json": frozenset({"json"}),
    "application/zip": frozenset({"zip"}),
    "text/csv": frozenset({"csv"}),
    "text/plain": frozenset({"txt"}),
}

# How many kinds a sentence names before it says "and N more".
_NAMED = 3


def _tokens(accept: str) -> list[str]:
    return [t.strip().lower() for t in accept.split(",") if t.strip()]


def normalise_rule(accept: str | None) -> str:
    """The rule as stored: tokens lowercased, a bare extension given its dot,
    repeats dropped. Refuses a token that is neither an extension nor a
    media type this table knows."""
    out: list[str] = []
    for raw in _tokens((accept or "").replace(" ", ",")):
        token = raw if "/" in raw or raw.startswith(".") else f".{raw}"
        if "/" in token:
            major, _, minor = token.partition("/")
            if not (minor == "*" and major in _MEDIA) and token not in _EXACT:
                raise ValidationError(
                    f"'{raw}' is not a kind of file civex knows: use an "
                    "extension such as .raw, or image/*, audio/*, video/*"
                )
        elif len(token) < 2 or any(c in token[1:] for c in "./\\ "):
            raise ValidationError(f"'{raw}' is not a file extension")
        if token not in out:
            out.append(token)
    return ",".join(out)


def kind_of(filename: str) -> str:
    """A file's kind as said to a person: its extension (`.raw`), or "" for
    a name without one."""
    suffix = PurePath(filename or "").suffix.lower()
    return suffix if len(suffix) > 1 else ""


@dataclass(frozen=True)
class FileTypeRule:
    """The kinds of file an authority stores; empty stores every file."""

    accept: str = ""

    @property
    def everything(self) -> bool:
        return not _tokens(self.accept)

    def _extensions(self) -> frozenset[str]:
        exts: set[str] = set()
        for token in _tokens(self.accept):
            if token.startswith("."):
                exts.add(token[1:])
            elif token.endswith("/*"):
                exts |= _MEDIA.get(token[:-2], frozenset())
            else:
                exts |= _EXACT.get(token, frozenset())
        return frozenset(exts)

    def takes(self, filename: str) -> bool:
        """Whether a file of this name is stored. A name without an extension
        is not, once there is a rule: its kind can't be told."""
        if self.everything:
            return True
        kind = kind_of(filename)
        return bool(kind) and kind[1:] in self._extensions()


def not_taken(kinds: Iterable[str]) -> str:
    """Why files stay on a device, as one phrase: "this repo doesn't take .raw
    files" (kinds from `kind_of`; "" is a name without an extension)."""
    named = sorted({k for k in kinds})
    if not named:
        return "this repo doesn't take files of that kind"
    words = [k or "extensionless" for k in named]
    if len(words) > _NAMED:
        shown = ", ".join(words[:_NAMED])
        return f"this repo doesn't take {shown} or {len(words) - _NAMED} more kinds of file"
    if len(words) == 1:
        if words[0] == "extensionless":
            return "this repo doesn't take files without an extension"
        return f"this repo doesn't take {words[0]} files"
    return f"this repo doesn't take {', '.join(words[:-1])} or {words[-1]} files"
