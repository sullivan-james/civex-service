r"""Saving files as records: the files half of `civex.save_records`.

Each file goes in a file field of a record. The record is found by a key in the
file's name (`filename_pattern` has one capture group; the captured text is
compared with the record's `match_on` field, "01" and "1" being the same
number), or, with `if_exists: add_new`, every file simply makes a new record.

A `file_list` field holds a list: the file is added to it (once) on a record
that has one, and is the whole list of a new record. A `file` field holds the
file itself, replacing any there. Two files in one run whose keys come out the
same would each be attached to the same record, the later replacing the earlier,
silently; that is almost always a pattern that reads too little of the name
(`sel_(\d{2})` takes "14" from selection 149 and from selection 14), so none of
them is attached: they are listed (`ambiguous`), and nothing wrong is written.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from civex.domain import filename_extract
from civex.domain.exceptions import CivexError
from civex.workflows.builtins._host import context_dataset_name, schema_dict
from civex.workflows.workflow_context import WorkflowContext

from civex.domain.file_refs import (
    accepted_extensions,
    extension_of,
    pattern_extensions,
)
from civex.workflows.builtins._refusals import GONE, refused
from civex.workflows.not_saved import NotSaved

log = logging.getLogger(__name__)

#: Records named in `records_saved` at most; the counts stay exact.
MAX_RECORD_IDS = 200

#: What a file does when a record with its key already exists.
UPDATE, SKIP, ADD_NEW = "update", "skip", "add_new"


def _normalise(key: str) -> str:
    """A captured key as the record's field is compared: "01" -> "1", so an
    integer field matches; anything else is left as it is."""
    try:
        return str(int(key))
    except ValueError:
        return key


def compile_pattern(pattern: str) -> re.Pattern[str]:
    """The pattern that takes a key out of a file name (one capture group), or
    ValueError saying what is wrong with it."""
    try:
        pat = re.compile(pattern)
    except re.error as e:
        raise ValueError(f"Invalid pattern '{pattern}': {e}")
    if pat.groups < 1:
        raise ValueError(
            f"Pattern '{pattern}' has no capture group -- it must have "
            "one, e.g. '(\\d+)', to take the key out of a file name."
        )
    return pat


def key_of(pat: re.Pattern[str], filename: str) -> str | None:
    """The key a file's name holds, as a record's field is compared; None when
    the pattern doesn't match."""
    found = pat.search(filename)
    return _normalise(filename_extract.captured(found)) if found else None


def record_for_key(
    ctx: WorkflowContext,
    dataset_name: str,
    schema_name: str,
    parent_id: str,
    key_field: str,
    key_value: str,
) -> dict[str, Any] | None:
    """The record of the kind (inside `parent_id`) whose `key_field` is the key."""
    found = ctx.find_records(
        dataset_name,
        schema_name=schema_name,
        parent_record_id=parent_id,
        filters=[f"{key_field}={key_value}"],
        limit=1,
    )
    return next((r.to_dict() for r in found), None)


def preview_files(
    ctx: WorkflowContext,
    names: list[str],
    *,
    schema_name: str,
    match_on: str,
    pattern: str,
    dataset: str = "",
    parent_record_id: str = "",
) -> list[dict[str, Any]]:
    """What Attach files would do with files of these names, without doing it:
    for each, the key its name holds and the record it would go to (None: a new
    record, or none when the pattern doesn't match)."""
    dataset_name = dataset or context_dataset_name(ctx)
    parent_id = parent_record_id or str(ctx.get_context_record().id)
    pat = compile_pattern(pattern)
    out: list[dict[str, Any]] = []
    for name in names:
        key = key_of(pat, name)
        record = (
            record_for_key(ctx, dataset_name, schema_name, parent_id, match_on, key)
            if key is not None
            else None
        )
        out.append(
            {
                "name": name,
                "key": key,
                "record_id": record["id"] if record else None,
                "record_name": (record.get("natural_name") if record else None),
            }
        )
    return out


def _with_file(current: Any, ref: dict[str, Any]) -> list[Any]:
    """A `file_list` value with `ref` added, unless the same content is there
    already (a run over the same files again changes nothing). A lone file
    stored before lists were enforced is read as a list of one."""
    files = current if isinstance(current, list) else [current] if current else []
    if any(isinstance(f, dict) and f.get("sha256") == ref.get("sha256") for f in files):
        return files
    return [*files, ref]


