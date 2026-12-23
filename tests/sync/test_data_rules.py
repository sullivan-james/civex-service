"""A record that breaks a data rule (a required field empty, a value outside its
field's restrictions) is taken in like any other and flagged: in the answer, as
an `unfit` item on the change that brought it. Only a value that is not of its
field's kind, a missing reference, a taken key and the like are still refused.

New records are judged in full; an edit by what it changed and the required
fields it emptied, so an old problem is never held against an unrelated edit.
The bulk path takes flagged records with the rest of their run."""

from __future__ import annotations

import dataclasses
import uuid

import pytest

import civex.services.sync_service as sync_service
from civex.domain.sync import SyncEntry
from civex.testing.peers import connect, device

from .test_bulk_push_limited import World, compare, push
from .test_bulk_push import Batch, _compare, count_bulk, rows, send, two_authorities


class Rules(Batch):
    """`encounter`: site (string, required), depth (0 to 100), kind (a, b)."""

    def __init__(self, project, authority_structure: bool = True) -> None:
        self.laptop = laptop = project("laptop")
        laptop.schema_svc.create("encounter")
        laptop.schema_svc.add_field("encounter", "site", "string", required=True)
        laptop.schema_svc.add_field(
            "encounter", "depth", "float", restrictions={"min": 0, "max": 100}
        )
        laptop.schema_svc.add_field(
            "encounter", "kind", "string", restrictions={"choices": ["a", "b"]}
        )
        laptop.schema_svc.add_field(
            "encounter", "tag", "string", restrictions={"choices": ["x", "y"]}
        )
        laptop.schema_svc.add_field(
            "encounter", "seen", "date", restrictions={"precision": "day"}
        )
        laptop.schema_svc.add_field(
            "encounter", "when", "datetime", restrictions={"min": "2000-01-01T00:00:00"}
        )
        laptop.schema_svc.add_field("encounter", "note", "string")
        laptop.collection_svc.create("mine")
        laptop.commit()
        self.structure = self.take()
        self.ids = {
            f.name: str(f.id) for f in laptop.schema_svc.get("encounter").fields
        }

    def make(self, **values) -> SyncEntry:
        entry = self.add("mine", site="s", depth=1.0, kind="a")
        data = entry.new_data["data"]
        for name, value in values.items():
            if value is None:
                data.pop(self.ids[name], None)
            else:
                data[self.ids[name]] = value
        return entry

    def add(self, dataset, **values) -> SyncEntry:  # type: ignore[override]
        self.laptop.record_svc.add(dataset, "encounter", values)
        self.laptop.commit()
        [entry] = [e for e in self.take() if e.entity_type == "record"]
        return entry


def flags(answer) -> list[tuple[str, str, str]]:
    return [
        (c["kind"], c["field"], c["code"]) for c in answer[3] if c["kind"] == "unfit"
    ]


def test_records_breaking_rules_go_in_with_the_run_and_are_flagged(
    project, monkeypatch
):
    w = Rules(project)
    batch = [
        w.make(),
        w.make(site=None),  # required, missing
        w.make(depth=500.0),  # above its maximum
        w.make(kind="zzz"),  # not one of the choices
        w.make(site=None, depth=-1.0),  # two rules: two flags, one per field
        w.make(),
    ]
    fast, slow = two_authorities(project)
    calls = count_bulk(fast, monkeypatch)

    def no_settling(*a, **k):
        raise AssertionError("a flagged record left the bulk run")

    answers = {}
    for name, authority in (("fast", fast), ("slow", slow)):
        send(authority, w.structure)
        if name == "fast":
            monkeypatch.setattr(fast.authority_svc, "_settle", no_settling)
        answers[name], _ = send(authority, batch)
        if name == "fast":
            monkeypatch.undo()
    assert calls == [6]  # one run, flagged records included
    assert answers["fast"] == answers["slow"]
    assert rows(fast) == rows(slow)
    got = answers["fast"]
    assert [r[1] for r in got] == ["applied"] * 6
    f = {n: f"data.{i}" for n, i in w.ids.items()}
    assert flags(got[0]) == []
    assert flags(got[1]) == [("unfit", f["site"], "data")]
    assert flags(got[2]) == [("unfit", f["depth"], "data")]
    assert flags(got[3]) == [("unfit", f["kind"], "data")]
    assert sorted(flags(got[4])) == sorted(
        [("unfit", f["site"], "data"), ("unfit", f["depth"], "data")]
    )
    assert "maximum" in next(c for c in got[2][3])["message"]
    assert "required" in next(c for c in got[1][3])["message"]
    held = fast.record_svc.get(str(batch[2].entity_id)).data
    assert held["depth"] == 500.0  # kept as sent


