"""Two copies give the same name to different things before either has seen the
other's: a name is one thing's, so one of them gives way, and nothing that was
made is lost or stops a device syncing."""

from __future__ import annotations

import pytest

from civex.testing.convergence import differences, open_items, thin
from civex.testing.peers import snapshots


def _make(ctx, kind: str, name: str, mark: str) -> str:
    """A `kind` of thing called `name`; its description (or, for a view, its
    column) says which copy made it."""
    if kind == "schema":
        made = ctx.schema_svc.create(name, description=mark)
    elif kind == "dataset":
        made = ctx.collection_svc.create(name, description=mark)
    elif kind == "view":
        made = ctx.view_svc.create("encounter", name, columns=[mark])
    else:
        made = ctx.schema_svc.add_field("encounter", name, "string", description=mark)
    ctx.commit()
    return str(made.id)


def _names(ctx, kind: str, *ids: str) -> list[str]:
    held = {s["id"]: s for s in ctx.sync_repo.snapshots_page(kind, None, 1000)}
    return [held[i]["name"] for i in ids]


def _plain(ctx) -> None:
    """No item says it in the database's words."""
    for c in ctx.sync_svc.conflicts():
        assert "constraint" not in (c.message or "").lower(), c.message


KINDS = ["field", "schema", "dataset", "view"]
MARKS = {"view": ("site", "depth")}


@pytest.mark.parametrize("copies_again", [False, True])
@pytest.mark.parametrize("kind", KINDS)
def test_the_later_one_gives_way(pair, authority, kind, copies_again):
    """The phone, away, made one too. It meets the laptop's when it syncs: the
    phone's takes a free name, goes in under it, and every copy has both. A
    phone too far behind for the feed sends before it copies, so there its own
    is refused first, and goes in when it is sent again."""
    laptop, phone, _ = pair
    one, two = MARKS.get(kind, ("laptop", "phone"))
    first = _make(laptop, kind, "mass", one)
    laptop.sync_svc.sync()
    second = _make(phone, kind, "mass", two)
    if copies_again:
        thin(authority)
        authority.sync_repo._meta_row().feed_floor = authority.sync_repo.head_seq()
        authority.commit()
    phone.sync_svc.sync()
    refused = phone.sync_svc.conflicts()
    assert [c.kind for c in refused] == (["rejected"] if copies_again else [])
    _plain(phone)
    for item in refused:
        phone.sync_svc.resolve_conflict(item.id, "retry")
    for ctx in (phone, laptop, phone):
        ctx.sync_svc.sync()
        assert ctx.sync_svc.conflicts() == []
    for ctx in (authority, laptop, phone):
        assert _names(ctx, kind, first, second) == ["mass", "mass_2"]
    for ctx in (laptop, phone):
        assert differences(snapshots(authority), snapshots(ctx)) == []


@pytest.mark.parametrize("copies_again", [False, True])
@pytest.mark.parametrize("kind", KINDS)
def test_a_refused_one_is_kept_and_can_be_sent_again(
    pair, authority, monkeypatch, kind, copies_again
):
    """The laptop's gets there between the phone's pull and its push: the
    phone's is refused in plain words, and kept to be settled. Whatever comes
    after, the phone goes on syncing; sent again, it goes in."""
    laptop, phone, _ = pair
    one, two = MARKS.get(kind, ("laptop", "phone"))
    first = _make(laptop, kind, "mass", one)
    second = _make(phone, kind, "mass", two)
    wire = phone._holder["inner"]
    send = wire.push

    def after_the_laptop(entries):
        monkeypatch.setattr(wire, "push", send)
        laptop.sync_svc.sync()
        return send(entries)

    monkeypatch.setattr(wire, "push", after_the_laptop)
    phone.sync_svc.sync()
    [item] = phone.sync_svc.conflicts()
    assert item.kind == "rejected" and "'mass'" in item.message
    _plain(phone)
    if copies_again:
        authority.sync_repo._meta_row().feed_floor = authority.sync_repo.head_seq() + 1
        _make(laptop, "dataset", "more", "x")
        _make(laptop, "dataset", "evenmore", "x")
        laptop.sync_svc.sync()
    phone.sync_svc.sync()
    assert _names(phone, kind, first, second) == ["mass", "mass_2"]
    assert differences(snapshots(authority), snapshots(phone), open_items(phone)) == []
    phone.sync_svc.resolve_conflict(item.id, "retry")
    for ctx in (phone, laptop):
        ctx.sync_svc.sync()
        assert ctx.sync_svc.conflicts() == []
        assert _names(ctx, kind, first, second) == ["mass", "mass_2"]
        assert differences(snapshots(authority), snapshots(ctx)) == []


