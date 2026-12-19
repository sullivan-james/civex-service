"""Which collections' files a device keeps, what is here and what is only on
the server, and freeing space by removing copies the server holds."""

from __future__ import annotations

import pytest

from civex.domain.exceptions import ValidationError


def _with_file(laptop, record, content: bytes, field: str = "scan"):
    laptop.schema_svc.add_field("encounter", field, "file")
    laptop.commit()
    ref = laptop.file_svc.store_bytes(content, f"{field}.bin")
    data = laptop.record_svc.get(str(record.id)).data
    laptop.record_svc.update(str(record.id), {**_plain(data), field: ref.to_dict()})
    laptop.commit()
    laptop.sync_svc.sync()
    laptop.sync_svc.send_files()
    return ref


def _plain(data):
    return {k: v for k, v in data.items() if not isinstance(v, dict)}


def _row(ctx, name="study"):
    return next(r for r in ctx.sync_svc.collection_files() if r.name == name)


def test_the_report_says_what_is_here_and_what_is_only_on_the_server(pair):
    laptop, phone, record = pair
    _with_file(laptop, record, b"twelve bytes")
    phone.sync_svc.sync()

    row = _row(phone)
    assert (row.mode, row.chosen) == ("keep", False)
    assert (row.files_here, row.files_on_server) == (0, 1)
    phone.sync_svc.fetch_files()
    phone.commit()
    row = _row(phone)
    assert (row.files_here, row.bytes_here, row.files_on_server) == (1, 12, 0)


def test_a_record_points_at_its_file_once_the_file_is_downloaded(pair):
    """Which copy a record uses is this computer's own: a record that arrives
    before its file points at none, and at the copy once it is downloaded.
    The laptop's pointer never travels."""
    laptop, phone, record = pair
    ref = _with_file(laptop, record, b"pointed at")
    assert laptop.file_svc._store.copies_used([record.id]) == {
        (record.id, ref.sha256): "default"
    }
    phone.sync_svc.sync()
    assert phone.file_svc._store.copies_used([record.id]) == {}  # not here yet

    phone.sync_svc.fetch_files()
    phone.commit()

    assert phone.file_svc._store.copies_used([record.id]) == {
        (record.id, ref.sha256): "default"
    }
    location = phone.record_svc.get(str(record.id)).data["scan"]["location"]
    assert (location["volume"], location["available"]) == ("default", True)


def test_a_collection_fetched_when_opened_is_not_downloaded_in_the_background(pair):
    laptop, phone, record = pair
    ref = _with_file(laptop, record, b"later")
    phone.sync_svc.sync()

    assert phone.sync_svc.set_collection_mode("study", "opened") == "opened"
    assert phone.sync_svc.files_to_fetch() == 0
    assert phone.sync_svc.fetch_files().fetched == 0
    assert phone.sync_svc.fetch_file(ref.sha256)  # opening it still works

    phone.sync_svc.set_download_files("opened")  # the default
    assert phone.sync_svc.set_collection_mode("study", None) == "opened"
    assert phone.sync_svc.set_collection_mode("study", "keep") == "keep"
    assert _row(phone).chosen


def test_freeing_space_removes_copies_the_server_holds(pair):
    laptop, phone, record = pair
    ref = _with_file(laptop, record, b"big recording")
    phone.sync_svc.sync()
    phone.sync_svc.fetch_files()
    phone.commit()

    counted = phone.sync_svc.free_up("study")
    assert (counted.files, counted.bytes) == (1, len(b"big recording"))
    assert phone.file_svc.exists(ref.sha256)  # counting removes nothing

    done = phone.sync_svc.free_up("study", dry_run=False)
    assert done.files == 1
    assert not phone.file_svc.exists(ref.sha256)
    assert _row(phone).mode == "opened"  # so it isn't fetched straight back
    loc = phone.record_svc.get(str(record.id)).data["scan"]["location"]
    assert loc["state"] == "remote"
    assert phone.sync_svc.fetch_file(ref.sha256)  # and it comes back on demand


def test_a_file_the_server_has_not_got_is_never_removed(pair, authority):
    laptop, _, record = pair
    ref = _with_file(laptop, record, b"only here")
    authority.file_svc._store.delete(ref.sha256)  # say it never arrived
    authority.commit()

    report = laptop.sync_svc.free_up("study", dry_run=False)
    assert (report.files, report.not_on_server) == (0, 1)
    assert laptop.file_svc.exists(ref.sha256)


