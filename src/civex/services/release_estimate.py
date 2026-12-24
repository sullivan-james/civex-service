"""What a release of a scope would hold, about: from a sample of its records.

`ReleaseService.plan` walks every record (the bundle's own walk), which is
exact and what publishing uses, but at millions of records it reads every
record and keeps every cited file in memory. A person choosing what to
release wants "about" figures while they choose: `estimate` reads a fixed
number of records (`sample`), applies the release's rules to them as the
release would, and scales what it saw by the records in scope. When the
scope has no more records than the sample, every record is read and the
figures are exact (`estimated` false).

What it reads: the records in scope are counted from the catalog (one grouped
count); the sample is a slice of record ids in id order from a random point
(ids are random, so the slice is a random sample without the full scan an
`ORDER BY random()` costs), read in pages. A query's records come from the
record service's own listing, the first `sample` it gives.

Distinct files are counted within the sample and scaled, so files shared by
many records are counted more than once when the sample is a part; the
largest file is the largest seen. The records above chosen ones, and with
`below` those beneath, are not counted (the exact plan counts them).
"""

from __future__ import annotations

import random
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from civex.domain.chunks import chunks
from civex.domain import bundle as spec
from civex.domain import permissions
from civex.domain import release as rules
from civex.domain.file_types import kind_of
from civex.domain.release import ReleaseScope
from civex.domain.release_rules import ReleaseRules, fit_advice

DEFAULT_SAMPLE = 20_000
MAX_SAMPLE = 100_000
_PAGE = 500


@dataclass
class ReleaseEstimate:
    """About what a release of a scope would hold. Counts and bytes are scaled
    from the sample (exact when `estimated` is false)."""

    estimated: bool
    sampled: int
    records: int
    collections: dict[str, int] = field(default_factory=dict)
    files: int = 0
    file_bytes: int = 0
    omitted_files: int = 0
    omitted_bytes: int = 0
    omitted_by_kind: dict[str, dict[str, int]] = field(default_factory=dict)
    omitted_by_reason: dict[str, int] = field(default_factory=dict)
    kept_by_kind: dict[str, dict[str, int]] = field(default_factory=dict)
    # "kind.field" -> {files, bytes}: what each file field carries, and what
    # the rules leave out of it (a field left out altogether counts here).
    kept_by_field: dict[str, dict[str, int]] = field(default_factory=dict)
    omitted_by_field: dict[str, dict[str, int]] = field(default_factory=dict)
    largest_file: int = 0
    fit: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class _Seen:
    """What the sample holds, before scaling."""

    records: int = 0
    collections: dict[str, int] = field(default_factory=dict)
    kept: dict[str, int] = field(default_factory=dict)  # sha -> size
    omitted: dict[str, int] = field(default_factory=dict)
    kept_by_kind: dict[str, dict[str, int]] = field(default_factory=dict)
    omitted_by_kind: dict[str, dict[str, int]] = field(default_factory=dict)
    omitted_by_reason: dict[str, int] = field(default_factory=dict)
    kept_by_field: dict[str, dict[str, int]] = field(default_factory=dict)
    omitted_by_field: dict[str, dict[str, int]] = field(default_factory=dict)
    _field_seen: set[tuple[str, str, bool]] = field(default_factory=set)
    largest: int = 0

    def add(
        self,
        kind: str,
        collection: str,
        data: dict[str, Any],
        ruled: ReleaseRules | None,
    ) -> None:
        self.records += 1
        self.collections[collection] = self.collections.get(collection, 0) + 1
        data = spec.plain_data(data)
        left: list[Any] = []
        applied = data
        if ruled is not None:
            applied, left = ruled.apply(data, kind, "")
        # Left out and listed in the release (as the exact plan counts them).
        for o in left:
            self.omitted_by_reason[o.reason] = (
                self.omitted_by_reason.get(o.reason, 0) + 1
            )
            if o.sha256 not in self.omitted:
                self.omitted[o.sha256] = o.size
                _add(self.omitted_by_kind, kind_of(o.filename), o.size)
        for key, value in data.items():
            refs = spec.file_refs({key: value})
            if not refs:
                continue
            kept = {r["sha256"] for r in spec.file_refs({key: applied.get(key)})}
            name = f"{kind}.{key}"
            for ref in refs:
                sha, size = ref["sha256"], _size(ref)
                stays = sha in kept
                if (name, sha, stays) not in self._field_seen:
                    self._field_seen.add((name, sha, stays))
                    _add(
                        self.kept_by_field if stays else self.omitted_by_field,
                        name,
                        size,
                    )
                if stays and sha not in self.kept:
                    self.kept[sha] = size
                    _add(
                        self.kept_by_kind, kind_of(str(ref.get("filename") or "")), size
                    )
                    self.largest = max(self.largest, size)


