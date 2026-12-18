"""A volume's name is its permanent key; what it is called (its label) can
change. Renaming changes only the label, so nothing that refers to the volume
by key (the inventory, placements, exports, transfers) is rewritten, and a
config.toml from before labels reads as it always did."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from civex.config import load_config, parse_config, render_config
from civex.context import AppContext
from civex.domain.dtos import VOLUME_WRONG_DRIVE, FileRef
from civex.domain.exceptions import (
    AlreadyExistsError,
    NotFoundError,
    ValidationError,
)

MARKER = ".civex-volume"


def _drive(tmp_path: Path, name: str) -> Path:
    path = tmp_path / "mnt" / name
    path.mkdir(parents=True)
    return path


def _toml() -> str:
    return (Path.cwd() / "_civex" / "config.toml").read_text()


def test_a_config_without_labels_reads_and_writes_as_before(tmp_path: Path) -> None:
    text = (
        '[db]\nurl = "sqlite:///_civex/civex.db"\n\n'
        '[store]\nvolume_queue = ["default", "ext"]\n'
        "warn_below_pct = 10.0\nfull_below_gb = 1.0\n\n"
        '[store.volumes.default]\npath = "_civex/objects"\n\n'
        '[store.volumes.ext]\npath = "/mnt/ext"\n'
        '\n[store.placement.0b7c]\nvolume = "ext"\n'
    )
    import tomllib

    config = parse_config(tomllib.loads(text), tmp_path)
    sc = config.store_config
    assert sc.volumes["ext"].label is None
    assert sc.volumes["ext"].display == "ext"
    assert sc.volumes["ext"].id is None  # predates identities, still fine
    assert sc.label_of("ext") == "ext"
    assert "label" not in render_config(config)


def test_rename_changes_only_what_the_volume_is_called(
    ctx: AppContext, tmp_path: Path
) -> None:
    drive = _drive(tmp_path, "ext")
    ctx.store_svc.add_volume("ext", str(drive), add_to_queue=True)
    collection = str(uuid.uuid4())
    ctx.store_svc.set_placement(collection, "ext")
    vid = ctx.store_svc._config.store_config.volumes["ext"].id

    assert ctx.store_svc.rename_volume("ext", "Lab archive") == "ext"

    reloaded = load_config().store_config
    assert reloaded.volumes["ext"].label == "Lab archive"
    assert reloaded.volumes["ext"].id == vid
    assert reloaded.volume_queue == ["default", "ext"]
    assert reloaded.placement[collection].volume == "ext"
    assert 'label = "Lab archive"' in _toml()
    assert (drive / MARKER).read_text().strip() == vid
    stats = {v["name"]: v for v in ctx.store_svc.volume_stats()}
    assert stats["ext"]["label"] == "Lab archive"
    assert stats["default"]["label"] == "default"


def test_a_volume_is_found_by_its_key_or_its_label_in_any_case(
    ctx: AppContext, tmp_path: Path
) -> None:
    ctx.store_svc.add_volume("ext", str(_drive(tmp_path, "ext")))
    ctx.store_svc.rename_volume("ext", "Lab archive")

    sc = ctx.store_svc._config.store_config
    assert sc.find_volume("ext") == "ext"
    assert sc.find_volume("lab ARCHIVE") == "ext"
    assert sc.find_volume("nope") is None
    # Renamed again by its current label.
    ctx.store_svc.rename_volume("LAB archive", "Cold store")
    assert sc.label_of("ext") == "Cold store"


def test_renaming_back_to_the_key_clears_the_label(
    ctx: AppContext, tmp_path: Path
) -> None:
    ctx.store_svc.add_volume("ext", str(_drive(tmp_path, "ext")))
    ctx.store_svc.rename_volume("ext", "Lab archive")
    ctx.store_svc.rename_volume("Lab archive", "ext")

    assert load_config().store_config.volumes["ext"].label is None
    assert "label =" not in _toml()


def test_labels_are_unique_and_never_another_volumes_key(
    ctx: AppContext, tmp_path: Path
) -> None:
    ctx.store_svc.add_volume("ext", str(_drive(tmp_path, "ext")))
    ctx.store_svc.add_volume("usb", str(_drive(tmp_path, "usb")))
    ctx.store_svc.rename_volume("ext", "Archive")

    with pytest.raises(AlreadyExistsError):
        ctx.store_svc.rename_volume("usb", "archive")  # another's label
    with pytest.raises(AlreadyExistsError):
        ctx.store_svc.rename_volume("usb", "EXT")  # another's key
    with pytest.raises(AlreadyExistsError):
        ctx.store_svc.rename_volume("usb", "Default")
    # A new volume may not take a name a volume is called either.
    with pytest.raises(AlreadyExistsError):
        ctx.store_svc.add_volume("Archive", str(_drive(tmp_path, "more")))
    # A volume may differ from its own key only in case.
    ctx.store_svc.rename_volume("usb", "USB")
    assert ctx.store_svc._config.store_config.volumes["usb"].label == "USB"


@pytest.mark.parametrize("bad", ["", "   ", "two\nlines", "tab\there", "x" * 101])
def test_a_label_must_be_one_short_line(
    ctx: AppContext, tmp_path: Path, bad: str
) -> None:
    ctx.store_svc.add_volume("ext", str(_drive(tmp_path, "ext")))
    with pytest.raises(ValidationError):
        ctx.store_svc.rename_volume("ext", bad)
    assert load_config().store_config.volumes["ext"].label is None


def test_spaces_are_tidied_and_quotes_survive_config_toml(
    ctx: AppContext, tmp_path: Path
) -> None:
    ctx.store_svc.add_volume("ext", str(_drive(tmp_path, "ext")))
    ctx.store_svc.rename_volume("ext", '  Sam\'s  "big"  disk \\ 2 ')
    assert load_config().store_config.volumes["ext"].label == 'Sam\'s "big" disk \\ 2'


def test_renaming_an_unknown_volume_is_not_found(ctx: AppContext) -> None:
    with pytest.raises(NotFoundError):
        ctx.store_svc.rename_volume("nope", "Anything")


def test_the_default_volume_can_be_renamed_and_stays_renamed(
    ctx: AppContext,
) -> None:
    ctx.store_svc.rename_volume("default", "This computer")
    reloaded = load_config().store_config.volumes["default"]
    assert reloaded.label == "This computer"
    assert reloaded.path == "_civex/objects"


def test_a_volume_without_an_identity_can_be_renamed(
    ctx: AppContext, tmp_path: Path
) -> None:
    ctx.store_svc.add_volume("ext", str(_drive(tmp_path, "ext")))
    ctx.store_svc._config.store_config.volumes["ext"].id = None
    ctx.store_svc._config_store.save(ctx.store_svc._config)

    ctx.store_svc.rename_volume("ext", "Old drive")
    reloaded = load_config().store_config.volumes["ext"]
    assert reloaded.label == "Old drive" and reloaded.id is None


def test_messages_about_a_volume_use_its_label(ctx: AppContext, tmp_path: Path) -> None:
    drive = _drive(tmp_path, "ext")
    ctx.store_svc.add_volume("ext", str(drive))
    ctx.store_svc.rename_volume("ext", "Lab archive")
    (drive / MARKER).write_text(str(uuid.uuid4()))

    status = ctx.file_svc._store.volume_status("ext")
    assert status.state == VOLUME_WRONG_DRIVE
    assert "'Lab archive'" in status.reason and "'ext'" not in status.reason


def test_a_file_value_no_longer_names_a_volume() -> None:
    ref = FileRef(sha256="a" * 64, filename="x.csv", size=3, volume="ext")
    assert ref.to_dict() == {"sha256": "a" * 64, "filename": "x.csv", "size": 3}


def test_old_file_values_that_name_a_volume_still_read() -> None:
    # Saved by an older version, perhaps on another computer whose volumes
    # this one has never heard of.
    old = {"sha256": "a" * 64, "filename": "x.csv", "size": 3, "volume": "their-usb"}
    assert FileRef.from_dict(old).sha256 == "a" * 64
    assert FileRef.from_dict({k: v for k, v in old.items() if k != "volume"})


@pytest.mark.parametrize("label", ["📦 Archive", "Archivé disque", "雲 storage"])
def test_any_letters_and_symbols_survive_config_toml(
    ctx: AppContext, tmp_path: Path, label: str
) -> None:
    ctx.store_svc.add_volume("ext", str(_drive(tmp_path, "ext")))
    ctx.store_svc.rename_volume("ext", label)
    assert load_config().store_config.volumes["ext"].label == label
