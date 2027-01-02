"""Trying a file-name pattern while it is written: it is given a limited time."""

import time

import civex.server.routers.schemas as routes
from civex.server.models import FromFilenamePreviewRequest

SLOW = r"^((?:a|aa)+)$"
NAME = "a" * 60 + "!"


def test_a_slow_pattern_is_tried_once_and_said_of_every_name():
    start = time.monotonic()
    out = routes.preview_from_filename(
        FromFilenamePreviewRequest(
            patterns=[SLOW], kind="string", filenames=["b", *[NAME] * 300]
        )
    )
    assert time.monotonic() - start < 10
    assert [r.filename for r in out.results] == ["b", *[NAME] * 300]
    assert all("takes too long" in r.error for r in out.results[1:])


def test_the_name_being_tried_says_so_too():
    out = routes.preview_from_filename(
        FromFilenamePreviewRequest(filename=NAME, patterns=[SLOW], kind="string")
    )
    assert "takes too long" in out.error