def test_a_file_a_kept_collection_also_uses_stays(pair):
    laptop, _, record = pair
    ref = _with_file(laptop, record, b"shared")
    laptop.collection_svc.create("archive")
    laptop.record_svc.add(
        "archive", "encounter", {"site": "a", "depth": 1.0, "scan": ref.to_dict()}
    )
    laptop.commit()
    laptop.sync_svc.sync()
    laptop.sync_svc.send_files()

    report = laptop.sync_svc.free_up("study", dry_run=False)
    assert (report.files, report.kept_shared) == (0, 1)
    assert laptop.file_svc.exists(ref.sha256)


def test_without_a_server_there_is_nothing_to_free_up_to(authority):
    import pytest

    with pytest.raises(ValidationError, match="nowhere else"):
        authority.sync_svc.free_up("study")


def test_picked_files_are_downloaded_and_freed_by_the_same_rules(pair):
    from civex.domain.file_access import FileSelection
    from civex.domain.query import RecordQuery

    laptop, phone, record = pair
    ref = _with_file(laptop, record, b"picked")
    phone.sync_svc.sync()
    svc = phone.file_access_svc
    everything = FileSelection(query=RecordQuery(collection="study"))

    on_server = svc.chosen(everything, place="server")
    assert [i.sha256 for i in on_server] == [ref.sha256]
    assert svc.download(on_server)["fetched"] == 1
    phone.commit()
    here = svc.chosen(everything, place="here")
    assert [i.sha256 for i in here] == [ref.sha256]

    # A kept collection's files aren't freed one by one: the background
    # download would only fetch them back.
    kept = svc.free_up(here, dry_run=False)
    assert (kept.files, kept.kept_shared) == (0, 1)
    assert phone.file_svc.exists(ref.sha256)

    phone.sync_svc.set_collection_mode("study", "opened")
    freed = svc.free_up(here, dry_run=False)
    assert freed.files == 1 and not phone.file_svc.exists(ref.sha256)


def test_moving_a_file_only_on_the_server_downloads_it_onto_that_drive(pair, tmp_path):
    """It goes straight there (not to its collection's drive and then moved),
    and that is the whole move."""
    from civex.domain.file_access import FileSelection
    from civex.domain.query import RecordQuery

    laptop, phone, record = pair
    ref = _with_file(laptop, record, b"to the archive")
    phone.sync_svc.sync()
    drive = tmp_path / "archive-drive"
    drive.mkdir()
    phone.store_svc.add_volume("archive", str(drive))
    phone.commit()
    svc = phone.file_access_svc
    items = svc.chosen(FileSelection(query=RecordQuery(collection="study")))

    shas, downloaded, _ = svc.to_move(items, "archive")
    phone.commit()

    assert (shas, downloaded) == ([], 1)
    assert phone.file_svc._store.locate_volumes([ref.sha256]) == {ref.sha256: "archive"}


def test_a_drive_named_by_its_label_takes_the_download_too(pair, tmp_path):
    """The drive is named the way a person knows it; the file still goes
    straight onto it."""
    from civex.domain.file_access import FileSelection
    from civex.domain.query import RecordQuery

    laptop, phone, record = pair
    ref = _with_file(laptop, record, b"to the labelled archive")
    phone.sync_svc.sync()
    drive = tmp_path / "archive-drive"
    drive.mkdir()
    phone.store_svc.add_volume("archive", str(drive))
    phone.store_svc.rename_volume("archive", "Lab archive")
    phone.commit()
    svc = phone.file_access_svc
    items = svc.chosen(FileSelection(query=RecordQuery(collection="study")))

    shas, downloaded, _ = svc.to_move(items, "lab ARCHIVE")
    phone.commit()

    assert (shas, downloaded) == ([], 1)
    assert phone.file_svc._store.locate_volumes([ref.sha256]) == {ref.sha256: "archive"}