def test_what_is_not_a_rule_is_still_refused(project, monkeypatch):
    w = Rules(project)
    bad = w.make(depth="deep")  # not a number: not a value of its field's kind
    ok = w.make(site=None)
    answers, calls = _compare(project, w.structure, [[bad, ok]], monkeypatch)
    assert answers == [["rejected", "applied"]]


def test_a_flagged_record_in_an_action_does_not_fail_the_action(project):
    w = Rules(project)
    entry = w.make(site=None)
    batch = [entry]
    answers, _ = _compare(project, w.structure, [batch])
    assert answers == [["applied"]]


def _tighten(authority, **change):
    authority.schema_svc.update_field("encounter", **change)
    authority.commit()


def test_an_edit_is_judged_by_what_it_changed(project):
    """The rules got stricter after the data was made: an edit that leaves an
    old problem alone is not flagged for it; one that sets a value outside the
    rule, or empties a required field, is."""
    w = Rules(project)
    authority = project("authority")
    send(authority, w.structure)
    made = [w.add("mine", site=n, depth=1.0, kind="a") for n in "abc"]
    send(authority, made)
    _tighten(authority, field_name="depth", restrictions={"min": 0, "max": 0.5})
    _tighten(authority, field_name="kind", required=True)
    for e in made:
        w.laptop.record_svc.update(
            str(e.entity_id), {"site": "x", "depth": 1.5, "kind": "a"}
        )
    w.laptop.commit()
    # (the laptop does not know the new rules: its own edits are fine to it)
    edits = {e.entity_id: e for e in w.take() if e.entity_type == "record"}
    answers, _ = send(authority, [edits[e.entity_id] for e in made])
    # every edit set depth 1.0, above the new maximum: changed, so flagged
    assert [flags(a) for a in answers] == [
        [("unfit", f"data.{w.ids['depth']}", "data")]
    ] * 3

    # An unrelated edit of the same record, still above the maximum, is not.
    w.laptop.record_svc.update(
        str(made[0].entity_id), {"site": "a2", "depth": 1.5, "kind": "a"}
    )
    w.laptop.commit()
    [unrelated] = [e for e in w.take() if e.entity_type == "record"]
    answers, _ = send(authority, [unrelated])
    assert [r[1] for r in answers] == ["applied"] and flags(answers[0]) == []

    # Emptying a required field is flagged (`kind` became required on the
    # authority; its records held a value).
    w.laptop.record_svc.update(str(made[1].entity_id), {"site": "b", "depth": 1.5})
    w.laptop.commit()
    [clears] = [e for e in w.take() if e.entity_type == "record"]
    answers, _ = send(authority, [clears])
    assert flags(answers[0]) == [("unfit", f"data.{w.ids['kind']}", "data")]


@pytest.fixture()
def laptop_and_phone(project, authority):
    laptop = device(project, authority, "laptop")
    laptop.schema_svc.create("call")
    laptop.schema_svc.add_field("call", "annotation", "string")
    laptop.schema_svc.add_field("call", "note", "string")
    laptop.collection_svc.create("survey")
    laptop.commit()
    connect(laptop)
    phone = device(project, authority, "phone")
    connect(phone)
    return laptop, phone


