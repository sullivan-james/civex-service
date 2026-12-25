"""Listing a folder's files without opening them: the one walker.

`walk` yields every file under a folder as its path relative to the folder
(parts joined by `/`), size and modification time, one directory's listing in
memory at a time, so a drive of millions of files is never held whole. It
reads names and sizes only: nothing is opened or hashed, and nothing on the
drive is ever changed.

The order is fixed: each directory's entries sorted by name, a folder walked
where it sorts. So a path's place in a walk is the order of its parts
(`order_key`), and a walk can start after a given path (`after`) to carry on
where an earlier one stopped.

Left out: hidden entries (a name starting with a dot), the folders systems
keep on drives (`SYSTEM_FOLDERS`) and the files they leave (`SYSTEM_FILES`), Civex's own folder and links (a link may
point anywhere, even back up the tree). A folder or file that can't be read is
counted (`on_error`) and passed over, never the end of the walk.

`summarise` walks once and keeps bounded totals: counts and sizes by
extension and by top-level folder, every folder's name (`tree`, for
`domain/folder_tree`), and a sample of paths spread over the whole tree, for
what files' names hold (`domain/path_fields`).
"""

from __future__ import annotations

import errno
import os
import random
import time
from collections.abc import Callable, Collection, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from civex.domain.folder_tree import Folder

#: Folders that systems keep on drives, never brought in.
#: What systems leave in folders people look at.
SYSTEM_FILES = frozenset({"thumbs.db", "ehthumbs.db", "desktop.ini", "icon\r"})
SYSTEM_FOLDERS = frozenset(
    {
        "$RECYCLE.BIN",
        "$Recycle.Bin",
        "System Volume Information",
        "RECYCLER",
        "lost+found",
        "_civex",
    }
)
#: Extensions and top-level folders counted one by one; the rest are "other".
MAX_GROUPS = 200
#: Sample paths kept, and taken from any one folder.
SAMPLES = 300
PER_FOLDER = 3
#: Folders kept by name; past it, those not met yet are only counted.
MAX_FOLDERS = 200_000
#: Files whose names are kept, for rules that go by them; the rest are counted.
MAX_NAMES = 1_000_000


@dataclass(frozen=True)
class ScannedFile:
    path: str  # relative to the folder walked, parts joined by "/"
    size: int
    mtime: float


@dataclass
class Group:
    name: str
    files: int = 0
    bytes: int = 0


@dataclass
class ScanSummary:
    root: str
    files: int = 0
    bytes: int = 0
    folders: int = 0
    unreadable: int = 0  # files or folders passed over because they can't be read
    extensions: list[Group] = field(default_factory=list)  # most bytes first
    top_folders: list[Group] = field(default_factory=list)  # in walk order
    loose: Group = field(default_factory=lambda: Group(""))  # files at the top
    samples: list[str] = field(default_factory=list)
    seconds: float = 0.0
    stopped: bool = False  # the walk was stopped before the end
    # Every folder by name, with its files counted by type (at most MAX_FOLDERS).
    tree: Folder = field(default_factory=Folder, repr=False)
    whole: bool = True  # every folder is in `tree`


def skipped(name: str) -> bool:
    """Whether an entry of this name is left out of every walk."""
    return (
        name.startswith((".", "~$"))
        or name in SYSTEM_FOLDERS
        or name.lower() in SYSTEM_FILES
    )


def order_key(path: str) -> tuple[str, ...]:
    """A relative path's place in a walk."""
    return tuple(p for p in path.split("/") if p)


def extension_of(path: str) -> str:
    """The extension, lower case with its dot, or "" for none."""
    name = path.rsplit("/", 1)[-1]
    stem, dot, ext = name.rpartition(".")
    return f".{ext.lower()}" if dot and stem else ""


