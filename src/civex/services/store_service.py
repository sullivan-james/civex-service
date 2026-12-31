from __future__ import annotations

import os
import re
import uuid
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from civex.config import Config, ConfigStore, PlacementConfig, VolumeConfig
from civex.domain.dtos import (
    VOLUME_CONFIG_STATES,
    VOLUME_WRONG_DRIVE,
    DirectoryEntry,
    DirectoryListing,
    PathInspection,
    StorageLocation,
    VolumeStatus,
)
from civex.domain.file_access import PLACE_WORDS
from civex.domain.placement import PLACEMENT_POLICIES, PLACEMENT_SPILL
from civex.domain.exceptions import (
    AlreadyExistsError,
    NotFoundError,
    TrackedReadOnlyError,
    ValidationError,
    VolumeUnavailableError,
)
from civex.repositories.local.file_store import VolumeAwareFileObjectStore
from civex import fs_locations

_UNSET = object()
_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_LABEL_MAX = 100
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


def _normalize_path(path: str) -> str:
    return path.replace("\\", "/")


def _prepare_path(path: str) -> str:
    """A volume path as it is stored: forward slashes, `~` expanded."""
    return os.path.expanduser(_normalize_path(path.strip()))


class StoreService:
    def __init__(
        self,
        config: Config,
        store: VolumeAwareFileObjectStore,
        config_store: ConfigStore,
    ) -> None:
        self._config = config
        self._store = store
        # Where volumes and placements are saved: config.toml for a local
        # project. Never written to directly, so a hosted project works too.
        self._config_store = config_store

    def volume_stats(self) -> list[dict]:
        return self._store.volume_stats()

    def _not_tracked(self, name: str) -> None:
        """Refuse a setting that would have Civex write to, empty or move a
        tracked drive (its files are only ever read)."""
        if self._store.is_tracked(name):
            raise TrackedReadOnlyError(
                f"'{self._config.store_config.label_of(name)}' is a tracked "
                "drive: Civex only reads its files, so it can't take new files "
                "or be moved, emptied or removed. Stop tracking its folders instead."
            )

    def volume_names(self) -> list[str]:
        """Every volume's key."""
        return list(self._config.store_config.volumes)

    def add_volume(
        self,
        name: str,
        path: str,
        allocated_gb: float | None = None,
        add_to_queue: bool = False,
    ) -> None:
        """Add a volume. `add_to_queue` also puts it in the general write
        queue; leave it out for a volume that only homes specific collections."""
        if not _NAME_RE.match(name):
            raise ValidationError(
                f"Volume name '{name}' is invalid. Use only letters, digits, hyphens, and underscores."
            )
        sc = self._config.store_config
        if name in sc.volumes:
            raise AlreadyExistsError(f"Volume '{name}' already exists")
        taken = sc.find_volume(name)
        if taken is not None:
            raise AlreadyExistsError(
                f"Volume '{sc.label_of(taken)}' is already called '{name}'"
            )
        path = _prepare_path(path)
        inspection = self.inspect_path(path)
        if inspection.problems:
            raise ValidationError(" ".join(inspection.problems))
        vc = VolumeConfig(name=name, path=path, allocated_gb=allocated_gb)
        resolved = self._store._resolve_path(vc)
        try:
            resolved.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise VolumeUnavailableError(
                f"Cannot access volume path '{resolved}': {e}"
            ) from e
        sc.volumes[name] = vc
        try:
            status = self._store.register_volume(name)
            if status.state == VOLUME_WRONG_DRIVE:
                raise ValidationError(f"{status.reason}. {status.fix}")
        except Exception:
            del sc.volumes[name]
            raise
        if add_to_queue:
            sc.volume_queue.append(name)
        # The same key added again is that volume again.
        sc.removed_volumes = [k for k in sc.removed_volumes if k != name]
        self._config_store.save(self._config)

    def adopt_volume(self, name: str) -> VolumeStatus:
        """Declare that the drive at the volume's path is that volume: rewrite
        its identity marker. For a volume reported as the wrong drive when it
        is in fact the right one (marker lost, drive re-formatted)."""
        name = self._config.store_config.resolve_volume(name)
        status = self._store.adopt_volume(name)
        self._config_store.save(self._config)
        return status

    def set_volume_state(self, name: str, state: str) -> None:
        """Mark a volume active, read-only (readable, never written) or retired.

        Re-reads config.toml before writing it: this is also done by transfers
        that run for hours, and must never write back a stale copy over edits
        made in the meantime. The in-memory view is updated too, so it takes
        effect at once."""
        if state not in VOLUME_CONFIG_STATES:
            raise ValidationError(
                f"A volume's state must be one of: {', '.join(VOLUME_CONFIG_STATES)}"
            )
        sc = self._config.store_config
        name = sc.resolve_volume(name)
        self._not_tracked(name)
        fresh = self._config_store.load()
        if name not in fresh.store_config.volumes:
            raise NotFoundError(f"Volume '{name}' not found")
        fresh.store_config.volumes[name].state = state
        self._config_store.save(fresh)
        sc.volumes[name].state = state

    def rename_volume(self, ref: str, label: str) -> str:
        """Give a volume a new display name; answers its key. `ref` is the
        volume's key or its current label. Only the label changes: the key
        everything else refers to (the inventory, placements, exports,
        transfers) stays, so nothing else needs rewriting. Naming a volume
        after its own key clears the label.

        A label must be unique among the volumes, ignoring case, and must not
        be another volume's key, so a key or a label names one volume.

        Re-reads config.toml before writing it, as `set_volume_state` does."""
        sc = self._config.store_config
        name = sc.resolve_volume(ref)
        if _CONTROL_RE.search(label.strip()):
            raise ValidationError("A volume's name must be one line.")
        label = " ".join(label.split())
        if not label:
            raise ValidationError("A volume's name can't be empty.")
        if len(label) > _LABEL_MAX:
            raise ValidationError(
                f"A volume's name can be at most {_LABEL_MAX} characters."
            )
        wanted = label.casefold()
        if wanted in PLACE_WORDS and wanted != name.casefold():
            raise ValidationError(
                f"'{label}' means a kind of place in Civex; choose another name."
            )
        # Judged against config.toml as it is now, not this process's copy.
        fresh = self._config_store.load()
        current = fresh.store_config
        if name not in current.volumes:
            raise NotFoundError(f"Volume '{ref}' not found")
        for other, vc in current.volumes.items():
            if other == name:
                continue
            if wanted in (other.casefold(), vc.display.casefold()):
                raise AlreadyExistsError(
                    f"Another volume is already called '{vc.display}'"
                )
        if wanted in {k.casefold() for k in current.removed_volumes}:
            raise AlreadyExistsError(
                f"'{label}' was the name of a removed volume; choose another name."
            )
        new = None if label == name else label
        current.volumes[name].label = new
        self._config_store.save(fresh)
        sc.volumes[name].label = new
        return name

    def restore_volume_state(self, name: str, before: str) -> None:
        """Put back the state a transfer changed, but only if it is still the one
        the transfer set (read-only), judged from config.toml as it is now, not
        from this process's copy: someone may have changed it since."""
        fresh = self._config_store.load().store_config.volumes.get(name)
        if fresh is not None and fresh.state == "readonly":
            self.set_volume_state(name, before)

    def update_volume(
        self, name: str, *, path: str | None = None, allocated_gb=_UNSET
    ) -> None:
        sc = self._config.store_config
        name = sc.resolve_volume(name)
        vc = sc.volumes[name]
        if path is not None:
            # A tracked drive is found by its marker, or picked by hand.
            self._not_tracked(name)
            # Never into (or around) a tracked folder: Civex writes there.
            self._store.refuse_tracked_place(Path(path).expanduser())
            vc.path = _prepare_path(path)
        if allocated_gb is not _UNSET:
            vc.allocated_gb = allocated_gb
        self._store._used_cache.pop(name, None)
        self._config_store.save(self._config)

    def remove_volume(self, name: str, force: bool = False) -> None:
        sc = self._config.store_config
        name = sc.resolve_volume(name)
        self._not_tracked(name)  # its folders are stopped being tracked instead
        shown = sc.label_of(name)
        homed = [cid for cid, place in sc.placement.items() if place.volume == name]
        if homed and not force:
            raise ValidationError(
                f"{len(homed)} collection(s) are homed on volume '{shown}'. Clear "
                "their placement first, or use force to clear it for them."
            )
        if not force:
            used = self._store._civex_used(name)
            if used > 0:
                count = sum(
                    1
                    for _ in self._store._resolve_path(sc.volumes[name]).rglob("*")
                    if _.is_file()
                )
                raise ValidationError(
                    f"Volume '{shown}' contains {count} object(s) ({used / 1_048_576:.1f} MB). "
                    "Move or delete them before removing the volume, or use force=true to remove anyway "
                    "(existing file references will become unresolvable)."
                )
        sc.volume_queue = [n for n in sc.volume_queue if n != name]
        for cid in homed:
            del sc.placement[cid]
        del sc.volumes[name]
        if name not in sc.removed_volumes:
            sc.removed_volumes.append(name)
        self._config_store.save(self._config)

    def queue(self) -> list[str]:
        """The volumes new files are written to, in order."""
        return list(self._config.store_config.volume_queue)

    def set_queue(self, names: list[str]) -> None:
        sc = self._config.store_config
        keys = [sc.resolve_volume(n) for n in names]
        for key in keys:
            self._not_tracked(key)
        sc.volume_queue = keys
        self._config_store.save(self._config)

    # -- placement: which volume a collection's new files go to ------------
    #
    # Held in config.toml keyed by collection *id*, so renaming a collection
    # changes nothing here. A placement only steers where content that isn't
    # stored yet is written; existing content is reused wherever it lives.

    def placements(self) -> dict[str, PlacementConfig]:
        return dict(self._config.store_config.placement)

    def set_placement(
        self,
        collection_id: str,
        volume: str,
        on_unavailable: str = PLACEMENT_SPILL,
    ) -> PlacementConfig:
        try:
            collection_id = str(uuid.UUID(collection_id))
        except ValueError:
            raise ValidationError(f"'{collection_id}' is not a collection id") from None
        sc = self._config.store_config
        volume = sc.resolve_volume(volume)
        self._not_tracked(volume)
        if on_unavailable not in PLACEMENT_POLICIES:
            raise ValidationError(
                f"on_unavailable must be one of: {', '.join(PLACEMENT_POLICIES)}"
            )
        place = PlacementConfig(volume=volume, on_unavailable=on_unavailable)
        sc.placement[collection_id] = place
        self._config_store.save(self._config)
        return place

    def clear_placement(self, collection_id: str) -> bool:
        """Remove a collection's placement. True if it had one."""
        sc = self._config.store_config
        if collection_id not in sc.placement:
            return False
        del sc.placement[collection_id]
        self._config_store.save(self._config)
        return True

    # -- choosing a folder: browsing and checking before adding ------------
    #
    # Everything here touches the filesystem through fs_locations.guarded, so a
    # network drive that has stopped answering is reported, not waited on.

    def browse_directory(
        self, path: str | None = None, *, show_hidden: bool = False
    ) -> DirectoryListing:
        """The folders inside `path` (the home folder when omitted), plus
        places to start from. Folders only: this is for picking a location,
        not for looking at files."""
        if path and fs_locations.looks_like_network_address(path):
            raise ValidationError(_NETWORK_ADDRESS_HELP)
        target = fs_locations.normalise(path or "~")
        try:
            raw, truncated = fs_locations.guarded(
                f"browse:{target}",
                fs_locations.list_subdirectories,
                target,
                show_hidden=show_hidden,
            )
        except FileNotFoundError:
            raise NotFoundError(f"Folder '{target}' not found") from None
        except NotADirectoryError:
            raise ValidationError(f"'{target}' is not a folder") from None
        except PermissionError:
            raise ValidationError(f"Permission denied: can't open '{target}'") from None
        except fs_locations.Unresponsive:
            raise ValidationError(_not_responding(target)) from None
        here = Path(target)
        # A root (`/`, `C:/`) has no parent; `Path` knows that on every OS.
        parent = None if here.parent == here else here.parent.as_posix()
        return DirectoryListing(
            path=target,
            parent=parent,
            entries=[DirectoryEntry(name=n, path=p) for n, p in raw],
            truncated=truncated,
            locations=self._locations(),
            hint=fs_locations.platform_hint(),
        )

    def create_folder(self, parent: str, name: str) -> str:
        """Create `name` inside `parent` and return its path."""
        if not name or name in (".", "..") or "/" in name or "\\" in name:
            raise ValidationError("A folder name can't be empty or contain slashes.")
        folder = fs_locations.normalise(os.path.join(parent, name))
        self._store.refuse_tracked_place(folder)
        try:
            fs_locations.guarded(f"mkdir:{folder}", os.mkdir, folder)
        except FileExistsError:
            raise AlreadyExistsError(f"'{folder}' already exists") from None
        except FileNotFoundError:
            raise NotFoundError(f"Folder '{parent}' not found") from None
        except PermissionError:
            raise ValidationError(
                f"Permission denied: can't create a folder in '{parent}'"
            ) from None
        except fs_locations.Unresponsive:
            raise ValidationError(_not_responding(parent)) from None
        return folder

    def _locations(self) -> list[StorageLocation]:
        """Places to start browsing from. Free space is read for local places
        only: asking a network drive can take as long as its timeout, and a
        list of places must come back at once. (`inspect_path` reads it for the
        one location actually chosen.)"""

        drives = fs_locations.mounted_drives()
        places = [
            ("Project", fs_locations.normalise(str(self._store._root)), "project"),
            ("Home", fs_locations.normalise("~"), "home"),
            *((d.label, d.path, "drive") for d in drives),
        ]
        network = {d.path: d.source for d in drives if d.network}

        def room(place: tuple[str, str, str]) -> tuple[int | None, int | None]:
            _, path, kind = place
            if kind == "drive" and path in network:
                return None, None
            try:
                return fs_locations.guarded(
                    f"room:{path}", fs_locations.disk_usage, path
                )
            except fs_locations.Unresponsive:
                return None, None

        # All at once: one drive that is slow to wake holds up no other.
        with ThreadPoolExecutor(max_workers=8) as pool:
            rooms = list(pool.map(room, places))
        return [
            StorageLocation(
                label,
                path,
                kind,
                free,
                total,
                network=kind == "drive" and path in network,
                source=network.get(path) if kind == "drive" else None,
            )
            for (label, path, kind), (free, total) in zip(places, rooms, strict=True)
        ]

    def inspect_path(self, path: str) -> PathInspection:
        """Everything adding `path` as a volume would involve. The rules that
        block an add are decided here, and `add_volume` enforces the same
        ones, so what the form previews is what happens."""
        if fs_locations.looks_like_network_address(path):
            return self._blocked(path, _NETWORK_ADDRESS_HELP)
        sc = self._config.store_config
        # Resolved exactly as the store will resolve the configured path: a
        # relative path is under the project root, and whether the volume counts
        # as inside the project is the store's own rule.
        candidate = VolumeConfig(name="_candidate", path=_prepare_path(path))
        shown = fs_locations.normalise(str(self._store._resolve_path(candidate)))
        root = Path(shown)
        project = Path(fs_locations.normalise(str(self._store._root)))
        inside_project = self._store._inside_project(candidate)
        is_network = fs_locations.is_network_path(shown)
        try:
            facts = fs_locations.guarded(f"inspect:{shown}", _fs_facts, root, project)
        except fs_locations.Unresponsive:
            return self._blocked(shown, _not_responding(shown), is_network=is_network)

        existing = next(
            (
                n
                for n, v in sc.volumes.items()
                if fs_locations.normalise(str(self._store._resolve_path(v))) == shown
            ),
            None,
        )
        marker = facts.marker
        marker_volume = next(
            (n for n, v in sc.volumes.items() if marker and v.id == marker), None
        )

        problems: list[str] = []
        warnings: list[str] = []
        if facts.exists and not facts.is_dir:
            problems.append(f"'{shown}' is a file, not a folder.")
        if self._store.tracked_place_of(shown) is not None:
            problems.append(
                f"'{shown}' is in or around a tracked folder: Civex only reads "
                "those, so it can't keep its own files there."
            )
        if existing is not None:
            problems.append(f"That folder is already the volume '{existing}'.")
        elif marker_volume is not None:
            problems.append(
                f"This is the drive of volume '{marker_volume}'. Plug in a different "
                "drive, or use that volume."
            )
        if not facts.writable:
            problems.append(
                f"Civex can't write to '{facts.anchor}'."
                if facts.exists
                else f"Civex can't create this folder: '{facts.anchor}' isn't writable."
            )
        if not facts.exists:
            warnings.append(
                "This folder doesn't exist yet, so Civex will create it."
                + (
                    ""
                    if inside_project
                    else " If it should be on a removable or network drive, check the "
                    "drive is connected first: otherwise the folder is created on "
                    "this computer's own disk."
                )
            )
        if marker and marker_volume is None:
            warnings.append(
                "This folder carries the identity of a Civex volume from another "
                "project. That identity is kept."
            )
        if facts.has_data and not marker:
            warnings.append(
                "This folder already holds Civex files. They become available through "
                "this volume."
            )
        if is_network:
            warnings.append(
                "This is a network location. It can be slow, and its files become "
                "unavailable if the connection drops: Civex marks the volume offline "
                "while it isn't responding."
            )
        elif facts.same_disk and not inside_project:
            warnings.append(
                "This is on the same disk as the project, so it won't protect the "
                "files if that disk fails or is unplugged."
            )
        return PathInspection(
            path=shown,
            exists=facts.exists,
            is_dir=facts.is_dir,
            writable=facts.writable,
            will_create=not facts.exists,
            inside_project=inside_project,
            same_disk_as_project=facts.same_disk,
            free_bytes=facts.free,
            total_bytes=facts.total,
            existing_volume=existing,
            marker_volume=marker_volume,
            has_civex_data=facts.has_data,
            problems=problems,
            warnings=warnings,
            is_network=is_network,
        )

    @staticmethod
    def _blocked(
        path: str, problem: str, *, is_network: bool = False
    ) -> PathInspection:
        """An inspection that stops at one problem, for a location that can't
        be examined at all."""
        return PathInspection(
            path=path,
            exists=False,
            is_dir=False,
            writable=False,
            will_create=False,
            inside_project=False,
            same_disk_as_project=None,
            free_bytes=None,
            total_bytes=None,
            existing_volume=None,
            marker_volume=None,
            has_civex_data=False,
            problems=[problem],
            warnings=[],
            is_network=is_network,
        )


