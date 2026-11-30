"""What a trial answer may hold, and the previews of the files it would store."""

from __future__ import annotations

from types import SimpleNamespace

from civex.workflows.trial import clamp_changes, clip_value, file_preview

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


def _ctx(files: dict[str, bytes]):
    def stream(sha: str):
        if sha not in files:
            raise FileNotFoundError(sha)
        data = files[sha]
        yield data[:10]
        yield data[10:]

    return SimpleNamespace(file_svc=SimpleNamespace(stream=stream))


def _ref(name: str, sha: str, size: int) -> dict:
    return {"sha256": sha, "filename": name, "size": size}


def test_a_small_text_file_is_previewed_by_its_first_bytes() -> None:
    ctx = _ctx({"a": b"hello\n" * 2000})
    got = file_preview(ctx, _ref("notes.txt", "a", 12000))
    assert got is not None and got["kind"] == "text"
    assert got["text"].startswith("hello") and len(got["text"]) == 4096


def test_binary_svg_big_or_missing_files_have_no_preview() -> None:
    ctx = _ctx({"b": b"a\x00b", "c": b"<svg/>", "d": PNG * 10000})
    assert file_preview(ctx, _ref("x.txt", "b", 3)) is None
    assert file_preview(ctx, _ref("x.svg", "c", 6)) is None
    assert file_preview(ctx, _ref("x.png", "d", 280000)) is None
    assert file_preview(ctx, _ref("x.csv", "gone", 5)) is None
    assert file_preview(ctx, _ref("x.bin", "b", 3)) is None


def test_a_small_raster_image_is_previewed_as_a_data_url() -> None:
    got = file_preview(_ctx({"p": PNG}), _ref("plot.PNG", "p", len(PNG)))
    assert got is not None and got["kind"] == "image"
    assert got["data_url"].startswith("data:image/png;base64,")


def test_long_values_are_cut_and_say_so() -> None:
    assert clip_value("x" * 3000) == ("x" * 2000, True)
    assert clip_value(list(range(300)))[0] == list(range(100))
    assert clip_value({"a": ["y" * 3000]}) == ({"a": ["y" * 2000]}, True)
    assert clip_value("short") == ("short", False)


def test_clamping_keeps_the_tried_record_first_and_counts_what_it_drops() -> None:
    changes = [{"record_id": f"r{i}", "fields": []} for i in range(70)]
    kept, more = clamp_changes(changes, more=2, first="r69")
    assert len(kept) == 50 and kept[0]["record_id"] == "r69" and more == 22
