"""The unit lock holds for a device's push: the authority judges a field's
unit change against the values it holds (the rule `SchemaService.update_field`
applies, `check_unit_lock`), since a device may not hold them all."""

from __future__ import annotations

import pytest

from civex.domain.sync import SyncEntry
from civex.testing.peers import join, principal, push, wire

DEPTH = "http://vocab.nerc.ac.uk/collection/P01/current/ADEPZZ01/"


def _authority(project):
    authority = project("authority")
    authority.schema_svc.create("cast")
    authority.schema_svc.add_field(
        "cast", "o2", "float", restrictions={"unit": "umol/kg"}
    )
    authority.collection_svc.create("sea")
    authority.commit()
    return authority


def _field(ctx):
    (field,) = ctx.schema_svc.get("cast").fields
    return field


def test_a_pushed_unit_change_is_refused_while_the_server_holds_values(project):
    authority = _authority(project)
    laptop = project("laptop")
    join(authority, laptop)
    # A value the laptop has not seen.
    authority.record_svc.add("sea", "cast", {"o2": 210.0})
    authority.commit()
    # Nothing here holds a value, so the laptop may change it locally...
    laptop.schema_svc.update_field("cast", "o2", restrictions={"unit": "mmol/kg"})
    laptop.commit()
    (result,) = push(authority, laptop).results
    # ...but the server refuses it, and says why.
    assert result.status != "applied"
    assert "can't change" in (result.message or "")
    assert _field(authority).restrictions == {"unit": "umol/kg"}


def test_a_pushed_unit_change_goes_in_while_nothing_is_held(project):
    authority = _authority(project)
    laptop = project("laptop")
    join(authority, laptop)
    laptop.schema_svc.update_field("cast", "o2", restrictions={"unit": "mmol/kg"})
    laptop.commit()
    (result,) = push(authority, laptop).results
    assert result.status == "applied", result.message
    assert _field(authority).restrictions == {"unit": "mmol/kg"}


def test_a_code_given_to_a_plain_label_goes_in_with_values_held(project):
    authority = _authority(project)
    authority.record_svc.add("sea", "cast", {"o2": 210.0})
    authority.commit()
    laptop = project("laptop")
    join(authority, laptop)
    rules = {"unit": "umol/kg", "unit_code": "umol/kg"}
    laptop.schema_svc.update_field("cast", "o2", restrictions=rules)
    laptop.commit()
    (result,) = push(authority, laptop).results
    assert result.status == "applied", result.message
    assert _field(authority).restrictions == rules


# A value is sent stamped with the unit its device has (`SyncEntry.units`).
# The authority never takes one under another unit
# (`SyncAuthorityService._unit_moved`): refused, the record stays on the device
# as refused work, never re-labelled.


def _held(ctx, record) -> bool:
    return ctx.record_svc.records_repo.get_by_id(record.id) is not None


def test_values_in_a_refused_unit_are_refused_with_it(project):
    authority = _authority(project)
    authority.collection_svc.create("lake")
    authority.commit()
    laptop = project("laptop")
    join(authority, laptop)
    authority.record_svc.add("sea", "cast", {"o2": 210.0})
    authority.commit()
    laptop.schema_svc.update_field("cast", "o2", restrictions={"unit": "mmol/kg"})
    laptop.commit()
    lake = laptop.record_svc.add("lake", "cast", {"o2": 0.2})  # in mmol/kg
    laptop.commit()
    field, record = push(authority, laptop).results
    assert field.status == "rejected" and "can't change" in (field.message or "")
    assert record.status == "rejected"
    assert "mmol/kg" in (record.message or "") and "converted" in record.message
    assert not _held(authority, lake)
    assert _field(authority).restrictions == {"unit": "umol/kg"}


def test_values_entered_before_the_server_changed_the_unit_are_refused(project):
    authority = _authority(project)
    laptop = project("laptop")
    join(authority, laptop)
    # Offline, the laptop enters a value in umol/kg; meanwhile the unit is
    # changed on the server, where nothing held a value yet.
    entered = laptop.record_svc.add("sea", "cast", {"o2": 210.0})
    laptop.commit()
    authority.schema_svc.update_field("cast", "o2", restrictions={"unit": "mmol/kg"})
    authority.commit()
    (record,) = push(authority, laptop).results
    assert record.status == "rejected" and "umol/kg" in (record.message or "")
    assert not _held(authority, entered)