def walk(
    root: Path,
    *,
    after: str | None = None,
    subfolders: bool = True,
    on_error: Callable[[str, OSError], None] | None = None,
    on_folder: Callable[[str], None] | None = None,
    exclude: Collection[str] = (),
) -> Iterator[ScannedFile]:
    """Every file under `root` (see the module), in walk order, starting after
    `after` (a relative path from an earlier walk) when given. Folders whose
    real path is in `exclude` are passed over (a project's own folders). A
    name that isn't text (bytes no encoding reads) is told to `on_error` with
    its bytes escaped, and passed over."""
    mark = order_key(after) if after else None

    def descend(folder: Path, parts: tuple[str, ...]) -> Iterator[ScannedFile]:
        try:
            with os.scandir(folder) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError as e:
            if on_error is not None:
                on_error("/".join(parts), e)
            return
        for entry in entries:
            if skipped(entry.name):
                continue
            if not _is_text(entry.name):
                if on_error is not None:
                    on_error(
                        "/".join((*parts, _escaped(entry.name))),
                        OSError(errno.EILSEQ, "The name isn't readable text"),
                    )
                continue
            here = (*parts, entry.name)
            # A folder before the mark is passed over unless the mark is in it.
            if mark is not None and here < mark[: len(here)]:
                continue
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if exclude and os.path.realpath(entry.path) in exclude:
                        continue
                    if subfolders:
                        if on_folder is not None:
                            on_folder("/".join(here))
                        yield from descend(Path(entry.path), here)
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                if mark is not None and here <= mark:
                    continue
                st = entry.stat(follow_symlinks=False)
            except OSError as e:
                if on_error is not None:
                    on_error("/".join(here), e)
                continue
            yield ScannedFile("/".join(here), st.st_size, st.st_mtime)

    yield from descend(root, ())


def matches(path: str, extensions: Sequence[str], folders: Sequence[str]) -> bool:
    """Whether a relative path is among those chosen: one of `extensions`
    (lower case, with the dot; empty: any) inside one of the top-level
    `folders` (empty: anywhere)."""
    if extensions and extension_of(path) not in extensions:
        return False
    if folders:
        top = path.split("/", 1)
        return len(top) > 1 and top[0] in folders
    return True


def _is_text(name: str) -> bool:
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _escaped(name: str) -> str:
    return name.encode("utf-8", "surrogateescape").decode("utf-8", "backslashreplace")


def summarise(
    root: Path,
    *,
    should_stop: Callable[[], bool] | None = None,
    progress: Callable[[ScanSummary], None] | None = None,
    every: float = 0.5,
) -> ScanSummary:
    """Walk `root` once and say what is in it (see the module). Stops early,
    with `stopped` set, when `should_stop` says so; `progress` is told the
    totals so far every `every` seconds."""
    started = time.monotonic()
    summary = ScanSummary(root=str(root))
    extensions: dict[str, Group] = {}
    tops: dict[str, Group] = {}
    other_ext, other_top = Group("other"), Group("other")
    rng = random.Random(0)  # the same sample for the same tree
    seen_candidates = 0
    per_folder: dict[str, int] = {}
    last_folder = ""
    kept = 0
    told = started

    def error(_: str, __: OSError) -> None:
        summary.unreadable += 1

    def folder(_: str) -> None:
        summary.folders += 1

    for f in walk(root, on_error=error, on_folder=folder):
        summary.files += 1
        summary.bytes += f.size
        ext = extension_of(f.path)
        g = extensions.get(ext)
        if g is None and len(extensions) < MAX_GROUPS:
            g = extensions[ext] = Group(ext)
        g = g or other_ext
        g.files += 1
        g.bytes += f.size
        top, slash, _ = f.path.partition("/")
        if not slash:
            summary.loose.files += 1
            summary.loose.bytes += f.size
        else:
            t = tops.get(top)
            if t is None and len(tops) < MAX_GROUPS:
                t = tops[top] = Group(top)
            t = t or other_top
            t.files += 1
            t.bytes += f.size
        if summary.whole:
            kept += summary.tree.add(f.path, ext, summary.files <= MAX_NAMES)
            summary.whole = kept < MAX_FOLDERS
        # A sample spread over the tree: the first few files of each folder
        # are candidates, kept by reservoir sampling.
        parent = f.path.rpartition("/")[0]
        if parent != last_folder:
            per_folder = {}
            last_folder = parent
        taken = per_folder.get(parent, 0)
        if taken < PER_FOLDER:
            per_folder[parent] = taken + 1
            seen_candidates += 1
            if len(summary.samples) < SAMPLES:
                summary.samples.append(f.path)
            else:
                slot = rng.randrange(seen_candidates)
                if slot < SAMPLES:
                    summary.samples[slot] = f.path
        now = time.monotonic()
        if now - told >= every:
            told = now
            if should_stop is not None and should_stop():
                summary.stopped = True
                break
            if progress is not None:
                summary.seconds = now - started
                progress(summary)
    summary.extensions = sorted(
        [*extensions.values(), *([other_ext] if other_ext.files else [])],
        key=lambda g: -g.bytes,
    )
    summary.top_folders = [*tops.values(), *([other_top] if other_top.files else [])]
    summary.samples.sort(key=order_key)
    summary.seconds = time.monotonic() - started
    return summary
