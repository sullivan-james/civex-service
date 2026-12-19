"""Restoring everything deleted that a history filter matches."""

from __future__ import annotations

import pytest

from civex.context import AppContext


def leaf(field: str, value, op: str = "eq") -> dict:
    return {"field": field, "op": op, "value": value}


@pytest.fixture()
def survey(ctx: AppContext, make_schema, make_collection, make_record):
    make_schema("encounter", fields=[("site", "string")])
    make_schema("recording", fields=[("label", "string")], parent="encounter")
    make_collection("humpback")
    enc = make_record("humpback", "encounter", {"site": "S"})
    recs = [
        make_record(
            "humpback", "recording", {"label": f"R{i}"}, parent_record_id=str(enc.id)
        )
        for i in range(3)
    ]
    other = make_record("humpback", "encounter", {"site": "T"})
    return {"enc": enc, "recs": recs, "other": other}


def _live(ctx: AppContext) -> set:
    return {r.id for r in ctx.record_svc.find("humpback", None)}


def test_a_bulk_delete_comes_back_in_one_go(ctx: AppContext, survey):
    ids = [str(r.id) for r in survey["recs"]]
    ctx.record_svc.delete_many(ids)
    ctx.commit()
    where = {"and": [leaf("under", str(survey["enc"].id))]}

    plan = ctx.history_svc.plan_restore_all(where)
    assert (plan.records, plan.restores, plan.blocked, plan.things) == (3, 3, 0, 3)

    result = ctx.history_svc.restore_all(where)
    ctx.commit()
    assert (result.restored, result.records, result.blocked) == (3, 3, 0)
    assert {r.id for r in survey["recs"]} <= _live(ctx)
    # One event in history, not three.
    events, _ = ctx.history_svc.events(where={"and": [leaf("how", "restore")]})
    assert len(events) == 1 and events[0].batch.label == "Restore all"


def test_a_tree_deleted_together_is_not_counted_twice_nor_called_blocked(
    ctx: AppContext, survey
):
    ctx.record_svc.delete(str(survey["enc"].id))  # the encounter and its recordings
    ctx.commit()
    where = {"and": [leaf("under", str(survey["enc"].id))]}
    plan = ctx.history_svc.plan_restore_all(where)
    assert plan.blocked == 0
    assert plan.restores == 4  # the encounter and three recordings, once each
    result = ctx.history_svc.restore_all(where)
    ctx.commit()
    assert result.records == 4 and result.blocked == 0
    assert len(_live(ctx)) == 5


def test_a_record_left_under_a_deleted_parent_outside_the_set_is_blocked(
    ctx: AppContext, survey
):
    ctx.record_svc.delete(str(survey["enc"].id))
    ctx.commit()
    # Only the recordings are matched; their parent is deleted and not included.
    where = {"and": [leaf("schema", "recording")]}
    plan = ctx.history_svc.plan_restore_all(where)
    assert (plan.blocked, plan.restores) == (3, 0)
    result = ctx.history_svc.restore_all(where)
    ctx.commit()
    assert (result.restored, result.blocked) == (0, 3)
    assert survey["enc"].id not in _live(ctx)


def test_collections_and_schemas_come_back_before_their_records(
    ctx: AppContext, survey
):
    ctx.record_svc.delete(str(survey["recs"][0].id))  # on its own, first
    ctx.collection_svc.delete("humpback")
    ctx.commit()
    result = ctx.history_svc.restore_all({"and": [leaf("collection", "humpback")]})
    ctx.commit()
    assert result.blocked == 0
    assert survey["other"].id in _live(ctx)  # with the collection
    assert survey["recs"][0].id in _live(ctx)  # then the one deleted earlier


def test_only_what_is_deleted_now_and_was_deleted_counts(ctx: AppContext, survey):
    plan = ctx.history_svc.plan_restore_all({"and": [leaf("collection", "humpback")]})
    assert plan.things == 0  # nothing is deleted
    ctx.record_svc.delete(str(survey["other"].id))
    ctx.record_svc.restore(str(survey["other"].id))
    ctx.commit()
    assert ctx.history_svc.plan_restore_all().things == 0  # back already