def test_values_entered_without_a_unit_are_refused_once_it_has_one(project):
    # A unit given to values already held says what they were; a value
    # entered with no unit says nothing, and could be in any unit.
    authority = project("authority")
    authority.schema_svc.create("cast")
    authority.schema_svc.add_field("cast", "depth", "float")
    authority.collection_svc.create("sea")
    authority.commit()
    laptop = project("laptop")
    join(authority, laptop)
    laptop.record_svc.add("sea", "cast", {"depth": 12.0})
    laptop.commit()
    authority.schema_svc.update_field("cast", "depth", restrictions={"unit": "m"})
    authority.commit()
    (record,) = push(authority, laptop).results
    assert record.status == "rejected" and "no unit" in (record.message or "")


def test_a_device_changing_a_unit_then_entering_values_goes_in(project):
    # Its own change, taken in the same push, is the unit it entered them in.
    authority = _authority(project)
    laptop = project("laptop")
    join(authority, laptop)
    laptop.schema_svc.update_field("cast", "o2", restrictions={"unit": "mmol/kg"})
    laptop.commit()
    laptop.record_svc.add("sea", "cast", {"o2": 0.2})
    laptop.commit()
    results = push(authority, laptop).results
    assert [r.status for r in results] == ["applied", "applied"]
    assert _field(authority).restrictions == {"unit": "mmol/kg"}


def test_a_first_push_of_new_fields_and_their_values_goes_in(project):
    authority = project("authority")
    laptop = project("laptop")
    join(authority, laptop)
    laptop.schema_svc.create("cast")
    laptop.schema_svc.add_field("cast", "o2", "float", restrictions={"unit": "m"})
    laptop.collection_svc.create("sea")
    laptop.record_svc.add("sea", "cast", {"o2": 1.0})
    laptop.commit()
    result = push(authority, laptop)
    assert {r.status for r in result.results} == {"applied"}, result.results


def test_an_unchanged_value_in_an_edit_is_not_judged_again(project):
    authority = _authority(project)
    laptop = project("laptop")
    rec = authority.record_svc.add("sea", "cast", {"o2": 210.0})
    authority.commit()
    join(authority, laptop)
    laptop.record_svc.update(str(rec.id), {"o2": 210.0})  # no value changes
    laptop.commit()
    for r in push(authority, laptop).results:
        assert r.status == "applied", r.message


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"term": "depth in metres"}, "IRI"),
        ({"description": "x" * 1001}, "longer than 1000"),
        ({"restrictions": {"unit": "umol/kg", "unit_code": "not ucum!"}}, "UCUM"),
        ({"restrictions": {"unit": "m", "unit_code": "ft"}}, "UCUM code of m"),
    ],
)
def test_a_pushed_field_meets_the_same_checks(project, change, why) -> None:
    # A device runs these checks too: a state that fails them was made around
    # them, and the authority refuses it before it is written.
    authority = project("authority")
    authority.schema_svc.create("sample")
    authority.schema_svc.add_field(
        "sample", "depth", "float", description="Below the surface", term=DEPTH
    )
    authority.commit()
    laptop = project("laptop")
    join(authority, laptop)
    laptop.schema_svc.update_field("sample", "depth", label="Depth (m)")
    laptop.commit()
    (entry,) = [
        SyncEntry.from_dict(wire(e.to_dict()))
        for e in laptop.sync_repo.pending_entries(10)
    ]
    held = {"term": DEPTH, "description": "Below the surface", "restrictions": {}}
    for key, value in change.items():
        entry.delta[key] = {"before": held[key], "after": value}
    (result,) = authority.authority_svc.push(
        principal(authority, "laptop"), [entry]
    ).results
    authority.commit()
    assert result.status == "rejected" and why in (result.message or ""), result
    (depth,) = authority.schema_svc.get("sample").fields
    assert (depth.term, depth.description, depth.restrictions) == (
        DEPTH,
        "Below the surface",
        {},
    )


def _entry_state(ctx, record_id) -> str:
    from sqlalchemy import select

    from civex.db.models import AuditLog

    return ctx._session.scalar(
        select(AuditLog.sync_state).where(
            AuditLog.entity_id == record_id, AuditLog.action == "create"
        )
    )