def test_a_flag_reaches_the_pusher_shows_in_the_data_check_and_clears_when_fixed(
    laptop_and_phone, authority
):
    laptop, phone = laptop_and_phone
    made = laptop.record_svc.add(
        "survey", "call", {"annotation": "M (odd)", "note": "a"}
    )
    laptop.commit()
    phone.schema_svc.update_field(
        "call", "annotation", restrictions={"choices": ["Y", "M", "N"]}
    )
    phone.commit()
    phone.sync_svc.sync()
    laptop.sync_svc.sync()

    # Taken in: the authority and the other device hold it, nothing refused.
    assert authority.record_svc.get(str(made.id)).data["annotation"] == "M (odd)"
    assert [c for c in laptop.sync_svc.conflicts() if c.kind == "rejected"] == []
    state = laptop.sync_svc.record_sync(made.id)
    assert state.state == "unfit" and "must be one of" in (state.message or "")
    [item] = [c for c in laptop.sync_svc.conflicts() if c.kind == "unfit"]
    assert item.code == "data" and item.takes == ["theirs"]
    assert item.field_label == "Annotation"

    # Everyone holding it sees the flag as data: the quality view lists it.
    phone.sync_svc.sync()
    from civex.domain import quality
    from civex.domain.query import RecordQuery

    for ctx in (authority, phone):
        found, total = ctx.quality_svc.records_with(RecordQuery(), quality.BREAKS_RULE)
        assert total == 1 and found[0].record_id == str(made.id)
    assert not [c for c in phone.sync_svc.conflicts() if c.kind == "waiting"]

    # An edit to something else does not clear it: the value still breaks.
    laptop.record_svc.update(str(made.id), {"annotation": "M (odd)", "note": "b"})
    laptop.commit()
    laptop.sync_svc.sync()
    assert laptop.sync_svc.record_sync(made.id).state == "unfit"

    # Fixing the value does, by itself.
    laptop.record_svc.update(str(made.id), {"annotation": "M", "note": "b"})
    laptop.commit()
    laptop.sync_svc.sync()
    assert [c for c in laptop.sync_svc.conflicts() if c.kind == "unfit"] == []
    assert laptop.sync_svc.record_sync(made.id).state == "synced"


def test_a_value_of_the_wrong_kind_is_still_refused_whatever_its_rule(
    project, monkeypatch
):
    """Only a well-typed value can break a rule: a list or a number in a text
    field with choices, a list in an enum, a malformed date are refused, on the
    bulk path and one at a time alike. A well-typed one that breaks the rule is
    flagged."""
    w = Rules(project)
    wrong = [
        w.make(kind=["a"]),
        w.make(kind=123),
        w.make(kind={"a": 1}),
        w.make(tag=["x"]),
        w.make(seen="2020-13"),
    ]
    flagged = [w.make(kind="zzz"), w.make(tag="q"), w.make(seen="2020")]
    answers, calls = _compare(project, w.structure, [wrong + flagged], monkeypatch)
    assert answers == [["rejected"] * 5 + ["applied"] * 3]
    assert calls == [3]  # the flagged ones go in with the run


def test_a_flagged_record_in_an_action_is_taken_with_the_action(project):
    """A batched action (entries sharing an op) goes through `_settle_action`:
    a flagged part does not fail the whole."""
    import uuid

    w = Rules(project)
    op = uuid.uuid4()
    parts = [w.make(), w.make(site=None), w.make(depth=500.0)]
    for e in parts:
        e.op = str(op)
    answers, _ = _compare(project, w.structure, [parts])
    assert answers == [["applied"] * 3]
    single = project("single")
    send(single, w.structure)
    acted = []
    real = single.authority_svc._settle_action
    single.authority_svc._settle_action = lambda *a: acted.append(1) or real(*a)
    got, _ = send(single, parts)
    assert acted == [1]
    assert [len(flags(a)) for a in got] == [0, 1, 1]


