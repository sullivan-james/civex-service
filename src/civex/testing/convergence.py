"""Devices end up agreeing whatever the order (the convergence scenario).

Devices edit, add, delete, restore, purge, move and rename at random, change a
field's unit, and make a scratch collection that a record moves out of before
it is purged; they sync at random through a network that drops replies, while
the authority now and then thins its history or changes the unit itself. A
fourth device works offline and syncs only at the end; a fifth may read one
collection only. Afterwards every copy must equal the authority (the fifth,
what it may read of it). `scenario` returns what differs (nothing is a pass);
a failing seed replays it."""

from __future__ import annotations

import dataclasses
import itertools
import random
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from functools import partial
from typing import Any

from civex.context import build_context
from civex.domain import permissions as p
from civex.domain.exceptions import CivexError, ValidationError
from civex.domain.permissions import Permissions
from civex.domain.sync import SyncError

from civex.testing.versions import versions_wrong
from civex.testing.peers import connect, device, flaky, snapshots

UNITS = ("m", "cm", "mm")


def populate(ctx):
    ctx.schema_svc.create("encounter")
    ctx.schema_svc.add_field("encounter", "site", "string")
    ctx.schema_svc.add_field("encounter", "depth", "float")
    ctx.schema_svc.add_field("encounter", "len", "float", restrictions={"unit": "m"})
    ctx.collection_svc.create("study")
    ctx.collection_svc.create("extra")
    for n in range(4):
        ctx.record_svc.add("study", "encounter", {"site": f"s{n}", "depth": float(n)})
    ctx.commit()


def _collections(ctx) -> list[str]:
    return sorted(c.name for c in ctx.collection_svc.list_all(with_count=False))


def _rows(ctx, deleted: bool, collection: str | None = None) -> list[dict]:
    """The records here, live or deleted, in `collection` if named."""
    within = None
    if collection is not None:
        try:
            within = str(ctx.collection_svc.get(collection).id)
        except CivexError:
            return []
    return [
        r
        for r in ctx.sync_repo.snapshots_page("record", None, 1000)
        if bool(r["deleted_at"]) == deleted and within in (None, r["dataset_id"])
    ]


def _unit_fields(ctx) -> list:
    try:
        fields = ctx.schema_svc.get("encounter").fields
    except CivexError:
        return []
    return [f for f in fields if (f.restrictions or {}).get("unit")]


def edit_records(ctx, rng: random.Random, step: int, collection: str | None) -> None:
    """One random change to the records here (in `collection`, if named):
    edit, add (with a value for a field with a unit), delete, restore, purge."""
    choice = rng.choice(["edit", "edit", "add", "delete", "restore", "purge"])
    if choice == "edit" and (rows := _rows(ctx, False, collection)):
        record = ctx.record_svc.get(rng.choice(rows)["id"])
        values = dict(record.data)
        if fields := ctx.schema_svc.get_by_id(record.schema_id).fields:
            f = rng.choice(fields)
            values[f.name] = float(step) if f.dtype == "float" else f"v{step}"
        ctx.record_svc.update(str(record.id), values)
    elif choice == "add":
        where = collection or rng.choice(_collections(ctx) or ["study"])
        data: dict[str, Any] = {}
        if fields := _unit_fields(ctx):
            data[rng.choice(fields).name] = float(step)
        ctx.record_svc.add(where, "encounter", data)
    elif choice == "delete" and (rows := _rows(ctx, False, collection)):
        ctx.record_svc.delete(rng.choice(rows)["id"])
    elif choice == "restore" and (rows := _rows(ctx, True, collection)):
        ctx.record_svc.restore(rng.choice(rows)["id"])
    elif choice == "purge" and (rows := _rows(ctx, True, collection)):
        ctx.record_svc.purge(rng.choice(rows)["id"])


def change_unit(ctx, rng: random.Random) -> None:
    """Change the unit of a field that has one, while other devices may hold
    values entered in the old one. The unit lock refuses where this copy holds
    a value for it: then add a new field in that unit, as its message says,
    under the first name free here, so copies that don't know of each other's
    often give theirs the same one."""
    if fields := _unit_fields(ctx):
        f = rng.choice(fields)
        unit = rng.choice([u for u in UNITS if u != f.restrictions["unit"]])
        try:
            ctx.schema_svc.update_field(
                "encounter", f.name, restrictions={"unit": unit}
            )
        except ValidationError:
            ctx._session.rollback()
            taken = {f.name for f in ctx.schema_svc.get("encounter").fields}
            name = next(n for i in itertools.count() if (n := f"len{i}") not in taken)
            ctx.schema_svc.add_field(
                "encounter", name, "float", restrictions={"unit": unit}
            )