def test_a_refused_value_stays_on_the_device_and_goes_once_re_entered(project):
    from civex.testing.peers import connect, device

    authority = _authority(project)
    laptop = device(project, authority, "laptop")
    connect(laptop)
    rec = laptop.record_svc.add("sea", "cast", {"o2": 210.0})  # in umol/kg
    laptop.commit()
    authority.schema_svc.update_field("cast", "o2", restrictions={"unit": "mmol/kg"})
    authority.commit()
    laptop.sync_svc.sync()
    assert not _held(authority, rec)
    # Kept on the laptop as refused work, never re-labelled.
    assert laptop.record_svc.records_repo.get_by_id(rec.id).data
    assert _entry_state(laptop, rec.id) == "rejected"
    assert _field(laptop).restrictions == {"unit": "mmol/kg"}  # (pulled)
    # Entered again in the field's unit, it goes in.
    laptop.record_svc.update(str(rec.id), {"o2": 0.21})
    laptop.commit()
    laptop.sync_svc.sync()
    assert _held(authority, rec)


def test_values_pushed_after_their_unit_change_was_refused_are_refused(project):
    authority = _authority(project)
    laptop = project("laptop")
    join(authority, laptop)
    authority.record_svc.add("sea", "cast", {"o2": 210.0})
    authority.commit()
    laptop.schema_svc.update_field("cast", "o2", restrictions={"unit": "mmol/kg"})
    laptop.commit()
    (field,) = push(authority, laptop).results
    assert field.status == "rejected"
    later = laptop.record_svc.add("sea", "cast", {"o2": 0.2})  # in mmol/kg
    laptop.commit()
    push(authority, laptop)
    assert not _held(authority, later)


def test_a_value_entered_under_a_plain_label_goes_in_once_it_has_a_code(project):
    # The same label with its code is the same unit.
    authority = _authority(project)
    laptop = project("laptop")
    join(authority, laptop)
    laptop.record_svc.add("sea", "cast", {"o2": 210.0})
    laptop.commit()
    rules = {"unit": "umol/kg", "unit_code": "umol/kg"}
    authority.schema_svc.update_field("cast", "o2", restrictions=rules)
    authority.commit()
    (record,) = push(authority, laptop).results
    assert record.status == "applied", record.message


def test_a_record_change_carries_its_units(project):
    authority = _authority(project)
    laptop = project("laptop")
    join(authority, laptop)
    laptop.schema_svc.add_field("cast", "depth", "float", restrictions={"unit": "ft"})
    laptop.schema_svc.add_field("cast", "note", "string")
    rec = laptop.record_svc.add("sea", "cast", {"o2": 1.0, "depth": 2.0, "note": "x"})
    laptop.commit()
    fields = {f.name: str(f.id) for f in laptop.schema_svc.get("cast").fields}
    (entry,) = [
        e for e in laptop.sync_repo.pending_entries(10) if e.entity_id == rec.id
    ]
    assert entry.units == {
        fields["o2"]: ["umol/kg", None],
        fields["depth"]: ["ft", "[ft_i]"],
    }


def test_a_unit_the_device_gives_its_own_values_goes_in_with_them(project):
    # The lock lets a field with values be given a unit: it says what they
    # were. Sent together, the field change goes first and the values with it.
    authority = project("authority")
    authority.schema_svc.create("cast")
    authority.schema_svc.add_field("cast", "depth", "float")
    authority.collection_svc.create("sea")
    authority.commit()
    laptop = project("laptop")
    join(authority, laptop)
    laptop.record_svc.add("sea", "cast", {"depth": 12.0})
    laptop.commit()
    laptop.schema_svc.update_field("cast", "depth", restrictions={"unit": "m"})
    laptop.commit()
    results = push(authority, laptop).results
    assert {r.status for r in results} == {"applied"}, results


# A value carries the unit it was entered in, per field, whatever is sent with
# it later: an edit of a record the authority never took sends it whole, each
# value stamped from the entry that last set it.


def _o2_and_note(project):
    authority = _authority(project)
    authority.schema_svc.add_field("cast", "note", "string")
    authority.commit()
    return authority


def test_an_edit_keeping_a_refused_value_is_refused_and_re_entering_it_goes(
    project,
):
    from civex.testing.peers import connect, device

    authority = _o2_and_note(project)
    laptop = device(project, authority, "laptop")
    connect(laptop)
    rec = laptop.record_svc.add("sea", "cast", {"o2": 210.0})  # umol/kg
    laptop.commit()
    authority.schema_svc.update_field("cast", "o2", restrictions={"unit": "mmol/kg"})
    authority.commit()
    laptop.sync_svc.sync()
    assert not _held(authority, rec)
    # Another value edited, this one left as it was: still in umol/kg.
    laptop.record_svc.update(str(rec.id), {"o2": 210.0, "note": "checked"})
    laptop.commit()
    laptop.sync_svc.sync()
    assert not _held(authority, rec)
    # Entered again, in the field's unit now: it goes.
    laptop.record_svc.update(str(rec.id), {"o2": 0.21, "note": "checked"})
    laptop.commit()
    laptop.sync_svc.sync()
    held = authority.record_svc.records_repo.get_by_id(rec.id)
    assert held is not None
    assert sorted(held.data.values(), key=str) == sorted([0.21, "checked"], key=str)


