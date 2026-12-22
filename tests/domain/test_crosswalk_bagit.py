"""The BagIt adapter: a release's tag files (RFC 8493)."""

from __future__ import annotations

from civex.domain.crosswalk import adapter_for, bagit


def _info(**kw):
    base = dict(bagging_date="2026-12-01", payload_bytes=10, payload_files=2)
    return bagit.BagInfo(**(base | kw))


def test_bagit_is_a_supported_standard() -> None:
    assert adapter_for("bagit") is bagit.BAGIT


def test_the_tag_files_are_valid() -> None:
    files = bagit.BAGIT.export(
        "release",
        _info(
            external_identifier="https://doi.org/10.1/x",
            source_organization="Lab",
            external_description="Two\nlines",
        ),
    )
    assert bagit.BAGIT.validate(files) == []
    info = files[bagit.BAG_INFO].decode()
    assert "Payload-Oxum: 10.2\n" in info
    # A value never runs onto a line of its own.
    assert "External-Description: Two lines\n" in info
    assert "Contact-Name" not in info  # left out when it has no value


def test_a_broken_bagit_txt_is_refused() -> None:
    files = bagit.BAGIT.export("release", _info())
    files[bagit.BAGIT_TXT] = b"BagIt-Version: 0.97\n"
    assert bagit.BAGIT.validate(files)


def test_manifest_paths_encode_what_would_break_a_line() -> None:
    assert bagit.manifest_line("ab", "data/files/50%\nx") == "ab  data/files/50%25%0Ax"