def test_a_download_says_how_many_listed_files_it_covers_and_where_the_rest_are(
    pair, authority
):
    """Records that share a file share its download; a file the server hasn't
    got is said to be still on the computer that added it."""
    from civex.domain.file_access import FileSelection
    from civex.domain.query import RecordQuery

    laptop, phone, record = pair
    ref = _with_file(laptop, record, b"shared")
    laptop.record_svc.add(
        "study", "encounter", {"site": "b", "depth": 2.0, "scan": ref.to_dict()}
    )
    laptop.commit()
    laptop.sync_svc.sync()
    laptop.sync_svc.send_files()
    phone.sync_svc.sync()
    svc = phone.file_access_svc
    everything = FileSelection(query=RecordQuery(collection="study"))
    rows = svc.chosen(everything, place="server")
    assert len(rows) == 2  # two records, one file

    got = svc.download(rows[:1])
    phone.commit()
    assert (got["fetched"], got["listed"]) == (1, 1)
    rows = svc.chosen(everything, place="here")
    assert len(rows) == 2  # the other record's row came with it

    lost = laptop.file_svc.store_bytes(b"never sent", "x.bin")
    laptop.record_svc.add(
        "study", "encounter", {"site": "c", "depth": 3.0, "scan": lost.to_dict()}
    )
    laptop.commit()
    laptop.file_svc.object_path(lost.sha256).unlink()  # unplugged before sending
    laptop.sync_svc.sync()
    laptop.sync_svc.send_files()
    phone.sync_svc.sync()
    rows = svc.chosen(everything, place="server")
    got = svc.download(rows)
    assert got["absent_where"] == [
        {
            "reason": "It isn't on this computer, and the server hasn't got it. It was added on 'laptop'.",
            "fix": "The computer that has it sends it when it syncs; if none has, attach the file to the record again.",
            "files": 1,
        }
    ]


def test_a_deleted_records_files_are_not_counted_as_the_collections(pair):
    """What a collection's files are is what its live records use: the report,
    the background download and the storage bar agree with the file list."""
    laptop, phone, record = pair
    _with_file(laptop, record, b"of a record deleted later")
    phone.sync_svc.sync()
    assert _row(phone).files_on_server == 1
    assert phone.sync_svc.files_to_fetch() == 1

    phone.record_svc.delete(str(record.id))
    phone.commit()
    assert _row(phone).files_on_server == 0
    assert phone.sync_svc.files_to_fetch() == 0
    study = _row(phone).id
    storage = phone.file_info_svc.all_collection_storage([study])[study]
    assert (storage.files, storage.unlocated_files) == (0, 0)

    phone.record_svc.restore(str(record.id))  # counted again once it is back
    phone.commit()
    assert _row(phone).files_on_server == 1


def test_freeing_space_removes_every_copy_on_this_computer(pair, tmp_path):
    """A file kept on two homes here goes from both, and both copies count."""
    laptop, phone, record = pair
    ref = _with_file(laptop, record, b"kept twice")
    phone.sync_svc.sync()
    phone.sync_svc.fetch_files()
    drive = tmp_path / "second-home"
    drive.mkdir()
    phone.store_svc.add_volume("second", str(drive))
    phone.file_svc._store._register("second", ref.sha256, len(b"kept twice"))
    (drive / ref.sha256[:2]).mkdir()
    (drive / ref.sha256[:2] / ref.sha256[2:]).write_bytes(b"kept twice")
    phone.commit()

    counted = phone.sync_svc.free_up("study")
    assert (counted.files, counted.bytes) == (1, 2 * len(b"kept twice"))
    phone.sync_svc.free_up("study", dry_run=False)
    assert phone.file_svc._store.copies([ref.sha256]) == {}
    assert not (drive / ref.sha256[:2] / ref.sha256[2:]).exists()


def test_the_files_list_says_which_files_the_server_has(pair):
    from civex.domain.file_access import FileSelection
    from civex.domain.query import RecordQuery

    laptop, _, record = pair
    sent = _with_file(laptop, record, b"went up")  # sync + send
    # A second file, not sent yet.
    later = laptop.file_svc.store_bytes(b"not yet", "later.bin")
    laptop.schema_svc.add_field("encounter", "later", "file")
    data = laptop.record_svc.get(str(record.id)).data
    laptop.record_svc.update(
        str(record.id),
        {**_plain(data), "scan": data["scan"], "later": later.to_dict()},
    )
    laptop.commit()

    svc = laptop.file_access_svc
    everything = FileSelection(query=RecordQuery(collection="study"))
    listing = svc.listing(everything)
    assert listing.server == [
        {"state": "sent", "files": 1, "bytes": len(b"went up")},
        {"state": "unsent", "files": 1, "bytes": len(b"not yet")},
    ]
    assert {i.sha256: i.sent for i in listing.items} == {
        sent.sha256: True,
        later.sha256: False,
    }
    unsent = svc.listing(everything, server="unsent")
    assert [i.sha256 for i in unsent.items] == [later.sha256]
    with pytest.raises(ValidationError):
        svc.listing(everything, server="maybe")