def save_files(
    ctx: WorkflowContext,
    files: list[dict[str, Any]],
    *,
    schema_name: str,
    dataset: str,
    parent_record_id: str,
    file_field: str,
    if_exists: str,
    pattern: str,
    key_field: str,
) -> dict[str, Any]:
    dataset_name = dataset or context_dataset_name(ctx)
    parent_id = parent_record_id or str(ctx.get_context_record().id)

    pat = compile_pattern(pattern) if pattern else None
    matching = if_exists != ADD_NEW
    if matching and (pat is None or not key_field):
        raise ValueError(
            "To match files to records, say which field to match on (match_on) "
            "and which part of the file name holds the key (filename_pattern)."
        )

    log.info(
        "Saving %d file(s) -> %s.%s%s",
        len(files),
        schema_name,
        file_field,
        f" matched by '{pattern}'" if matching else " (each a new record)",
    )

    field = next(
        (f for f in schema_dict(ctx, schema_name)["fields"] if f["name"] == file_field),
        None,
    )
    field_type = field["dtype"] if field else None
    if field_type not in ("file", "file_list"):
        raise ValueError(
            f"'{file_field}' is not a file field of '{schema_name}'"
            + (f" (it is {field_type})" if field_type else "")
        )
    as_list = field_type == "file_list"

    # A file of a type this step doesn't take (its field's `accept`, or the
    # extension its pattern ends in) is passed over without a warning: in a
    # drop of photos, PDFs and CSV files, each saving step takes its own.
    takes = [
        exts
        for exts in (
            accepted_extensions(
                ((field or {}).get("restrictions") or {}).get("accept")
            ),
            pattern_extensions(pattern) if pat is not None else set(),
        )
        if exts
    ]
    not_for_step = [
        ref
        for ref in files
        if any(extension_of(ref.get("filename", "")) not in exts for exts in takes)
    ]
    if not_for_step:
        log.info(
            "%d file(s) not for this step (it takes %s)",
            len(not_for_step),
            ", ".join(f".{e}" for e in sorted(set.intersection(*takes))) or "none",
        )
        passed = {id(ref) for ref in not_for_step}
        files = [ref for ref in files if id(ref) not in passed]

    created = updated = unchanged = 0
    unmatched: list[str] = []
    ambiguous: list[str] = []
    skipped_rows: list[str] = []
    not_saved = NotSaved()
    records_saved: list[dict[str, str]] = []

    by_key: dict[str, list[str]] = {}
    if pat is not None and matching:
        for ref in files:
            name = ref.get("filename", "")
            key = key_of(pat, name)
            if key is not None:
                by_key.setdefault(key, []).append(name)

    def create(ref: dict[str, Any], key_value: str | None) -> bool:
        data: dict[str, Any] = {file_field: [ref] if as_list else ref}
        if key_value is not None and key_field:
            try:
                typed: Any = int(key_value)
            except ValueError:
                typed = key_value
            data = {key_field: typed, **data}
        name = ref.get("filename", "?")
        try:
            child = ctx.create_record(
                dataset_name, schema_name, data, context_record_id=parent_id
            ).to_dict()
        except CivexError as e:
            if not refused(e):
                raise
            log.warning("  x cannot create %s from '%s': %s", schema_name, name, e)
            unmatched.append(f"{name} (not saved: {e})")
            not_saved.add(f"refused: {e}", name)
            return False
        log.info("  created '%s' -> %s %s", name, schema_name, child["id"][:8])
        records_saved.append({"id": child["id"], "action": "created"})
        return True

    for ref in files:
        filename = ref.get("filename", "")
        if not matching:
            m = pat.search(filename) if pat is not None else None
            created += create(ref, _normalise(m.group(1)) if m else None)
            continue
        assert pat is not None
        m = pat.search(filename)
        if not m:
            log.warning("Pattern did not match filename '%s'", filename)
            unmatched.append(filename)
            not_saved.add(f"no name matched `{pattern}`", filename)
            continue
        key_value = _normalise(m.group(1))
        clashing = by_key.get(key_value, [])
        if len(clashing) > 1:
            others = [n for n in clashing if n != filename]
            log.warning(
                "Skipped '%s': key %s is also the key of %d other file(s)",
                filename,
                key_value,
                len(others),
            )
            ambiguous.append(
                f"{filename} (key {key_value} is also in: {', '.join(others)})"
            )
            not_saved.add("another file has the same key", filename)
            continue

        found_record = record_for_key(
            ctx, dataset_name, schema_name, parent_id, key_field, key_value
        )
        existing = [found_record] if found_record else []
        if not existing:
            created += create(ref, key_value)
            continue
        child = existing[0]
        if if_exists == SKIP:
            skipped_rows.append(
                f"{filename}: {schema_name} with {key_field} {key_value} already "
                "exists, left as it is"
            )
            not_saved.add(
                f"a {schema_name} with that {key_field} already exists, left as it is",
                filename,
            )
            continue
        try:
            # Only the file field: the record's other values stay as they are now.
            value: Any = ref
            if as_list:
                value = _with_file(child["data"].get(file_field), ref)
            after = ctx.patch_record(child["id"], {file_field: value}).to_dict()
            if after.get("updated_at") == child.get("updated_at"):
                unchanged += 1
                records_saved.append({"id": child["id"], "action": "unchanged"})
            else:
                updated += 1
                records_saved.append({"id": child["id"], "action": "updated"})
        except CivexError as e:
            # A schema restriction violation, or the matched record being
            # deleted concurrently, reports this one file rather than aborting
            # the whole job.
            if not refused(e, GONE):
                raise
            log.warning("  x cannot update %s %s: %s", schema_name, child["id"][:8], e)
            unmatched.append(f"{filename} (could not update record: {e})")
            not_saved.add(f"could not update the record: {e}", filename)

    log.info(
        "Done: %d created, %d updated, %d unchanged, %d not saved, %d ambiguous"
        ", %d not for this step",
        created,
        updated,
        unchanged,
        len(unmatched),
        len(ambiguous),
        len(not_for_step),
    )
    return {
        "created": created,
        "updated": updated,
        "unchanged": unchanged,
        "skipped": len(unmatched) + len(ambiguous) + len(skipped_rows),
        "skipped_rows": skipped_rows,
        "unmatched": unmatched,
        "ambiguous": ambiguous,
        "not_saved": not_saved.to_list(),
        "not_for_step": len(not_for_step),
        "records_saved": records_saved[:MAX_RECORD_IDS],
    }
