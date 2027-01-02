"""A file is asked for by its SHA-256 and nothing else: whatever is not one is
refused, or names nothing, before a path or a storage key is made from it."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from civex.config import S3Config
from civex.context import AppContext
from civex.domain.exceptions import ValidationError
from civex.domain.file_refs import checked_sha256, is_sha256
from civex.repositories.s3.store import S3ObjectStore
from civex.services.record_service import _file_refs_of
from civex.services.transfer_notes import TransferNotes

GOOD = "0123456789abcdef" * 4


def _not_hashes(outside: Path) -> list[str]:
    return [
        "",
        "ab",
        GOOD[:-1],
        GOOD + "0",
        GOOD.upper(),
        GOOD + "\n",
        "ab" + str(outside),
        "ab/../" + outside.name,
    ]


@pytest.fixture
def outside(tmp_path: Path) -> Path:
    f = tmp_path / "outside.csv"
    f.write_text("a,b\n1,2\n")
    return f


def test_only_a_whole_lowercase_hash_is_one(outside: Path) -> None:
    assert is_sha256(GOOD) and checked_sha256(GOOD) == GOOD
    assert not is_sha256(None) and not is_sha256(7)
    for value in _not_hashes(outside):
        assert not is_sha256(value), value
        with pytest.raises(ValidationError):
            checked_sha256(value)


def test_the_store_finds_nothing_for_what_is_not_a_hash(
    ctx: AppContext, outside: Path
) -> None:
    ref = ctx.file_svc.store_bytes(b"kept", "kept.txt")
    assert ctx.file_svc.retrieve(ref.sha256) == b"kept"
    for value in _not_hashes(outside):
        assert not ctx.file_svc.exists(value), value
        for read in (ctx.file_svc.local_path, ctx.file_svc.retrieve):
            with pytest.raises((FileNotFoundError, ValidationError)):
                read(value)
    assert outside.exists()


def test_a_bucket_key_is_made_only_from_a_hash(outside: Path) -> None:
    store = S3ObjectStore(S3Config(bucket="b", prefix="p"), client=object())
    assert store.key_of(GOOD) == f"p/{GOOD[:2]}/{GOOD[2:]}"
    for value in _not_hashes(outside):
        with pytest.raises(ValidationError):
            store.key_of(value)


def test_a_transfers_notes_stay_in_their_folder(tmp_path: Path, outside: Path) -> None:
    notes = TransferNotes(tmp_path / "incoming")
    assert notes.part_path(GOOD).parent == tmp_path / "incoming"
    for value in _not_hashes(outside):
        for path_of in (notes.part_path, notes.ranges_path, notes.upload_path):
            with pytest.raises(ValidationError):
                path_of(value)


def test_a_record_cites_a_file_only_by_a_hash(outside: Path) -> None:
    assert _file_refs_of({"sha256": GOOD}, "file", "f")
    for value in _not_hashes(outside):
        with pytest.raises(ValidationError):
            _file_refs_of({"sha256": value}, "file", "f")
        with pytest.raises(ValidationError):
            _file_refs_of([{"sha256": value}], "file_list", "f")


def test_the_import_routes_refuse_what_is_not_a_hash(
    client: TestClient, outside: Path
) -> None:
    for value in _not_hashes(outside):
        asked = {"sha256": value, "filename": "outside.csv"}
        assert client.get("/api/import/inspect", params=asked).status_code == 422, value
        body = {**asked, "collection": "c", "kind": "k", "columns": []}
        assert client.post("/api/import/run", json=body).status_code == 422, value