def test_a_rename_gives_way_too(pair, authority):
    laptop, phone, _ = pair
    first = _make(laptop, "field", "mass", "laptop")
    laptop.sync_svc.sync()
    [depth] = [f for f in phone.schema_svc.get("encounter").fields if f.name == "depth"]
    phone.schema_svc.update_field("encounter", "depth", new_name="mass")
    phone.commit()
    for ctx in (phone, laptop):
        ctx.sync_svc.sync()
        assert ctx.sync_svc.conflicts() == []
        assert _names(ctx, "field", first, str(depth.id)) == ["mass", "mass_2"]


def test_what_names_the_one_that_gave_way_still_means_it(pair, authority):
    """A formula on the phone reads the phone's field, not the laptop's that
    now has the name."""
    laptop, phone, _ = pair
    _make(laptop, "field", "mass", "laptop")
    laptop.sync_svc.sync()
    phone.schema_svc.add_field("encounter", "mass", "integer")
    phone.schema_svc.add_field(
        "encounter", "twice", "formula", restrictions={"expression": "mass * 2"}
    )
    phone.commit()
    for ctx in (phone, laptop, phone):
        ctx.sync_svc.sync()
        assert ctx.sync_svc.conflicts() == []
    for ctx in (authority, laptop, phone):
        fields = {f.name: f for f in ctx.schema_svc.get("encounter").fields}
        assert fields["mass"].dtype == "string"
        assert fields["mass_2"].dtype == "integer"
        assert fields["twice"].restrictions["expression"] == "mass_2 * 2"


def test_what_names_the_authoritys_one_keeps_naming_it(pair, authority):
    """The laptop's formula and record names read the laptop's field. The phone
    copies the project again while it has a field of its own by that name: the
    kind comes before its fields, and must not be taken for the phone's."""
    laptop, phone, _ = pair
    laptop.schema_svc.add_field("encounter", "mass", "integer")
    laptop.schema_svc.add_field(
        "encounter", "twice", "formula", restrictions={"expression": "mass * 2"}
    )
    laptop.schema_svc.update("encounter", display_template="{mass}")
    laptop.commit()
    laptop.sync_svc.sync()
    _make(phone, "field", "mass", "phone")
    authority.sync_repo._meta_row().feed_floor = authority.sync_repo.head_seq()
    authority.commit()
    phone.sync_svc.sync()
    assert phone.sync_repo.count_pending() == 0
    for item in phone.sync_svc.conflicts():
        phone.sync_svc.resolve_conflict(item.id, "retry")
    for ctx in (phone, laptop, phone):
        ctx.sync_svc.sync()
    for ctx in (authority, laptop, phone):
        kind = ctx.schema_svc.get("encounter")
        fields = {f.name: f for f in kind.fields}
        assert kind.display_template == "{mass}"
        assert fields["twice"].restrictions["expression"] == "mass * 2"
        assert (fields["mass"].dtype, fields["mass_2"].dtype) == ("integer", "string")


def test_a_copy_meets_names_that_changed_hands(pair, authority):
    """Nobody clashed: a field was renamed and another took its name while the
    phone was away. The copy writes the second while the phone still has the
    first under it."""
    laptop, phone, _ = pair
    laptop.schema_svc.update_field("encounter", "depth", new_name="deep")
    laptop.commit()
    laptop.schema_svc.add_field("encounter", "depth", "string")
    laptop.schema_svc.update_field("encounter", "site", new_name="place")
    laptop.schema_svc.update_field("encounter", "deep", new_name="site")
    laptop.commit()
    laptop.sync_svc.sync()
    authority.sync_repo._meta_row().feed_floor = authority.sync_repo.head_seq()
    authority.commit()
    phone.sync_svc.sync()
    assert differences(snapshots(authority), snapshots(phone)) == []