def test_a_child_is_judged_by_its_own_required_fields(project):
    laptop = project("laptop")
    laptop.schema_svc.create("enc")
    laptop.schema_svc.add_field("enc", "site", "string", required=True)
    laptop.schema_svc.create("rec", parent="enc")
    laptop.schema_svc.add_field("rec", "label", "string", required=True)
    laptop.collection_svc.create("mine")
    laptop.commit()
    b = Batch.__new__(Batch)
    b.laptop = laptop
    structure = b.take()
    parent = laptop.record_svc.add("mine", "enc", {"site": "s"})
    kid = laptop.record_svc.add(
        "mine", "rec", {"label": "l"}, parent_record_id=str(parent.id)
    )
    laptop.commit()
    entries = {e.entity_id: e for e in b.take() if e.entity_type == "record"}
    label = next(str(f.id) for f in laptop.schema_svc.get("rec").fields)
    blank = entries[kid.id]
    blank.new_data["data"].pop(label)
    fast, slow = two_authorities(project)
    for a in (fast, slow):
        send(a, structure)
        send(a, [entries[parent.id]])
    got = [send(a, [blank])[0] for a in (fast, slow)]
    assert got[0] == got[1]
    # flagged for the child's own field only, never for its parent's `site`
    assert flags(got[0][0]) == [("unfit", f"data.{label}", "data")]


def test_a_restored_record_is_judged_in_full(project):
    w = Rules(project)
    authority = project("authority")
    send(authority, w.structure)
    [made] = [w.add("mine", site="a", depth=1.0, kind="a")]
    send(authority, [made])
    _tighten(authority, field_name="kind", required=True)
    w.laptop.record_svc.update(str(made.entity_id), {"site": "a", "depth": 1.0})
    w.laptop.commit()  # (the laptop's `kind` is optional: this empties it)
    [upd] = [e for e in w.take() if e.entity_type == "record"]
    assert flags(send(authority, [upd])[0][0])  # (emptied a required field)
    w.laptop.record_svc.delete(str(made.entity_id), force=True)
    w.laptop.commit()
    [gone] = [e for e in w.take() if e.entity_type == "record"]
    send(authority, [gone])
    w.laptop.history_svc.restore_all()
    w.laptop.commit()
    [back] = [e for e in w.take() if e.entity_type == "record"]
    answers, _ = send(authority, [back])
    assert back.action == "restore"
    assert flags(answers[0]) == [("unfit", f"data.{w.ids['kind']}", "data")]


def test_a_flag_clears_when_fixed_deleted_or_relaxed_elsewhere(laptop_and_phone):
    laptop, phone = laptop_and_phone
    made = [
        laptop.record_svc.add("survey", "call", {"annotation": f"odd {n}"})
        for n in range(3)
    ]
    laptop.commit()  # (unsent: the rule comes first)
    phone.schema_svc.update_field(
        "call", "annotation", restrictions={"choices": ["Y", "M", "N"]}
    )
    phone.commit()
    phone.sync_svc.sync()
    laptop.sync_svc.sync()  # pulls the rule, sends the records: all flagged

    def open_():
        return {c.entity_id for c in laptop.sync_svc.conflicts() if c.kind == "unfit"}

    ids = {m.id for m in made}
    assert open_() == ids
    fixed, deleted, relaxed = (m.id for m in made)

    # Fixed elsewhere: the phone corrects one; the laptop pulls and is clear.
    phone.sync_svc.sync()
    phone.record_svc.update(str(fixed), {"annotation": "Y"})
    phone.record_svc.delete(str(deleted), force=True)
    phone.commit()
    phone.sync_svc.sync()
    laptop.sync_svc.sync()
    assert open_() == {relaxed}
    assert laptop.sync_svc.record_sync(fixed).state == "synced"

    # The rule relaxed elsewhere clears the one that is left.
    phone.schema_svc.update_field("call", "annotation", restrictions={})
    phone.commit()
    phone.sync_svc.sync()
    laptop.sync_svc.sync()
    assert open_() == set()


def test_a_copy_with_something_unsent_does_not_clear_a_flag_on_its_own_say(
    laptop_and_phone, monkeypatch
):
    laptop, phone = laptop_and_phone
    laptop.record_svc.add("survey", "call", {"annotation": "odd"})
    laptop.commit()
    phone.schema_svc.update_field(
        "call", "annotation", restrictions={"choices": ["Y", "M", "N"]}
    )
    phone.commit()
    phone.sync_svc.sync()
    laptop.sync_svc.sync()
    [item] = [c for c in laptop.sync_svc.conflicts() if c.kind == "unfit"]
    # The laptop loosens the rule locally (its own, unsent schema) and fixes
    # nothing; the push is held back, so the copy is not level.
    laptop.schema_svc.update_field("call", "annotation", restrictions={})
    laptop.commit()
    monkeypatch.setattr(sync_service.SyncService, "_push", lambda *a, **k: 0)
    laptop.sync_svc.sync()
    assert [c.id for c in laptop.sync_svc.conflicts() if c.kind == "unfit"] == [item.id]
    monkeypatch.undo()
    laptop.sync_svc.sync()  # sent: the authority judges, and its rule stands
    assert [c.id for c in laptop.sync_svc.conflicts() if c.kind == "unfit"] == []


