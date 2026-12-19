"""A stored file's media type: judged by its name once, when it is stored."""

from __future__ import annotations

import pytest

from civex.domain.dtos import FileRef
from civex.domain.file_refs import UNKNOWN_MEDIA_TYPE, media_type, media_type_of


@pytest.mark.parametrize(
    "name, kind",
    [
        ("photo.JPG", "image/jpeg"),
        ("table.csv", "text/csv"),
        ("notes.pdf", "application/pdf"),
        ("README", UNKNOWN_MEDIA_TYPE),
        ("odd.zzzz", UNKNOWN_MEDIA_TYPE),
        ("", UNKNOWN_MEDIA_TYPE),
    ],
)
def test_media_type_is_judged_by_the_extension(name: str, kind: str) -> None:
    assert media_type_of(name) == kind


def test_a_file_ref_carries_its_media_type_and_keeps_a_given_one() -> None:
    ref = FileRef("a" * 64, "scan.png", 3)
    assert ref.media_type == "image/png"
    assert ref.to_dict()["media_type"] == "image/png"
    kept = FileRef.from_dict({**ref.to_dict(), "media_type": "image/x-own"})
    assert kept.media_type == "image/x-own"


def test_a_value_stored_without_one_is_judged_by_its_name() -> None:
    assert media_type({"sha256": "a" * 64, "filename": "a.csv"}) == "text/csv"
    assert (
        media_type({"sha256": "a" * 64, "filename": "a", "media_type": "x/y"}) == "x/y"
    )
    assert media_type(None) == UNKNOWN_MEDIA_TYPE