_NETWORK_ADDRESS_HELP = (
    "That looks like a network address. Civex uses network drives that are already "
    "mounted on this computer: mount it first (for example under /mnt on Linux, or "
    "map it to a drive letter on Windows), then choose the mounted folder."
)


def _not_responding(path: str) -> str:
    return (
        f"'{path}' isn't responding. If it is a network drive, check the "
        "connection and try again."
    )


@dataclass
class _FsFacts:
    exists: bool
    is_dir: bool
    writable: bool
    anchor: Path
    free: int | None
    total: int | None
    same_disk: bool | None
    marker: str | None
    has_data: bool


def _fs_facts(root: Path, project: Path) -> _FsFacts:
    """Everything `inspect_path` needs to read from the disk, gathered in one
    call so it can be run under a single time limit."""
    from civex.repositories.local.file_store import _read_marker

    exists = root.exists()
    is_dir = root.is_dir()
    anchor = fs_locations.nearest_existing(str(root))
    free, total = fs_locations.disk_usage(str(root))
    try:
        same_disk: bool | None = os.stat(anchor).st_dev == os.stat(project).st_dev
    except OSError:
        same_disk = None
    has_data = False
    if is_dir:
        try:
            has_data = (root / "manifest.jsonl").is_file() or any(
                len(p.name) == 2 and p.is_dir() for p in root.iterdir()
            )
        except OSError:
            has_data = False
    return _FsFacts(
        exists=exists,
        is_dir=is_dir,
        writable=os.access(anchor, os.W_OK | os.X_OK),
        anchor=anchor,
        free=free,
        total=total,
        same_disk=same_disk,
        marker=_read_marker(root) if is_dir else None,
        has_data=has_data,
    )