def estimate(
    scope: ReleaseScope,
    *,
    sample: int,
    perms: permissions.Permissions,
    collections: Callable[[], dict[uuid.UUID, str]],
    structure: Callable[[], dict[str, Any]],
    repo: Any,
    query_sample: Callable[[Any, int], tuple[int, list[Any]]] | None,
    max_bytes: int | None = None,
    max_file_bytes: int | None = None,
    check_fit: bool = False,
    seed: int | None = None,
) -> ReleaseEstimate:
    sample = max(1, min(int(sample), MAX_SAMPLE))
    names = collections()
    readable = {cid: n for cid, n in names.items() if perms.can(permissions.READ, cid)}
    seen = _Seen()
    ruled = scope.rules
    if scope.query is not None:
        if query_sample is None:
            raise NotImplementedError("This project cannot sample a query")
        total, records = query_sample(scope.query, sample)
        for r in records:
            seen.add(
                r.schema_name,
                readable.get(r.dataset_id, str(r.dataset_id)),
                r.data or {},
                ruled,
            )
        per = None
    else:
        if scope.collections:
            by_name = {n: cid for cid, n in readable.items()}
            missing = [n for n in scope.collections if n not in by_name]
            if missing:
                from civex.domain.exceptions import NotFoundError

                raise NotFoundError(f"Collection '{missing[0]}' not found")
            chosen: list[uuid.UUID] | None = [by_name[n] for n in scope.collections]
        else:
            chosen = list(readable) if len(readable) < len(names) else None
        ids: list[uuid.UUID] | None = None
        if scope.records is not None:
            ids = []
            for raw in dict.fromkeys(scope.records):
                try:
                    ids.append(uuid.UUID(str(raw)))
                except ValueError:
                    continue
        per = repo.records_per_collection(chosen, ids)
        per = {cid: n for cid, n in per.items() if cid in readable}
        total = sum(per.values())
        rng = random.Random(seed)
        if ids is not None:
            picked = [str(i) for i in ids]
            if len(picked) > sample:
                picked = rng.sample(picked, sample)
        else:
            pivot = uuid.UUID(int=rng.getrandbits(128))
            picked = repo.sample_ids(chosen, sample, pivot)
        _read_rows(repo, picked, structure(), readable, ruled, seen)
    scale = (total / seen.records) if seen.records and total > seen.records else 1.0
    out = ReleaseEstimate(
        estimated=scale != 1.0,
        sampled=seen.records,
        records=total,
        collections=(
            {readable.get(cid, str(cid)): n for cid, n in sorted(per.items(), key=str)}
            if per is not None
            else {k: _up(v, scale) for k, v in sorted(seen.collections.items())}
        ),
        files=_up(len(seen.kept), scale),
        file_bytes=_up(sum(seen.kept.values()), scale),
        omitted_files=_up(len(seen.omitted), scale),
        omitted_bytes=_up(sum(seen.omitted.values()), scale),
        omitted_by_kind=_scaled(seen.omitted_by_kind, scale),
        omitted_by_reason={k: _up(v, scale) for k, v in seen.omitted_by_reason.items()},
        kept_by_kind=_scaled(seen.kept_by_kind, scale),
        kept_by_field=_scaled(seen.kept_by_field, scale),
        omitted_by_field=_scaled(seen.omitted_by_field, scale),
        largest_file=seen.largest,
    )
    if check_fit:
        out.fit = fit_advice(
            out.kept_by_kind, out.largest_file, max_bytes, max_file_bytes
        )
    return out


def _read_rows(
    repo: Any,
    ids: list[str],
    structure: dict[str, Any],
    readable: dict[uuid.UUID, str],
    ruled: ReleaseRules | None,
    seen: _Seen,
) -> None:
    """Stored rows (keyed by field id) read as the release reads them (by
    field name), a page at a time."""
    kinds = {str(s["id"]): str(s["name"]) for s in structure.get("schemas") or []}
    fields = {
        sid: {fid: name for name, fid in by_name.items()}
        for sid, by_name in rules.stored_fields(structure).items()
    }
    by_id = {str(cid): n for cid, n in readable.items()}
    for part in chunks(ids, _PAGE):
        for _, cid, sid, _, data in repo.stored_rows(part):
            collection = by_id.get(cid)
            if collection is None:
                continue  # a collection the caller cannot read
            names = fields.get(sid, {})
            named = {names[k]: v for k, v in (data or {}).items() if k in names}
            seen.add(kinds.get(sid, ""), collection, named, ruled)


def _add(into: dict[str, dict[str, int]], key: str, size: int) -> None:
    row = into.setdefault(key, {"files": 0, "bytes": 0})
    row["files"] += 1
    row["bytes"] += size


def _up(n: int, scale: float) -> int:
    return n if scale == 1.0 else int(round(n * scale))


def _scaled(rows: dict[str, dict[str, int]], scale: float) -> dict[str, dict[str, int]]:
    return {
        k: {"files": _up(v["files"], scale), "bytes": _up(v["bytes"], scale)}
        for k, v in sorted(rows.items())
    }


def _size(ref: dict[str, Any]) -> int:
    try:
        return int(ref.get("size") or 0)
    except (TypeError, ValueError):
        return 0