def test_the_search_narrows_what_is_restored(ctx: AppContext, survey):
    ctx.record_svc.delete_many([str(r.id) for r in survey["recs"]])
    ctx.commit()
    result = ctx.history_svc.restore_all(None, search="R1")
    ctx.commit()
    assert result.restored == 1
    assert survey["recs"][1].id in _live(ctx)
    assert survey["recs"][0].id not in _live(ctx)


class _Steps:
    """A progress sink that records the stages and their totals."""

    cancelled = False

    def __init__(self) -> None:
        self.stages: list[tuple[str, int]] = []
        self.done: dict[str, int] = {}
        self._now = ""

    def phase(self, label: str, total: int = 0, total_bytes: int = 0) -> None:
        self._now = label
        self.stages.append((label, total))

    def advance(self, done: int, total: int | None = None) -> None:
        self.done[self._now] = done

    def add_bytes(self, n: int) -> None:
        pass


def _deleted_survey(ctx: AppContext, survey) -> dict:
    ctx.record_svc.delete_many([str(r.id) for r in survey["recs"]])
    ctx.commit()
    return {"and": [leaf("under", str(survey["enc"].id))]}


def _count_finds(monkeypatch, ctx: AppContext) -> list[int]:
    calls: list[int] = []
    real = ctx.history_svc._audit.entities

    def counted(*a, **k):
        calls.append(1)
        return real(*a, **k)

    monkeypatch.setattr(ctx.history_svc._audit, "entities", counted)
    return calls


def test_restoring_with_the_plans_key_does_not_search_again(
    ctx: AppContext, survey, monkeypatch
):
    where = _deleted_survey(ctx, survey)
    plan = ctx.history_svc.plan_restore_all(where)
    assert plan.key
    finds = _count_finds(monkeypatch, ctx)
    result = ctx.history_svc.restore_all(where, plan_key=plan.key)
    ctx.commit()
    assert finds == []
    assert (result.restored, result.records, result.blocked) == (3, 3, 0)
    assert {r.id for r in survey["recs"]} <= _live(ctx)


def test_restoring_after_history_moved_searches_again(
    ctx: AppContext, survey, monkeypatch
):
    where = _deleted_survey(ctx, survey)
    plan = ctx.history_svc.plan_restore_all(where)
    # Something else is deleted meanwhile: history has moved.
    ctx.record_svc.delete(str(survey["other"].id))
    ctx.commit()
    finds = _count_finds(monkeypatch, ctx)
    result = ctx.history_svc.restore_all(where, plan_key=plan.key)
    ctx.commit()
    assert finds == [1]
    assert result.records == 3


def test_a_key_is_for_the_filter_it_was_made_for_and_unknown_keys_search(
    ctx: AppContext, survey, monkeypatch
):
    where = _deleted_survey(ctx, survey)
    plan = ctx.history_svc.plan_restore_all(where)
    finds = _count_finds(monkeypatch, ctx)
    ctx.history_svc.restore_all({"and": [leaf("kind", "record")]}, plan_key=plan.key)
    ctx.history_svc.restore_all(where, plan_key="no-such-key")
    assert finds == [1, 1]


def test_the_plan_cache_is_bounded_and_forgets_with_time():
    from civex.services.restore_plans import RestorePlanCache

    now = [0.0]
    cache = RestorePlanCache(clock=lambda: now[0])
    found = ([], [], [], ["a"])
    keys = [cache.put("s", "f", 1, found) for _ in range(6)]
    assert cache.get(keys[0], "s", "f", 1) is None  # the oldest went
    assert cache.get(keys[-1], "s", "f", 1) == found
    assert cache.get(keys[-1], "other", "f", 1) is None  # another project/person
    assert cache.get(keys[-1], "s", "f", 2) is None  # history moved
    now[0] = 10_000
    assert cache.get(keys[-1], "s", "f", 1) is None  # too old


def test_staging_reports_stages_with_totals(ctx: AppContext, survey):
    where = _deleted_survey(ctx, survey)
    steps = _Steps()
    ctx.history_svc.plan_restore_all(where, progress=steps)
    stages = dict(steps.stages)
    assert "Finding what was deleted" in stages
    assert stages["Reading the records"] == 3
    assert steps.done["Reading the records"] == 3  # it advances, not just starts
    assert stages["Deciding what can come back"] == 3
