"""The one walker: names and sizes only, a fixed order, resumable, bounded."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from civex.services import folder_scan as fs


def _tree(root: Path) -> None:
    for rel, size in {
        "b/2.txt": 2,
        "b/1.txt": 1,
        "a/x/3.tif": 3,
        "a/4.TIF": 4,
        "top.csv": 5,
        ".hidden/6.txt": 6,
        "$RECYCLE.BIN/7.txt": 7,
        "_civex/8.txt": 8,
        "a/.dot.txt": 9,
    }.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * size)


def test_walk_order_and_what_is_left_out(tmp_path: Path):
    _tree(tmp_path)
    os.symlink(tmp_path / "b", tmp_path / "c_link")
    got = [(f.path, f.size) for f in fs.walk(tmp_path)]
    assert got == [
        ("a/4.TIF", 4),
        ("a/x/3.tif", 3),
        ("b/1.txt", 1),
        ("b/2.txt", 2),
        ("top.csv", 5),
    ]
    assert [f.path for f in fs.walk(tmp_path)] == sorted(
        (f.path for f in fs.walk(tmp_path)), key=fs.order_key
    )


def test_walk_carries_on_after_a_path(tmp_path: Path):
    _tree(tmp_path)
    assert [f.path for f in fs.walk(tmp_path, after="a/x/3.tif")] == [
        "b/1.txt",
        "b/2.txt",
        "top.csv",
    ]
    assert [f.path for f in fs.walk(tmp_path, after="a")] == [
        "a/4.TIF",
        "a/x/3.tif",
        "b/1.txt",
        "b/2.txt",
        "top.csv",
    ]


def test_unreadable_folders_are_counted_not_fatal(tmp_path: Path, monkeypatch):
    _tree(tmp_path)
    real = os.scandir

    def scandir(path):  # noqa: ANN001
        if str(path).endswith("/b"):
            raise PermissionError("no")
        return real(path)

    monkeypatch.setattr(fs.os, "scandir", scandir)
    s = fs.summarise(tmp_path)
    assert s.unreadable == 1
    assert s.files == 3


def test_summary_totals(tmp_path: Path):
    _tree(tmp_path)
    s = fs.summarise(tmp_path)
    assert (s.files, s.bytes, s.folders) == (5, 15, 3)
    assert {g.name: (g.files, g.bytes) for g in s.extensions} == {
        ".tif": (2, 7),
        ".txt": (2, 3),
        ".csv": (1, 5),
    }
    assert [(g.name, g.files) for g in s.top_folders] == [("a", 2), ("b", 2)]
    assert (s.loose.files, s.loose.bytes) == (1, 5)
    assert set(s.samples) == {f.path for f in fs.walk(tmp_path)}


def test_samples_are_bounded_and_spread(tmp_path: Path):
    for d in range(200):
        folder = tmp_path / f"d{d:03}"
        folder.mkdir()
        for n in range(10):
            (folder / f"{n}.dat").write_bytes(b"")
    s = fs.summarise(tmp_path)
    assert s.files == 2000
    assert len(s.samples) == fs.SAMPLES
    assert len({p.split("/")[0] for p in s.samples}) > 100
    assert all(int(p.rsplit("/", 1)[1][0]) < fs.PER_FOLDER for p in s.samples)


def test_matches_and_glob():
    assert fs.matches("a/b.TIF", [".tif"], ["a"])
    assert not fs.matches("top.tif", [".tif"], ["a"])
    assert fs.matches("any/x.bin", [], [])
    assert fs.extension_of("a/.b") == "" and fs.extension_of("a/b.Tar") == ".tar"


@pytest.mark.skipif(
    sys.platform != "linux" or os.geteuid() == 0,
    reason="Linux names are bytes; root reads anything",
)
def test_names_that_are_not_text_and_project_folders_are_passed_over(tmp_path):
    import os

    (tmp_path / "ok.txt").write_bytes(b"x")
    os.makedirs(tmp_path / "proj" / "vol")
    (tmp_path / "proj" / "vol" / "blob").write_bytes(b"x")
    bad = os.fsencode(tmp_path) + b"/bad\xff.txt"
    with open(bad, "wb") as f:
        f.write(b"x")
    errors: list[str] = []
    got = [
        f.path
        for f in fs.walk(
            tmp_path,
            on_error=lambda p, e: errors.append(p),
            exclude={os.path.realpath(tmp_path / "proj")},
        )
    ]
    assert got == ["ok.txt"]
    assert errors == ["bad\\xff.txt"]


def test_what_systems_leave_in_folders_is_not_a_file_of_the_persons(tmp_path):
    for name in ("a.jpg", "Thumbs.db", "Desktop.ini", "~$notes.docx", "._a.jpg"):
        (tmp_path / name).write_bytes(b"x")
    assert [f.path for f in fs.walk(tmp_path)] == ["a.jpg"]
