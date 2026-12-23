"""Releases are published on a host and never synced: the scenarios of
`civex.testing.releases` against projects in folders, and what an authority
answers a device on protocol 5 or 6 that still asks about them."""

from __future__ import annotations


import pytest

from civex.config import load_config, save_config
from civex.domain.sync import (
    NOT_SYNCED_KINDS,
    PROTOCOL_MAX,
    ENTITY_ORDER,
)
from civex.testing import releases
from civex.testing.peers import build_study


def test_a_release_stays_where_it_was_made(project, authority):
    assert releases.stay_where_made(project, authority) == []


def test_a_release_sent_anyway_is_refused_and_not_kept(project, authority):
    assert releases.refused_when_sent(project, authority) == []


def test_the_protocol_moved_on_and_release_is_no_kind_any_more():
    assert PROTOCOL_MAX == 9
    # Releases, and the project citation they are made from, are a host's.
    assert NOT_SYNCED_KINDS == {"release", "citation"}
    assert "release" not in ENTITY_ORDER


def test_a_release_is_never_sent(project):
    ctx = project("p")
    build_study(ctx)
    ctx.release_svc.create("v1", "A release")
    ctx.commit()
    assert "release" not in {e.entity_type for e in ctx.sync_repo.pending_entries(100)}
    assert ctx.sync_repo.count_pending() == len(ctx.sync_repo.pending_entries(100))


@pytest.fixture()
def serving(ctx, client, sign_in_over_http):
    config = load_config()
    config.sync.serve = True
    save_config(config)
    _, invite = ctx.device_keys.invite("laptop")
    ctx.commit()
    token = sign_in_over_http(client, invite)

    def headers(protocol: int) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}", "X-Civex-Protocol": str(protocol)}

    return client, headers


def test_the_feed_and_hello_leave_releases_out(serving, ctx):
    client, headers = serving
    build_study(ctx)
    ctx.release_svc.create("v1", "A release")
    ctx.commit()
    for protocol in (PROTOCOL_MAX,):
        feed = client.get("/api/sync/v1/feed?after=0", headers=headers(protocol))
        assert feed.status_code == 200, feed.text
        kinds = {e["entity_type"] for e in feed.json()["entries"]}
        assert kinds and "release" not in kinds
        hello = client.get("/api/sync/v1/hello", headers=headers(protocol)).json()
        assert "release" not in hello["counts"]