def move(ctx, rng: random.Random) -> None:
    """A live record (with what is beneath it) to another live collection."""
    if rows := _rows(ctx, False):
        row = rng.choice(rows)
        live = ctx.collection_svc.list_all(with_count=False)
        if names := sorted(c.name for c in live if str(c.id) != row["dataset_id"]):
            ctx.record_svc.move(rng.choice(names), ids=[row["id"]])


def scratch(ctx, step: int) -> None:
    """Make a scratch collection with a record that then moves to `study`; or,
    once there is one, delete it and purge it for good (the record that left
    it must live on)."""
    if made := [n for n in _collections(ctx) if n.startswith("scratch")]:
        ctx.collection_svc.delete(made[0])
        ctx.commit()
        ctx.collection_svc.purge(made[0])
        return
    ctx.collection_svc.create(f"scratch{step}")
    record = ctx.record_svc.add(f"scratch{step}", "encounter", {"site": f"k{step}"})
    ctx.commit()
    ctx.record_svc.move("study", ids=[str(record.id)])


def act_roughly(ctx, rng: random.Random, step: int) -> None:
    """`act`, with whole collections made, deleted, restored and deleted for
    good while others move records in and out of them (`study` stays: a device
    may read nothing else)."""
    if rng.random() > 0.25:
        return act(ctx, rng, step)
    try:
        gone = sorted(c.name for c in ctx.collection_svc.list_deleted())
        live = [n for n in _collections(ctx) if n != "study"]
        what = rng.choice(["make", "delete", "delete", "restore", "purge"])
        if what == "make":
            ctx.collection_svc.create(f"made{step}")
        elif what == "delete" and live:
            ctx.collection_svc.delete(rng.choice(live))
        elif what == "restore" and gone:
            ctx.collection_svc.restore(rng.choice(gone))
        elif what == "purge" and gone:
            ctx.collection_svc.purge(rng.choice(gone))
        ctx.commit()
    except CivexError:
        ctx._session.rollback()  # a thing a person couldn't do right now


def act(ctx, rng: random.Random, step: int) -> None:
    """One random thing a person might do on this device."""
    choice = rng.choice(["records", "records", "records", "move", "rename", "unit"])
    try:
        if rng.random() < 0.06:
            scratch(ctx, step)
        elif choice == "records":
            edit_records(ctx, rng, step, None)
        elif choice == "move":
            move(ctx, rng)
        elif choice == "unit":
            change_unit(ctx, rng)
        elif choice == "rename":
            names = [f.name for f in ctx.schema_svc.get("encounter").fields]
            old = rng.choice(names)
            ctx.schema_svc.update_field(
                "encounter", old, new_name=f"{old.rstrip('0123456789')}{step}"
            )
        ctx.commit()
    except CivexError:
        ctx._session.rollback()  # a thing a person couldn't do right now


def act_in_study(ctx, rng: random.Random, step: int) -> None:
    """What a person who may only read and change `study`'s records does."""
    try:
        edit_records(ctx, rng, step, "study")
        ctx.commit()
    except CivexError:
        ctx._session.rollback()


def thin(authority) -> None:
    """The authority drops the values of every change made until now, as
    retention does once they are `values_days` old."""
    days = authority.config.retention.values_days or 365
    now = datetime.now(timezone.utc) + timedelta(days=days)
    for _ in authority.retention_svc.thin_values(now=now):
        authority.commit()
    authority.commit()


def limited_to(authority, collection_id):
    """A context on the authority's project for a person who may read and
    change records in one collection only: what a host builds for their
    device's requests."""
    perms = Permissions.of(
        p.READ,
        p.WRITE_RECORDS,
        p.NOTES,
        p.DELETE,
        collections=[collection_id],
        read_collections=[collection_id],
    )
    return build_context(dataclasses.replace(authority.project, permissions=perms))


