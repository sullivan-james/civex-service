"""A file field set not to upload to the host (`upload_to_host` false) keeps
its bytes on devices: the record and the file's details sync in full, the
bytes are never sent, and the host says the file is kept on devices rather
than missing or arriving."""

from __future__ import annotations

import pytest

from civex.domain import quality
from civex.domain.exceptions import ValidationError
from civex.domain.query import RecordQuery


def _field(ctx, name: str, **rules):
    ctx.schema_svc.add_field("encounter", name, "file", restrictions=rules or None)
    ctx.commit()


def _cite(ctx, record, **fields):
    data = {"site": "x", "depth": 1.0}
    for name, content in fields.items():
        data[name] = ctx.file_svc.store_bytes(content, f"{name}.bin").to_dict()
    ctx.record_svc.update(str(record.id), data)
    ctx.commit()


def _loc(ctx, record, name):
    ctx.sync_repo._s.expire_all()
    return ctx.record_svc.get(str(record.id)).data[name]["location"]


def test_the_setting_round_trips_and_must_be_true_or_false(pair):
    laptop, _, _ = pair
    _field(laptop, "audio", upload_to_host=False)
    fields = {
        f.field.name: f
        for f in laptop.schema_svc.collect_fields(laptop.schema_svc.get("encounter"))
    }
    assert fields["audio"].field.restrictions["upload_to_host"] is False
    with pytest.raises(ValidationError):
        laptop.schema_svc.update_field(
            "encounter", "audio", restrictions={"upload_to_host": "no"}
        )
    laptop.schema_svc.update_field("encounter", "audio", restrictions={})
    laptop.commit()


def test_the_setting_syncs_like_other_structure(pair, authority):
    laptop, _, _ = pair
    _field(laptop, "audio", upload_to_host=False)
    laptop.sync_svc.sync()
    got = {
        f.field.name: f.field.restrictions
        for f in authority.schema_svc.collect_fields(
            authority.schema_svc.get("encounter")
        )
    }
    assert got["audio"] == {"upload_to_host": False}


def test_bytes_of_a_no_upload_field_stay_while_the_record_and_details_go(
    pair, authority
):
    laptop, _, record = pair
    _field(laptop, "audio", upload_to_host=False)
    _field(laptop, "table")
    _cite(laptop, record, audio=b"big wav", table=b"a,b\n1,2\n")
    assert laptop.sync_svc.status().files_to_send == 1  # the table only

    laptop.sync_svc.sync()
    sent = laptop.sync_svc.send_files()

    assert sent.sent == 1
    here = authority.record_svc.get(str(record.id)).data
    assert here["audio"]["filename"] == "audio.bin"  # details synced in full
    assert here["audio"]["size"] == len(b"big wav")
    assert here["audio"]["sha256"]
    assert not authority.file_svc.exists(here["audio"]["sha256"])
    assert authority.file_svc.exists(here["table"]["sha256"])
    assert here["audio"]["location"]["state"] == "kept"
    assert "Kept on devices" in here["audio"]["location"]["reason"]
    # kept is neither arriving nor missing, however long it has been
    authority.config.sync.arriving_hours = 0
    assert not [
        i
        for k in authority.quality_svc.check(RecordQuery()).kinds
        for i in k.issues
        if i.issue == quality.MISSING_FILE and i.field == "audio"
    ]
    # nothing keeps being owed for it, and the device's own copy is untouched
    assert laptop.sync_svc.status().files_to_send == 0
    assert _loc(laptop, record, "audio")["volume"]
    again = laptop.sync_svc.send_files(everything=True)
    assert again.sent == 0


def test_a_file_also_held_by_an_uploading_field_still_goes(pair, authority):
    laptop, _, record = pair
    _field(laptop, "audio", upload_to_host=False)
    _field(laptop, "copy")
    ref = laptop.file_svc.store_bytes(b"same", "s.bin").to_dict()
    laptop.record_svc.update(
        str(record.id), {"site": "x", "depth": 1.0, "audio": ref, "copy": ref}
    )
    laptop.commit()
    laptop.sync_svc.sync()
    assert laptop.sync_svc.send_files().sent == 1
    assert authority.file_svc.exists(ref["sha256"])


def test_a_device_without_the_bytes_says_kept_not_missing(pair, authority):
    laptop, phone, record = pair
    _field(laptop, "audio", upload_to_host=False)
    _cite(laptop, record, audio=b"big wav")
    laptop.sync_svc.sync()
    laptop.sync_svc.send_files()
    phone.sync_svc.sync()
    phone.sync_svc.probe_files()
    status = phone.sync_svc.status()
    assert status.files_kept == 1
    assert status.files_missing == 0 and status.files_arriving == 0
    assert _loc(phone, record, "audio")["state"] == "kept"