def test_a_push_tried_again_keeps_the_units_values_were_entered_in(project):
    from civex.testing.peers import connect, device

    authority = _authority(project)
    laptop = device(project, authority, "laptop", flaky=True)
    connect(laptop)
    rec = laptop.record_svc.add("sea", "cast", {"o2": 210.0})  # umol/kg
    laptop.commit()
    authority.schema_svc.update_field("cast", "o2", restrictions={"unit": "mmol/kg"})
    authority.commit()
    laptop._holder["transport"].fail("push", times=1)
    try:
        laptop.sync_svc.sync()  # pulled the new unit; the push failed
    except Exception:
        pass
    laptop._holder["transport"].clear()
    laptop.sync_svc.sync()
    assert not _held(authority, rec)
    assert _field(laptop).restrictions == {"unit": "mmol/kg"}


def test_values_either_side_of_a_unit_change_keep_their_own(project):
    from civex.testing.peers import connect, device

    authority = _authority(project)
    laptop = device(project, authority, "laptop")
    connect(laptop)
    first = laptop.record_svc.add("sea", "cast", {"o2": 210.0})  # umol/kg
    laptop.commit()
    authority.schema_svc.update_field("cast", "o2", restrictions={"unit": "mmol/kg"})
    authority.commit()
    # The new unit arrives; nothing is sent yet.
    laptop.sync_svc._pull(laptop.sync_svc._transport())
    laptop.commit()
    later = laptop.record_svc.add("sea", "cast", {"o2": 0.3})  # mmol/kg
    laptop.commit()
    stamps = {
        e.entity_id: e.units
        for e in laptop.sync_repo.pending_entries(10)
        if e.entity_type == "record"
    }
    o2 = str(_field(laptop).id)
    assert stamps == {
        first.id: {o2: ["umol/kg", None]},
        later.id: {o2: ["mmol/kg", None]},
    }
    laptop.sync_svc.sync()
    assert not _held(authority, first) and _held(authority, later)


@pytest.mark.parametrize(
    "bad", ["x", ["a"], {"F": 5}, {"F": ["kg"]}, {"F": [1, None]}, {"F": "kg"}]
)
def test_malformed_units_are_refused_alone(project, bad):
    authority = _authority(project)
    laptop = project("laptop")
    join(authority, laptop)
    laptop.record_svc.add("sea", "cast", {"o2": 1.0})
    good = laptop.record_svc.add("sea", "cast", {"o2": 2.0})
    laptop.commit()
    entries = [
        SyncEntry.from_dict(wire(e.to_dict()))
        for e in laptop.sync_repo.pending_entries(10)
    ]
    fid = str(_field(authority).id)
    entries[0].units = (
        {fid: v for v in bad.values()} if isinstance(bad, dict) else bad
    )
    first, second = authority.authority_svc.push(
        principal(authority, "laptop"), entries
    ).results
    authority.commit()
    assert first.status == "rejected" and "units" in (first.message or "")
    assert second.status == "applied" and _held(authority, good)


def test_kept_units_go_once_everything_is_taken(project):
    from civex.repositories.local import _unit_stamps as unit_stamps

    authority = _authority(project)
    laptop = project("laptop")
    join(authority, laptop)
    laptop.record_svc.add("sea", "cast", {"o2": 1.0})
    laptop.commit()
    fid = _field(laptop).id
    s = laptop._session
    unit_stamps.freeze(s, fid, ["umol/kg", None])
    assert list(unit_stamps.held(s)) == [str(fid)]
    unit_stamps.prune(s)  # still waiting to be sent: kept
    assert list(unit_stamps.held(s)) == [str(fid)]
    push(authority, laptop)  # taken
    unit_stamps.prune(s)
    assert unit_stamps.held(s) == {}
    # And a second change lets go of a first whose changes went meanwhile.
    laptop.record_svc.add("sea", "cast", {"o2": 2.0})
    laptop.commit()
    unit_stamps.freeze(s, fid, ["umol/kg", None])
    push(authority, laptop)
    laptop.record_svc.add("sea", "cast", {"o2": 3.0})
    laptop.commit()
    unit_stamps.freeze(s, fid, ["mmol/kg", None])
    assert [m[1] for m in unit_stamps.held(s)[str(fid)]] == [["mmol/kg", None]]
