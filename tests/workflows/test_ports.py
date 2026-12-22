"""Ports on disk: tables, folders and values, their hashes, the store and the
generated `datapackage.json`."""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

import frictionless
import pytest

from civex.domain import crosswalk
from civex.workflows import ports
from civex.workflows.interface import Slot

DTYPES = {
    "n": "integer",
    "x": "float",
    "ok": "boolean",
    "day": "date",
    "at": "datetime",
    "name": "string",
    "clip": "file",
}
ROWS = [
    {
        "n": 7,
        "x": 1.5,
        "ok": True,
        "day": "2024-01-05",
        "at": "2024-01-05T10:30:00",
        "name": 'a, "b"',
        "clip": "clips/a.wav",
    },
    {"n": None, "x": None, "ok": False, "day": None, "at": None, "name": None},
]


def test_a_table_round_trips_every_dtype(tmp_path: Path) -> None:
    path = ports.port_path(tmp_path, "t", "table")
    assert ports.write_table(path, DTYPES, iter(ROWS)) == 2
    assert path.name == "t.csv" and (tmp_path / "t.types.csv").exists()
    assert ports.read_types(path) == DTYPES
    back = list(ports.read_rows(path))
    assert back[0] == ROWS[0]
    assert back[1] == {**ROWS[1], "clip": None}  # blank cells are None