class Limited(World):
    """The limited-caller world with a schema that has rules."""

    def __init__(self, project) -> None:
        super().__init__(project)
        laptop = self.laptop
        laptop.schema_svc.create("rated")
        laptop.schema_svc.add_field("rated", "score", "float", restrictions={"max": 10})
        laptop.schema_svc.add_field("rated", "who", "string", required=True)
        laptop.commit()
        self.structure += self.take()
        self.ids = {f.name: str(f.id) for f in laptop.schema_svc.get("rated").fields}

    def rated(self, dataset, who, score) -> SyncEntry:
        entry = self.add(dataset, "rated", {"who": "w", "score": 1.0})
        data = entry.new_data["data"]
        data[self.ids["score"]] = score
        if who is None:
            data.pop(self.ids["who"])
        return entry


def test_a_limited_caller_is_flagged_as_in_bulk_as_one_at_a_time(project, monkeypatch):
    w = Limited(project)
    batch = [
        w.rated("mine", "a", 5.0),
        w.rated("mine", None, 50.0),
        w.rated("taxa", None, 5.0),
    ]
    out, calls = compare(w, [], [batch], monkeypatch)
    assert [r[1] for r in out[0]] == ["applied"] * 3
    assert [len(flags((0, 0, 0, r[3]))) for r in out[0]] == [0, 2, 1]
    assert max(calls) >= 3


def test_hidden_and_missing_records_answer_alike_and_the_view_honours_read_scope(
    project,
):
    from civex.domain import quality
    from civex.domain.query import RecordQuery

    w = Limited(project)
    seen = w.rated("mine", None, 50.0)
    held = [w.rated(d, None, 50.0) for d in ("secret", "theirs")]
    fast, slow = w.pair()
    for a in (fast, slow):
        send(a, [seen, *held], name="seeder")  # (held, and flagged, already)
    # The same record sent again by the limited caller, and a record that is
    # not there, with values that break rules: a held one the caller cannot
    # read is answered as the absent one, and nothing is flagged for it.
    again = [dataclasses.replace(e, id=uuid.uuid4()) for e in held]
    missing = []
    for e in held:
        new = uuid.uuid4()
        missing.append(
            dataclasses.replace(
                e,
                id=uuid.uuid4(),
                entity_id=new,
                new_data={**e.new_data, "id": str(new)},
            )
        )
    for bulk, authority in ((True, fast), (False, slow)):
        ctx = w.limited(authority, bulk)
        try:
            got, _ = push(ctx, again + missing)
            for x, y in zip(got[:2], got[2:]):
                assert x[1:4] == y[1:4]  # status, words, items
                assert not flags(x) and not flags(y)
            for issue in (quality.BLANK, quality.BREAKS_RULE):
                found, _total = ctx.quality_svc.records_with(RecordQuery(), issue)
                assert {f.record_id for f in found} <= {str(seen.entity_id)}
                if issue == quality.BLANK:
                    assert found  # (the one it reads is there)
        finally:
            ctx.close()


def test_datetime_and_date_wrong_kinds_are_refused_and_an_unrestricted_one_is_not(
    project, monkeypatch
):
    w = Rules(project)
    wrong = [
        w.make(when=123),
        w.make(when="2020-13-01T00:00"),
        w.make(when=["x"]),
        w.make(when=2020),
        w.make(seen=123),
        w.make(seen=["x"]),
    ]
    fine = [
        w.make(when="2021-01-01T00:00:00"),
        w.make(when="1999-01-01T00:00:00"),  # below its minimum: flagged
        w.make(note=123),  # no restrictions: a local write takes it, so does this
    ]
    answers, calls = _compare(project, w.structure, [wrong + fine], monkeypatch)
    assert answers == [["rejected"] * 6 + ["applied"] * 3]
    assert calls == [3]


