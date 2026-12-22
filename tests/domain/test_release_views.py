"""The views a release can offer: each is a registered adapter (or the Civex
copy), so a new standard is offered by registering it, never by a special case."""

from __future__ import annotations

import pytest

from civex.domain import release_views
from civex.domain.crosswalk.adapters import ADAPTERS
from civex.domain.exceptions import ValidationError


def test_every_view_is_written_by_a_registered_adapter():
    registered = {a.standard for a in ADAPTERS}
    for view in release_views.VIEWS:
        assert view.standard is None or view.standard in registered, view.key
        assert view.version
    assert [v for v in release_views.VIEWS if v.standard is None] == [
        release_views.BY_KEY[release_views.CIVEX]
    ]


def test_views_are_kept_in_one_order_and_unknown_ones_are_refused():
    assert release_views.check(["datacite", "civex", "civex"]) == ["civex", "datacite"]
    assert release_views.check([]) == []
    with pytest.raises(ValidationError):
        release_views.check(["ro-crate"])
    with pytest.raises(ValidationError):
        release_views.check("civex")


def test_a_view_hash_depends_on_its_files_not_their_order():
    a = release_views.view_hash([("b", "2"), ("a", "1")])
    assert a == release_views.view_hash([("a", "1"), ("b", "2")])
    assert a != release_views.view_hash([("a", "1"), ("b", "3")])
