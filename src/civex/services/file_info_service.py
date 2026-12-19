"""Where a file's content is stored and what uses it."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable

from civex.domain.dtos import (
    RecordUse,
    CollectionStorage,
    CollectionUse,
    CollectionVolumeShare,
    FileInfo,
    VolumeSurplus,
)
from civex.domain.exceptions import NotFoundError
from civex.repositories.protocols import (
    DatasetRepository,
    ObjectStore,
    FileReferenceRepository,
)


# How many of the records using a file its info names (the count is exact).
RECORD_USES_SHOWN = 200


class FileInfoService:
    def __init__(
        self,
        store: ObjectStore,
        refs: FileReferenceRepository,
        datasets: DatasetRepository,
    ) -> None:
        self._store = store
        self._refs = refs
        self._datasets = datasets
        # Whether files on no drive here can come from a server (set by
        # `build_local_context`): they are then "only on the server", not
        # missing.
        self.files_from_server: Callable[[], bool] = lambda: False
        # Names live records and the records above them (set by
        # `build_local_context`, from RecordService).
        self.describe_records: Callable[[list[uuid.UUID]], list[RecordUse]] = (
            lambda ids: []
        )

    def records_using(self, shas: Iterable[str]) -> dict[str, list[str]]:
        """For each of these files, the ids of the live records that use it."""
        return {
            sha: sorted(str(r) for r in ids)
            for sha, ids in self._refs.records_using(shas).items()
        }

    def surplus_by_volume(self) -> dict[str, VolumeSurplus]:
        """For each volume, how much of what it holds no collection uses: files
        nothing uses (reclaimable) and files kept only for workflow run history.
        Volumes that hold no such files are absent."""
        return {
            volume: VolumeSurplus(*counts)
            for volume, counts in self._refs.surplus_by_volume().items()
            if any(counts)
        }

    def collection_storage(self, collection_id: str) -> CollectionStorage:
        """Which volumes hold a collection's files, and how much each holds
        (largest first), read from the catalog. A volume that isn't reachable
        is still listed, with its state, since its files are still the
        collection's."""
        return self.all_collection_storage([collection_id])[collection_id]

    def all_collection_storage(
        self, collection_ids: list[str] | None = None
    ) -> dict[str, CollectionStorage]:
        """The same for several collections (all, if none are named), in a few
        queries. A collection with no files is still answered, with none."""
        found = self._refs.volume_breakdowns(collection_ids)
        status: dict[str, tuple[str, bool]] = {}  # a volume's state, asked once

        def state(volume: str) -> tuple[str, bool]:
            if volume not in status:
                s = self._store.volume_status(volume)
                status[volume] = (s.state, s.reachable)
            return status[volume]

        out = {}
        elsewhere = "server" if self.files_from_server() else "missing"
        for cid in collection_ids if collection_ids is not None else list(found):
            total, rows = found.get(cid, (0, []))
            shares = [
                CollectionVolumeShare(
                    volume=volume,
                    files=files,
                    bytes=size,
                    shared_files=shared,
                    shared_bytes=shared_size,
                    state=state(volume)[0],
                    available=state(volume)[1],
                )
                for volume, files, size, shared, shared_size in sorted(
                    rows, key=lambda r: -r[2]
                )
            ]
            out[cid] = CollectionStorage(
                collection_id=cid,
                files=total,
                bytes=sum(s.bytes for s in shares),
                volumes=shares,
                unlocated_files=max(total - sum(s.files for s in shares), 0),
                unlocated_place=elsewhere,
            )
        return out

    def info(self, sha256: str) -> FileInfo:
        """Every place the content is, its size, and the records, collections
        workflow runs and releases that use it. Raises NotFoundError for content that is
        neither stored anywhere nor used by anything."""
        copies = self._store.copies_of(sha256)
        pointing = self._refs.copy_users([sha256])
        for copy in copies:
            copy.records = len(pointing.get((sha256, copy.volume), ()))
        by_collection, jobs, deleted = self._refs.usage(sha256)
        releases = self._refs.releases_using([sha256]).get(sha256, [])
        if (
            not copies
            and not by_collection
            and not jobs
            and not deleted
            and not releases
        ):
            raise NotFoundError(f"No file with hash {sha256} is stored or used.")

        collections = []
        for dataset_id, records in by_collection.items():
            dataset = (
                self._datasets.get_by_id(
                    dataset_id,
                    include_deleted=True,
                    with_count=False,
                )
                if dataset_id is not None
                else None
            )
            collections.append(
                CollectionUse(
                    id=str(dataset_id) if dataset_id else "",
                    name=dataset.name if dataset else None,
                    records=records,
                )
            )
        collections.sort(key=lambda c: (c.name or "").casefold())
        users = self._refs.records_using([sha256]).get(sha256, set())
        uses = self.describe_records(sorted(users, key=str)[:RECORD_USES_SHOWN])
        uses.sort(key=lambda u: [*u.trail, u.name])
        return FileInfo(
            sha256=sha256,
            size=self._store.size_of(sha256),
            copies=copies,
            records=sum(by_collection.values()),
            jobs=jobs,
            collections=collections,
            uses=uses,
            deleted_records=deleted,
            releases=releases,
        )