def test_python_dates_are_written_as_iso(tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    rows = [{"day": date(2024, 1, 5), "at": datetime(2024, 1, 5, 10, 30)}]
    ports.write_table(path, {"day": "date", "at": "datetime"}, rows)
    assert path.read_bytes() == b"day,at\n2024-01-05,2024-01-05T10:30:00\n"
    assert next(ports.read_rows(path)) == {
        "day": "2024-01-05",
        "at": "2024-01-05T10:30:00",
    }


def test_a_bad_cell_names_its_line(tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    path.write_text("n\n1\nabc\n")
    (tmp_path / "t.types.csv").write_text("name,dtype\nn,integer\n")
    with pytest.raises(ports.PortError, match="line 3: 'abc' is not a whole"):
        list(ports.read_rows(path))


def test_types_must_name_the_csv_columns(tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    path.write_text("a,b\n1,2\n")
    (tmp_path / "t.types.csv").write_text("name,dtype\nb,integer\na,integer\n")
    with pytest.raises(ports.PortError, match="other columns"):
        ports.read_types(path)


def test_the_value_newline_rule(tmp_path: Path) -> None:
    path = ports.port_path(tmp_path, "v", "value")
    ports.write_value(path, "42")
    assert path.read_bytes() == b"42\n" and ports.read_value(path) == "42"
    hashes = set()
    for body in (b"42", b"42\n", b"42\r\n"):
        path.write_bytes(body)
        assert ports.read_value(path) == "42"
        hashes.add(ports.read_port(tmp_path, "v", "value").sha256)
    assert len(hashes) == 1  # echo or printf: the same value
    # Kept as its hash has it, whatever ending it came with.
    store = ports.PortStore(tmp_path / "store")
    port = ports.read_port(tmp_path, "v", "value")
    store.put(tmp_path, port)
    assert store.path(port.files[0].sha256).read_bytes() == b"42\n"
    path.write_bytes(b"two\nlines\n\n")
    assert ports.read_value(path) == "two\nlines\n"  # only one newline goes


def _folder(root: Path, order: list[str]) -> None:
    for rel in order:
        (root / "clips" / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / "clips" / rel).write_text(rel)
    (root / "clips" / "empty").mkdir(exist_ok=True)


def test_folder_hashes_are_stable(tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    _folder(a, ["x.wav", "deep/y.wav", "deep/z/w.txt"])
    _folder(b, ["deep/z/w.txt", "x.wav", "deep/y.wav"])
    pa = ports.read_port(a, "clips", "files")
    pb = ports.read_port(b, "clips", "files")
    assert pa.sha256 == pb.sha256
    assert [f.path for f in pa.files] == [
        "clips/deep/y.wav",
        "clips/deep/z/w.txt",
        "clips/x.wav",
    ]
    (b / "clips" / "x.wav").write_text("changed")
    assert ports.read_port(b, "clips", "files").sha256 != pa.sha256


def test_a_link_is_not_a_file(tmp_path: Path) -> None:
    (tmp_path / "clips").mkdir()
    (tmp_path / "clips" / "secret").symlink_to("/etc/hostname")
    with pytest.raises(ports.PortError, match="link"):
        ports.read_port(tmp_path, "clips", "files")


def test_a_table_hash_covers_its_types(tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    ports.write_table(path, {"n": "integer"}, [{"n": 1}])
    first = ports.read_port(tmp_path, "t", "table").sha256
    ports.write_table(path, {"n": "string"}, [{"n": 1}])
    assert ports.read_port(tmp_path, "t", "table").sha256 != first


def test_read_outputs_declared_gives_and_warnings(tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    ports.write_table(out / "votes.csv", {"n": "integer"}, [{"n": 1}])
    (out / "guessed.csv").write_text("a,b\n1,x\n")
    ports.write_value(out / "best.txt", "0.9")
    (out / "notes.json").write_text("{}")
    (out / "warnings.txt").write_text("")
    gives = [
        Slot(name="votes", kind="table"),
        Slot(name="guessed", kind="table"),
        Slot(name="best", kind="value"),
        Slot(name="clips", kind="files", required=False),
    ]
    store = ports.PortStore(tmp_path / "store")
    got = ports.read_outputs(gives, out, store)
    assert sorted(got.ports) == ["best", "guessed", "votes"]
    assert got.ports["guessed"].types == (("a", "integer"), ("b", "string"))
    assert any("guessed.types.csv is missing" in w for w in got.warnings)
    assert any("notes.json" in w for w in got.warnings)
    assert not any("warnings.txt" in w for w in got.warnings)

    # Kept file by file, and given on under another name.
    votes = got.ports["votes"]
    named = ports.renamed(votes, "counts")
    assert [f.path for f in named.all_files] == ["counts.csv", "counts.types.csv"]
    assert named.sha256 == votes.sha256
    assert all(store.has(f.sha256) for f in named.all_files)
    assert ports.summary(votes, store) == {
        "kind": "table",
        "sha256": votes.sha256,
        "bytes": 4,
        "count": 1,
        "columns": ["n"],
    }

    with pytest.raises(ports.PortError, match="gave no missing: write out/missing"):
        ports.read_outputs([Slot(name="missing", kind="files")], out)


@pytest.mark.parametrize("name,kind", [("n.txt", "value"), ("n.csv", "table")])
def test_an_output_that_is_a_link_is_refused(tmp_path: Path, name, kind) -> None:
    (tmp_path / name).symlink_to("/etc/hostname")
    with pytest.raises(ports.PortError, match="isn't a plain file"):
        ports.read_outputs([Slot(name="n", kind=kind)], tmp_path)


def test_out_itself_may_not_be_a_link(tmp_path: Path) -> None:
    (tmp_path / "secrets" / "clips").mkdir(parents=True)
    (tmp_path / "out").symlink_to(tmp_path / "secrets")
    with pytest.raises(ports.PortError, match="removed its out/"):
        ports.read_outputs([Slot(name="clips", kind="files")], tmp_path / "out")


def test_a_file_kept_elsewhere_is_fetched_when_it_is_asked_for(tmp_path: Path) -> None:
    asked: list[str] = []

    def fetch(sha256: str, dest: Path) -> None:
        asked.append(sha256)
        dest.write_bytes(b"x")

    store = ports.PortStore(tmp_path / "s", fetch)
    assert store.path("abc").read_bytes() == b"x" and store.path("abc")
    assert asked == ["abc"]
    with pytest.raises(ports.PortError, match="no longer kept"):
        ports.PortStore(tmp_path / "t").path("abc")


def test_the_generated_datapackage_validates(tmp_path: Path) -> None:
    side = tmp_path / "in"
    side.mkdir()
    ports.write_table(side / "t.csv", DTYPES, ROWS)
    _folder(side, ["x.wav", "deep/y.wav"])
    ports.write_value(side / "v.txt", "42")
    got = [
        ports.read_port(side, "t", "table"),
        ports.read_port(side, "clips", "files"),
        ports.read_port(side, "v", "value"),
    ]
    dest = side / "datapackage.json"
    dest.write_bytes(ports.manifest(got))
    report = frictionless.validate(str(dest))
    assert report.valid, report.flatten(["type", "note"])
    package = json.loads(dest.read_text())
    assert [p["name"] for p in package["civex:ports"]] == ["t", "clips", "v"]
    schema = package["resources"][0]["schema"]
    assert {f["name"]: f["type"] for f in schema["fields"]}["day"] == "date"
    assert {f["name"]: f.get("civex:type") for f in schema["fields"]}["clip"] == "file"

    # Every civex: property written is a registered one. civex:type is
    # field_descriptor's, written for releases too, and has no row yet.
    registered = {
        cell.ext.split(" ")[0]
        for concept in crosswalk.registry().concepts.values()
        for std, cell in concept.cells.items()
        if std == "frictionless" and cell.ext
    }
    written = {
        key
        for item in [package, *package["resources"], *schema["fields"]]
        for key in item
        if key.startswith("civex:") and key != "civex:type"
    }
    assert {"civex:ports", "civex:port"} <= written <= registered