class Intended:
    """What people meant, whatever sync did with it: every value they gave a
    record (and that they made it, and where they put it), less those somebody
    who saw them replaced or deleted for good. Nothing here knows how sync
    works, so a write lost everywhere shows, though the copies all agree."""

    def __init__(self) -> None:
        # (record, what of it) -> the values given and not replaced since
        self._stand: dict[tuple[str, str], list[Any]] = {}
        # (record, what of it) -> who wrote which value over which
        self._wrote: dict[tuple[str, str], list[tuple[str, Any, Any]]] = {}

    @staticmethod
    def _records(ctx) -> dict[str, dict[str, Any]]:
        return {
            r["id"]: {**(r["data"] or {}), "@made": True, "@in": r["dataset_id"]}
            for r in ctx.sync_repo.snapshots_page("record", None, 1000)
        }

    def watch(self, ctx, do: Callable[[], None]) -> None:
        """Do one thing on a device, and note what it wrote over what."""
        before = self._records(ctx)
        do()
        after = self._records(ctx)
        for rid in before.keys() | after.keys():
            was, now = before.get(rid, {}), after.get(rid, {})
            for what in was.keys() | now.keys():
                if was.get(what) == now.get(what):
                    continue
                self._wrote.setdefault((rid, what), []).append(
                    (ctx.config.project_root.name, was.get(what), now.get(what))
                )
                stand = self._stand.setdefault((rid, what), [])
                for value in (was.get(what), now.get(what)):
                    if value in stand:
                        stand.remove(value)
                if now.get(what) is not None:
                    stand.append(now[what])

    def _there_and_back(self, key: tuple[str, str], value: Any, held: Any) -> bool:
        """One device changed `value` to `held` and back (or the reverse) while
        another made one of the two changes. An edit goes in where the value is
        still, or again, the one it started from (`domain/merge.py`), so either
        may be what stays, and nobody is told. Narrow on purpose: the same two
        values, one device having written both."""
        wrote = self._wrote.get(key, [])
        there = {who for who, was, now in wrote if (was, now) == (value, held)}
        back = {who for who, was, now in wrote if (was, now) == (held, value)}
        if there & back and len(there | back) > 1:
            return True
        # Or another left it and somebody brought it back, neither being the
        # writes that took one device from `value` to `held`.
        for one in {who for who, _, _ in wrote}:
            rest, at = list(wrote), value
            for w in [w for w in wrote if w[0] == one]:
                if w[1] == at and at != held:
                    rest.remove(w)
                    at = w[2]
            if (
                at == held
                and any(was == value for _, was, _ in rest)
                and any(now == value for _, _, now in rest)
            ):
                return True
        # Or one device brought it and left it again, another brought it too,
        # and what the first left it for was replaced in turn, by anyone.
        brought = {who for who, _, now in wrote if now == value}
        left = {now for who, was, now in wrote if was == value and who in brought}
        while more := {now for _, was, now in wrote if was in left} - left:
            left |= more
        return len(brought) > 1 and held in left

    def _thought_better(self, key: tuple[str, str], value: Any) -> bool:
        """Whoever wrote it wrote another value over what they found there
        later: where it was refused, the item to review is about the later one."""
        wrote = self._wrote.get(key, [])
        last = {who: now for who, _, now in wrote}
        return all(last[who] != value for who, _, now in wrote if now == value)

    def lost(self, authority, devices) -> list[str]:
        """The writes that stand but are neither on the authority nor in what a
        device tells its person."""
        held = self._records(authority)
        told: dict[str, list[Any]] = {}
        for ctx in devices:
            for c in ctx.sync_svc.conflicts(status=None):
                yours = c.yours if isinstance(c.yours, dict) else {}
                told.setdefault(str(c.entity_id), []).extend(
                    [c.yours, *(yours.get("data") or {}).values()]
                )
        return [
            f"lost: {what[:8]} of record {rid[:8]} was {value!r}, "
            f"the authority has {held.get(rid, {}).get(what)!r}"
            for (rid, what), stand in self._stand.items()
            for value in stand
            if held.get(rid, {}).get(what) != value
            and (rid not in told if what[0] == "@" else value not in told.get(rid, []))
            and not (rid in told and self._thought_better((rid, what), value))
            and not self._there_and_back(
                (rid, what), value, held.get(rid, {}).get(what)
            )
        ]


def open_items(ctx) -> set[str]:
    """The ids of what a device says differs from the authority, and nothing
    else may: a refused change to a record, or a thing the authority does not
    have at all (any other refused change is parked: the device holds what the
    authority does), and what waits to go in."""
    return {
        str(c.entity_id)
        for c in ctx.sync_svc.conflicts()
        if c.status == "open"
        and (c.kind == "waiting" or (c.kind == "rejected" and c.theirs is None))
    }


def badly_said(ctx) -> list[str]:
    """What a device tells a person in the database's words, not theirs."""
    return [
        f"{ctx.config.project_root.name} says: {c.message}"
        for c in ctx.sync_svc.conflicts()
        if "constraint" in (c.message or "").lower()
    ]


def differences(
    expected: dict, actual: dict, kept: frozenset[str] | set[str] = frozenset()
) -> list[str]:
    """What differs between two projects, thing by thing and value by value.
    Things in `kept` (see `open_items`) are left out."""
    out: list[str] = []
    for kind in expected:
        want = {x["id"]: x for x in expected[kind] if x["id"] not in kept}
        have = {x["id"]: x for x in actual[kind] if x["id"] not in kept}
        for missing in sorted(set(want) - set(have)):
            out.append(f"{kind} {missing[:8]} is missing")
        for extra in sorted(set(have) - set(want)):
            out.append(f"{kind} {extra[:8]} should not exist")
        for key in sorted(set(want) & set(have)):
            if want[key] != have[key]:
                keys = [k for k in want[key] if want[key][k] != have[key].get(k)]
                out.append(
                    f"{kind} {key[:8]}: "
                    + "; ".join(
                        f"{k}: authority={want[key][k]!r} device={have[key].get(k)!r}"
                        for k in keys
                    )
                )
    return out