def test_a_value_saved_locally_under_no_rule_is_accepted_on_push(project):
    w = Rules(project)
    made = w.add("mine", site="s", depth=1.0, kind="a", note=123)  # (a local add)
    answers, _ = _compare(project, w.structure, [[made]])
    assert answers == [["applied"]]


def _open_flags(ctx):
    return [c for c in ctx.sync_svc.conflicts() if c.kind == "unfit"]


def _flagged_laptop(laptop, phone):
    made = laptop.record_svc.add("survey", "call", {"annotation": "odd"})
    laptop.commit()
    phone.schema_svc.update_field(
        "call", "annotation", restrictions={"choices": ["Y", "M", "N"]}
    )
    phone.commit()
    phone.sync_svc.sync()
    laptop.sync_svc.sync()
    assert [c.entity_id for c in _open_flags(laptop)] == [made.id]
    return made


def test_a_later_pass_judges_flags_a_pass_that_was_not_level_left(
    laptop_and_phone, monkeypatch
):
    """Nothing is carried between passes: the rule is relaxed elsewhere, a pass
    that cannot be level (a push held back) keeps the flag, and the next pass
    knowing nothing of the first clears it."""
    laptop, phone = laptop_and_phone
    made = _flagged_laptop(laptop, phone)
    phone.schema_svc.update_field("call", "annotation", restrictions={})
    phone.commit()
    phone.sync_svc.sync()
    laptop.record_svc.add("survey", "call", {"annotation": "Y"})
    laptop.commit()
    with monkeypatch.context() as m:
        m.setattr(sync_service.SyncService, "_push", lambda *a, **k: 0)
        laptop.sync_svc.sync()  # pulls the relaxed rule, sends nothing
        assert [c.entity_id for c in _open_flags(laptop)] == [made.id]
    assert (
        laptop.sync_svc._at_head is True
    )  # (it was level at the head; the flag was kept for the push)
    laptop.sync_svc._svc._at_head = False  # (a new pass starts knowing nothing)
    laptop.sync_svc.sync()
    assert _open_flags(laptop) == []


def test_a_refused_change_or_lost_read_or_unjudgeable_record_keeps_its_flag(
    laptop_and_phone, monkeypatch
):
    laptop, phone = laptop_and_phone
    made = _flagged_laptop(laptop, phone)
    phone.schema_svc.update_field("call", "annotation", restrictions={})
    phone.commit()
    phone.sync_svc.sync()
    svc = laptop.sync_svc._svc
    with monkeypatch.context() as m:  # (the laptop learns the relaxed rule only)
        m.setattr(sync_service.SyncService, "_push", lambda *a, **k: 0)
        laptop.record_svc.add("survey", "call", {"annotation": "Y"})
        laptop.commit()
        laptop.sync_svc.sync()
    assert [c.entity_id for c in _open_flags(laptop)] == [made.id]
    laptop.sync_svc._repo.mark_all_synced()  # (nothing of its own is unsent)
    laptop.commit()

    def level():
        svc._at_head = svc._flags_stale = True
        svc._settle_flags()  # never raises
        return [c.entity_id for c in _open_flags(laptop)]

    # A change of its own the authority refused: the fix may not have gone in.
    laptop.sync_svc._repo.add_conflict(
        kind="rejected",
        entity_type="record",
        entity_id=made.id,
        field=None,
        yours=None,
        theirs=None,
        op_id=None,
        device_name=None,
        message="no",
    )
    laptop.commit()
    laptop.sync_svc._repo.resolve_conflicts([], "x")
    assert level() == [made.id]
    for c in laptop.sync_svc.conflicts():
        if c.kind == "rejected":
            laptop.sync_svc._repo.resolve_conflicts([c.id], "theirs")
    laptop.commit()

    # A collection it can no longer read is not judged.
    survey = str(laptop.collection_svc.get("survey").id)
    laptop.sync_svc._repo.set_readable({"00000000-0000-4000-8000-000000000000"})
    assert level() == [made.id]
    laptop.sync_svc._repo.set_readable({survey})

    # A record that cannot be judged (a file or geo break, a stored wrong kind)
    # leaves the flag, and the sync is not failed by it.
    def cannot(*a, **k):
        raise sync_service.ValidationError("a file that is not allowed")

    with monkeypatch.context() as m:
        m.setattr(type(svc._records), "rule_findings", cannot)
        assert level() == [made.id]

    # Judged on its own once level, with the rule gone: cleared.
    assert level() == []


