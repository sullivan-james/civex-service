"""A host that moved a project's bytes itself (a drive to a bucket, or back)
renames the place in the inventory (`bucket_svc.relocate`): what is stored
where, and which copy each record uses. Records and history are untouched."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from civex.config import S3_VOLUME
from civex.context import AppContext
from civex.db.models import FileReference, StoredObject
from civex.domain.exceptions import ValidationError
from civex.repositories.local import inventory


def _places(ctx: AppContext) -> tuple[dict[str, set[str]], set[str | None]]:
    s = ctx._session
    stored: dict[str, set[str]] = {}
    for sha, volume in s.execute(select(StoredObject.sha256, StoredObject.volume)):
        stored.setdefault(sha, set()).add(volume)
    pointed = {v for (v,) in s.execute(select(FileReference.volume))}
    return stored, pointed


@pytest.fixture()
def with_files(ctx: AppContext):
    ctx.schema_svc.create("site")
    ctx.schema_svc.add_field("site", "photo", "file")
    ctx.collection_svc.create("north")
    a = ctx.file_svc.store_bytes(b"a photo", "a.jpg")
    b = ctx.file_svc.store_bytes(b"another", "b.jpg")
    ctx.record_svc.add("north", "site", {"photo": a.to_dict()})
    ctx.record_svc.add("north", "site", {"photo": b.to_dict()})
    ctx.commit()
    (drive,) = inventory.held(ctx._session)
    return drive, a.sha256, b.sha256


def test_the_inventory_names_the_new_place_and_a_second_run_changes_nothing(
    ctx, with_files
):
    drive, a, b = with_files
    s = ctx._session

    assert inventory.relocate(s, drive, S3_VOLUME) == 2
    ctx.commit()
    stored, pointed = _places(ctx)
    assert stored == {a: {S3_VOLUME}, b: {S3_VOLUME}}
    assert pointed == {S3_VOLUME}
    assert inventory.held(s) == {S3_VOLUME: (2, len(b"a photo") + len(b"another"))}

    assert inventory.relocate(s, drive, S3_VOLUME) == 0
    assert _places(ctx) == (stored, pointed)


def test_a_copy_already_recorded_at_the_new_place_is_kept_once(ctx, with_files):
    drive, a, b = with_files
    s = ctx._session
    s.add(StoredObject(sha256=a, volume=S3_VOLUME, size=len(b"a photo")))
    ctx.commit()

    assert inventory.relocate(s, drive, S3_VOLUME) == 1  # only b was renamed
    ctx.commit()
    stored, pointed = _places(ctx)
    assert stored == {a: {S3_VOLUME}, b: {S3_VOLUME}}
    assert pointed == {S3_VOLUME}


def test_files_come_back_from_a_bucket_to_the_drive(ctx, with_files):
    drive, a, b = with_files
    s = ctx._session
    inventory.relocate(s, drive, S3_VOLUME)
    ctx.commit()

    # This project keeps its files on the drive, so that is where they may go.
    assert ctx.bucket_svc.relocate(S3_VOLUME, drive) == 2
    ctx.commit()
    stored, pointed = _places(ctx)
    assert stored == {a: {drive}, b: {drive}}
    assert pointed == {drive}
    assert ctx.file_svc.retrieve(a) == b"a photo"


def test_only_the_place_the_project_uses_can_be_named(ctx, with_files):
    drive, *_ = with_files
    with pytest.raises(ValidationError, match="doesn't keep its files on 's3'"):
        ctx.bucket_svc.relocate(drive, S3_VOLUME)
    assert ctx.bucket_svc.relocate(drive, drive) == 0
    stored, _ = _places(ctx)
    assert all(v == {drive} for v in stored.values())