def unexplained(against, ctx) -> list[str]:
    """What is wrong with a device's copy once all is quiet: a difference from
    the authority it does not say, a change still waiting to go in, or an item
    in words no person would use."""
    name = ctx.config.project_root.name
    kept = open_items(ctx)
    return (
        [
            f"{name} differs from the authority: {d}"
            for d in differences(snapshots(against), snapshots(ctx), kept)
        ]
        + [
            f"{name}: {c.entity_type} {str(c.entity_id)[:8]} still waits: {c.message}"
            for c in ctx.sync_svc.conflicts()
            if c.kind == "waiting"
        ]
        + badly_said(ctx)
    )


def quiesce(devices) -> None:
    for ctx in devices:
        flaky(ctx).clear()  # the network behaves from here
    for _ in range(4):
        moved = False
        for ctx in devices:
            report = ctx.sync_svc.sync()
            moved = moved or report.changed or report.conflicts > 0
        if not moved:
            return
    raise AssertionError("devices were still exchanging changes after four rounds")


def play(
    project,
    authority,
    rng: random.Random,
    populate: Callable[[Any], None],
    act: Callable[[Any, random.Random, int], None],
    steps: int,
    watch: Callable[[Any, Callable[[], None]], None] = lambda ctx, do: do(),
    busy: bool = False,
) -> list[tuple[Any, Any]]:
    """The run both scenarios share: three devices, a fourth that works
    offline and syncs only at the end and a fifth that may read `study` only,
    acting and syncing at random while the authority now and then thins its
    history or changes a unit. Returns each device with what it must end up
    equal to: the authority, or for the fifth what it may read of it. `watch`
    is given each thing done, to do it. `busy`: people go on working on a
    device while it syncs."""
    first = device(project, authority, "d1", flaky=True)
    populate(first)
    connect(first)
    devices = [first]
    for name in ("d2", "d3", "d4"):
        other = device(project, authority, name, flaky=True)
        connect(other)
        devices.append(other)
    lagging = devices.pop()
    quiesce([*devices, lagging])
    view = limited_to(authority, authority.collection_svc.get("study").id)
    limited = device(project, view, "d5", flaky=True)
    connect(limited)
    syncing = [*devices, limited]

    for step in range(steps):
        if rng.random() < 0.05:
            thin(authority)
        if rng.random() < 0.05:
            try:
                change_unit(authority, rng)
                authority.commit()
            except CivexError:
                authority._session.rollback()
        actor = rng.choice([*devices, lagging, limited])
        doing = act_in_study if actor is limited else act
        watch(actor, partial(doing, actor, rng, step))
        if rng.random() < 0.35:
            who = rng.choice(syncing)
            if rng.random() < 0.3:
                flaky(who).fail(
                    rng.choice(["push", "feed", "hello"]),
                    rng.choice(["refuse", "lose_reply"]),
                )
            if busy:
                does = act_in_study if who is limited else act

                def meanwhile(who=who, does=does, step=step) -> None:
                    if rng.random() < 0.2:
                        watch(who, partial(does, who, rng, step))

                flaky(who).meanwhile = meanwhile
            try:
                who.sync_svc.sync()
            except SyncError as e:
                if e.status == 500 or not e.retryable:
                    raise  # a fault, not the network: sync would stop here
                # the network dropped it; it will be retried
            finally:
                flaky(who).meanwhile = None

    quiesce([*syncing, lagging])
    view.commit()
    return [(d, authority) for d in (*devices, lagging)] + [(limited, view)]


def scenario(
    project, authority, seed, steps: int = 40, rough: bool = False
) -> list[str]:
    """Run the whole scenario against `authority` (any `AppContext`: a project
    in a folder, or one a host built its own way) and return every way a
    device's copy differs from it afterwards, and every write lost to all.
    `rough`: whole collections come and go, and people work as devices sync."""
    meant = Intended()
    played = play(
        project,
        authority,
        random.Random(f"rough-{seed}") if rough else random.Random(seed),
        populate,
        act_roughly if rough else act,
        steps,
        meant.watch,
        busy=rough,
    )
    problems = [p for ctx, against in played for p in unexplained(against, ctx)]
    problems += meant.lost(authority, [ctx for ctx, _ in played])
    problems += versions_wrong(authority)
    played[-1][1].close()
    return problems