def test_re_copying_drops_a_purged_record_and_its_flag(laptop_and_phone, authority):
    from datetime import datetime, timedelta, timezone

    laptop, phone = laptop_and_phone
    made = _flagged_laptop(laptop, phone)
    phone.sync_svc.sync()
    phone.record_svc.delete(str(made.id), force=True)
    phone.record_svc.purge(str(made.id))
    phone.commit()
    phone.sync_svc.sync()
    authority.audit_svc.prune(datetime.now(timezone.utc) + timedelta(days=1), False)
    authority.commit()
    assert authority.sync_repo.meta().feed_floor > laptop.sync_repo.meta().cursor
    laptop.sync_svc.sync()  # copies again
    assert laptop.sync_repo.snapshot("record", made.id) is None
    assert _open_flags(laptop) == []


def _level(laptop):
    svc = laptop.sync_svc._svc  # (the service itself, not its wrapper)
    svc._at_head, svc._flags_stale = True, True
    svc._settle_flags()
    return [c.entity_id for c in _open_flags(laptop)]


def _relaxed_laptop(laptop, phone, monkeypatch):
    """A flagged record, the rule relaxed and known here, nothing unsent."""
    made = _flagged_laptop(laptop, phone)
    phone.schema_svc.update_field("call", "annotation", restrictions={})
    phone.commit()
    phone.sync_svc.sync()
    with monkeypatch.context() as m:
        m.setattr(sync_service.SyncService, "_push", lambda *a, **k: 0)
        laptop.record_svc.add("survey", "call", {"annotation": "Y"})
        laptop.commit()
        laptop.sync_svc.sync()
    laptop.sync_svc._repo.mark_all_synced()
    laptop.commit()
    return made


def _item(laptop, kind, entity_type, entity_id):
    laptop.sync_svc._repo.add_conflict(
        kind=kind,
        entity_type=entity_type,
        entity_id=entity_id,
        field=None,
        yours=None,
        theirs=None,
        op_id=None,
        device_name=None,
        message="x",
    )
    laptop.commit()


def test_a_copy_with_structure_still_waiting_is_not_level(
    laptop_and_phone, monkeypatch
):
    laptop, phone = laptop_and_phone
    made = _relaxed_laptop(laptop, phone, monkeypatch)
    schema = laptop.schema_svc.get("call").id
    _item(laptop, "waiting", "schema", schema)  # a server change not in yet
    assert _level(laptop) == [made.id]
    for c in laptop.sync_svc.conflicts():
        if c.kind == "waiting":
            laptop.sync_svc._repo.resolve_conflicts([c.id], "theirs")
    # A change of its own the server refused is parked: this matches the server's.
    _item(laptop, "rejected", "field", schema)
    assert _level(laptop) == []


def test_more_than_a_thousand_flags_are_judged_in_chunks_and_a_quiet_pass_costs_nothing(
    laptop_and_phone, monkeypatch
):
    laptop, phone = laptop_and_phone
    made = _relaxed_laptop(laptop, phone, monkeypatch)
    for _ in range(1100):  # (records the authority no longer holds)
        _item(laptop, "unfit", "record", uuid.uuid4())
    repo = laptop.sync_svc._repo
    assert len(repo.find_open_conflicts(kind="unfit")) == 1101
    assert _level(laptop) == []
    assert (
        repo.find_open_conflicts(kind="unfit") == []
    )  # all settled: fixed, and the 1100 gone
    # Nothing came in, was answered or was copied since: nothing is read.
    _item(laptop, "unfit", "record", made.id)
    svc = laptop.sync_svc._svc
    svc._at_head = True
    with monkeypatch.context() as m:
        m.setattr(
            type(svc._repo),
            "record_snapshots",
            lambda *a, **k: (_ for _ in ()).throw(AssertionError("read")),
        )
        svc._settle_flags()
    assert [c.entity_id for c in _open_flags(laptop)] == [made.id]


