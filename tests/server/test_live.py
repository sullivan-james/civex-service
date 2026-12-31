"""Live updates: what a commit changed reaches the project's channel (only once
committed), each reader is told only what they may see, and `GET /api/live`
streams it."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from civex.config import load_config
from civex.context import build_context
from civex.domain import live
from civex.domain import permissions as p
from civex.domain.permissions import Permissions
from civex.project import Project
from civex.server.app import create_app


SEEN = str(uuid.uuid4())
HIDDEN = str(uuid.uuid4())


class Channel:
    max_seconds: float | None = None

    def __init__(self, batches: list[list[dict]] | None = None) -> None:
        self.published: list[list[dict]] = []
        self.batches = list(batches or [])
        self.closed = 0
        self.available = True

    def publish(self, events: list[dict]) -> None:
        self.published.append(events)

    def subscribe(self):  # noqa: ANN201
        if not self.available:
            return None
        channel = self

        class Sub:
            async def next(self, timeout: float):  # noqa: ANN202
                if channel.batches:
                    return channel.batches.pop(0)
                await asyncio.sleep(timeout)
                return [{"type": "transfer"}]

            def close(self) -> None:
                channel.closed += 1

        return Sub()


def _ctx(channel: Channel):
    return build_context(
        dataclasses.replace(Project.local(load_config()), live=channel)
    )


def test_a_commit_tells_what_records_changed(project_dir: Path):
    channel = Channel()
    ctx = _ctx(channel)
    ctx.schema_svc.create("sample")
    ctx.schema_svc.add_field("sample", "label", "string")
    shelf = ctx.collection_svc.create("shelf")
    ctx.commit()
    channel.published.clear()

    record = ctx.record_svc.add("shelf", "sample", {"label": "a"})
    assert channel.published == []  # not before the commit
    ctx.commit()
    [events] = channel.published
    [records] = [e for e in events if e["type"] == "records"]
    group = records["groups"][str(shelf.id)]
    assert group["ids"] == [str(record.id)]
    assert group["kinds"]
    ctx.close()


def test_a_rollback_tells_nothing(project_dir: Path):
    channel = Channel()
    ctx = _ctx(channel)
    ctx.schema_svc.create("sample")
    ctx.rollback()
    ctx.schema_svc.create("other")
    ctx.commit()
    [events] = channel.published
    assert events == [{"type": "structure", "kinds": ["schema"]}]
    ctx.close()


def test_many_records_are_told_without_their_ids(project_dir: Path):
    channel = Channel()
    ctx = _ctx(channel)
    ctx.schema_svc.create("sample")
    ctx.schema_svc.add_field("sample", "label", "string")
    ctx.collection_svc.create("shelf")
    ctx.commit()
    channel.published.clear()
    for i in range(live.MAX_IDS + 5):
        ctx.record_svc.add("shelf", "sample", {"label": str(i)})
    ctx.commit()
    [records] = [e for e in channel.published[-1] if e["type"] == "records"]
    assert [g["ids"] for g in records["groups"].values()] == [None]
    ctx.close()


class InTransaction(Channel):
    def publish_in(self, connection, events: list[dict]) -> None:  # noqa: ANN001
        assert connection.in_transaction()
        self.published.append(events)


def test_a_channel_may_tell_within_the_transaction(project_dir: Path):
    channel = InTransaction()
    ctx = _ctx(channel)
    ctx.schema_svc.create("sample")
    ctx.rollback()
    assert channel.published == []
    ctx.schema_svc.create("other")
    ctx.commit()
    assert channel.published == [[{"type": "structure", "kinds": ["schema"]}]]
    ctx.close()


def _records(groups: dict) -> dict:
    return {"type": "records", "groups": groups}


def test_a_reader_is_told_only_of_collections_they_see():
    events = [
        _records(
            {
                SEEN: {"kinds": ["k1"], "ids": ["r1"]},
                HIDDEN: {"kinds": ["k2"], "ids": ["r2"]},
                live.UNKNOWN_COLLECTION: {"kinds": ["k3"], "ids": None},
            }
        ),
        {"type": "run", "id": "x"},
    ]
    scoped = Permissions.of(p.READ, read_collections=[SEEN]).read_scope()
    assert live.visible(events, scoped) == [
        {"type": "records", "kinds": ["k1"], "ids": ["r1"]},
        {"type": "run", "id": "x"},
    ]
    whole = Permissions.everything().read_scope()
    assert live.visible(events, whole) == [
        {"type": "records", "kinds": ["k1", "k2", "k3"]},
        {"type": "run", "id": "x"},
    ]
    only_hidden = [_records({HIDDEN: {"kinds": [], "ids": ["r2"]}})]
    assert live.visible(only_hidden, scoped) == []


def test_fanout_coalesces_a_backlog_into_a_reset():
    async def go() -> list:
        fan = live.Fanout()
        sub = fan.subscribe()
        for _ in range(live.MAX_BACKLOG + 1):
            fan.publish([{"type": "transfer"}])
        first = await sub.next(1)
        fan.publish([{"type": "run", "id": "a"}])
        second = await sub.next(1)
        nothing = await sub.next(0.01)
        sub.close()
        return [first, second, nothing, fan.count]

    assert asyncio.run(go()) == [
        [{"type": "reset"}],
        [{"type": "run", "id": "a"}],
        None,
        0,
    ]


def _client(project_dir: Path, channel: Channel, perms: Permissions) -> TestClient:
    app = create_app()
    project = dataclasses.replace(
        Project.local(load_config()), live=channel, permissions=perms
    )
    app.state.project_resolver = lambda request: project
    return TestClient(app, raise_server_exceptions=False)


def _frames(body: str) -> list:
    return [
        json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")
    ]


def test_the_stream_says_what_changed_as_far_as_the_reader_sees(project_dir: Path):
    channel = Channel(
        [
            [_records({HIDDEN: {"kinds": ["k"], "ids": ["r"]}})],
            [_records({SEEN: {"kinds": ["k"], "ids": ["r1"]}})],
        ]
    )
    channel.max_seconds = 0.2
    perms = Permissions.of(p.READ, read_collections=[SEEN])
    with _client(project_dir, channel, perms).stream("GET", "/api/live") as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        body = "".join(response.iter_text())
    assert body.startswith("retry: ")
    assert _frames(body) == [
        [{"type": "hello"}],
        [{"type": "records", "kinds": ["k"], "ids": ["r1"]}],
        [{"type": "transfer"}],
        [{"type": "bye"}],
    ]
    assert channel.closed == 1


def test_no_stream_when_the_host_cannot_carry_one(project_dir: Path):
    channel = Channel()
    channel.available = False
    response = _client(project_dir, channel, Permissions.everything()).get("/api/live")
    assert response.status_code == 503


def test_no_stream_for_who_may_not_read(project_dir: Path):
    response = _client(project_dir, Channel(), Permissions.of()).get("/api/live")
    assert response.status_code == 403


@pytest.mark.parametrize("seconds", [0.0])
def test_the_stream_ends_after_the_channels_time(project_dir: Path, seconds: float):
    channel = Channel([[{"type": "run", "id": "a"}]] * 5)
    channel.max_seconds = seconds
    response = _client(project_dir, channel, Permissions.everything()).get("/api/live")
    assert _frames(response.text) == [[{"type": "hello"}], [{"type": "bye"}]]