def test_re_copying_keeps_a_flagged_record_with_an_unsent_edit(
    laptop_and_phone, authority, monkeypatch
):
    from datetime import datetime, timedelta, timezone

    laptop, phone = laptop_and_phone
    made = _flagged_laptop(laptop, phone)
    phone.sync_svc.sync()
    phone.record_svc.delete(str(made.id), force=True)
    phone.record_svc.purge(str(made.id))
    phone.commit()
    phone.sync_svc.sync()
    authority.audit_svc.prune(datetime.now(timezone.utc) + timedelta(days=1), False)
    authority.commit()
    laptop.record_svc.update(str(made.id), {"annotation": "Y"})  # unsent
    laptop.commit()
    with monkeypatch.context() as m:
        m.setattr(sync_service.SyncService, "_push", lambda *a, **k: 0)
        laptop.sync_svc.sync()  # copies again
    assert laptop.sync_repo.snapshot("record", made.id) is not None
    assert [c.entity_id for c in _open_flags(laptop)] == [made.id]


def test_a_malformed_date_on_a_restricted_field_is_refused_locally_too(project):
    w = Rules(project)
    for field, value in (
        ("seen", "2020-13"),
        ("seen", 123),
        ("when", "2020-13-01T00:00"),
        ("when", ["x"]),
    ):
        with pytest.raises(sync_service.ValidationError):
            w.laptop.record_svc.add("mine", "encounter", {"site": "s", field: value})
    w.laptop.record_svc.add("mine", "encounter", {"site": "s", "note": 123})  # free


def test_a_move_beside_another_record_with_its_unique_value_is_refused(project):
    """The value is not what changed: what it is beside is."""
    authority = project("authority")
    laptop, phone = (device(project, authority, name) for name in ("laptop", "phone"))
    connect(laptop)
    laptop.schema_svc.create("encounter")
    laptop.schema_svc.add_field("encounter", "site", "string")
    laptop.schema_svc.set_unique_keys("encounter", [["site"]])
    for name in ("one", "two"):
        laptop.collection_svc.create(name)
    record = laptop.record_svc.add("one", "encounter", {"site": "a"})
    laptop.commit()
    laptop.sync_svc.sync()
    connect(phone)
    phone.record_svc.move("two", ids=[str(record.id)])
    phone.commit()
    authority.record_svc.add("two", "encounter", {"site": "a"})
    authority.commit()
    phone.sync_svc.sync()
    held = authority.record_svc.get(str(record.id))
    assert held.dataset_id == authority.collection_svc.get("one").id
    (item,) = phone.sync_svc.conflicts()
    assert item.kind == "rejected" and "unique" in item.message


def test_an_edit_taking_another_records_unique_value_is_refused(project):
    """A unique key is not a data rule: an edit that would give a record the
    values another live record holds is refused, as a new one is; one keeping
    its own values is not."""
    w = Rules(project)
    authority = project("authority")
    send(authority, w.structure)
    a, b = (w.add("mine", site=n) for n in "ab")
    send(authority, [a, b])
    # (the key is the authority's: the laptop does not know of it)
    authority.schema_svc.set_unique_keys("encounter", [["site"]])
    authority.commit()

    w.laptop.record_svc.update(str(b.entity_id), {"site": "a"})
    w.laptop.commit()
    [takes] = [e for e in w.take() if e.entity_type == "record"]
    w.laptop.record_svc.update(str(a.entity_id), {"site": "a", "note": "n"})
    w.laptop.commit()
    [keeps] = [e for e in w.take() if e.entity_type == "record"]
    answers, _ = send(authority, [takes, keeps])
    assert [r[1] for r in answers] == ["rejected", "applied"]
    assert authority.record_svc.get(str(b.entity_id)).data["site"] == "b"
