"""The rules a project holds whatever made the change.

A person's edit on one machine is checked by the service that makes it: a
collection can't drop a schema it still has records of, a unique key can't be
set while records share it, a naming template can only use fields that exist.
A change from another device was checked on *that* device, against what it
held then; by the time an authority takes it, other changes may have gone in
(the field the template uses was renamed elsewhere, a duplicate was added).
So the authority asks these rules again about whatever the change touched,
after writing it and before keeping it, and refuses it if the project would no
longer be one a single machine could hold.

The rules are the ones the services enforce on an edit, stated about a state
rather than a step: they are checked here, never re-implemented elsewhere.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any

from civex.domain import units
from civex.domain.dtos import SchemaDTO
from civex.domain.field_descriptors import COMPUTED_DTYPES
from civex.domain.exceptions import ValidationError
from civex.domain.templating import referenced_names
from civex.repositories.protocols import RecordRepository
from civex.services.schema_service import SchemaService

# Names a template may use without a field of that name.
_RECORD_BUILTINS = frozenset({"schema", "id"})
_FILE_BUILTINS = _RECORD_BUILTINS | {"ext"}


class ProjectRules:
    def __init__(
        self,
        schemas: SchemaService,
        records: RecordRepository,
    ) -> None:
        self._schemas = schemas
        self._records = records

    def check(self, touched: Iterable[tuple[str, uuid.UUID]]) -> None:
        """Raise ValidationError, saying what would be wrong, if what these
        things are now breaks a rule. `touched` is (kind, id) of what changed.

        Whether records still differ on a uniqueness key is asked only of a
        schema whose rules may have changed (kind "keys", or a field of it, or
        a schema change that does not say what it left alone): a record's own
        key is judged as it is written (`RecordService.check_incoming`), so
        there is nothing to ask again of the schema's records for a rename."""
        schema_ids: set[uuid.UUID] = set()
        keyed: set[uuid.UUID] = set()
        record_ids: set[uuid.UUID] = set()
        for kind, thing in touched:
            if kind == "record":
                record_ids.add(thing)
            if kind == "schema":
                schema_ids.add(thing)
            elif kind == "keys":
                schema_ids.add(thing)
                keyed.add(thing)
            elif kind == "field":
                found = self._schemas.find_fields({thing}).get(thing)
                if found is not None:
                    schema_ids.add(found[0].schema_id)
                    keyed.add(found[0].schema_id)
        for schema_id in list(schema_ids):
            schema = self._schemas.get_by_id(schema_id, include_deleted=True)
            if schema is not None:
                # Templates below it can use its fields.
                below = {d.id for d, _ in self._schemas.descendants(schema)}
                schema_ids |= below
                if schema_id in keyed:
                    keyed |= below
        for schema_id in schema_ids:
            schema = self._schemas.get_by_id(schema_id, include_deleted=True)
            if schema is not None and schema.deleted_at is None:
                self._check_schema(schema, duplicates=schema_id in keyed)
        # A record is in its parent's collection. A move brings a tree whole,
        # but a record added beneath one of them here meanwhile is not in it.
        if record_ids and self._records.dataset_mismatches(list(record_ids)):
            raise ValidationError(
                "A record would be in another collection than the record it "
                "sits under (something was added beneath it on the server "
                "meanwhile)"
            )

    def check_structure_state(
        self, kind: str, entity_id: uuid.UUID, state: dict[str, Any]
    ) -> None:
        """A device's kind of record or field, judged before it is written by
        the rules an edit here meets: its values (`SchemaService.check_state`)
        and, for a field this server holds, the unit lock
        (`SchemaService.check_unit_lock`) against the values this server
        holds, which a device that holds only some collections can't see all
        of."""
        self._schemas.check_state(kind, state)
        if kind != "field":
            return
        found = self._schemas.find_fields({entity_id}).get(entity_id)
        if found is not None:
            self._schemas.check_unit_lock(found[0], state.get("restrictions"))

    def units_moved(self, had: dict[uuid.UUID, Any]) -> tuple[uuid.UUID, str] | None:
        """Values a device set under each field's restrictions as it had them
        (`had`, field id -> restrictions): the first field whose unit here
        differs from that (`units.unit_changes`, the lock's one rule: a unit
        given here to a field that had none does not), with why. Nothing
        stored is converted, so such a value is never taken under this
        server's unit."""
        found = self._schemas.find_fields(set(had))
        for fid, was in had.items():
            if fid not in found:
                continue
            field = found[fid][0]
            if field.dtype in COMPUTED_DTYPES:
                continue
            if units.unit_changes(was, field.restrictions):
                return fid, units.moved_message(
                    field.display_name, was, field.restrictions
                )
        return None

    def _check_schema(self, schema: SchemaDTO, duplicates: bool = True) -> None:
        names = {rf.field.name for rf in self._schemas.collect_fields(schema)}
        if schema.display_template:
            missing = _missing(schema.display_template, names, _RECORD_BUILTINS)
            if missing:
                raise ValidationError(
                    f"The record name of '{schema.name}' would use "
                    f"{_listed(missing)}, which it no longer has"
                )
        for field in schema.fields:
            template = (field.restrictions or {}).get("filename_template")
            if isinstance(template, str) and template:
                missing = _missing(template, names, _FILE_BUILTINS)
                if missing:
                    raise ValidationError(
                        f"The file names of '{schema.name}.{field.name}' would use "
                        f"{_listed(missing)}, which it no longer has"
                    )
        own = {str(f.id) for f in schema.fields}
        for key in schema.unique_keys or []:
            if any(fid not in own for fid in key):
                raise ValidationError(
                    f"A uniqueness rule of '{schema.name}' would name a field it "
                    "no longer has"
                )
            numbers = {
                str(f.id) for f in schema.fields if f.dtype in ("integer", "float")
            }
            if duplicates and self._records.has_key_duplicate(
                schema.id, list(key), numbers
            ):
                raise ValidationError(
                    f"Records of '{schema.name}' already share the values a "
                    "uniqueness rule would make unique"
                )


def _missing(template: str, names: set[str], builtins: frozenset[str]) -> list[str]:
    """Names a template uses that are neither a field nor built in. A reach
    through a reference (`ref.field`) is checked by its first part."""
    try:
        used = referenced_names(template)
    except ValueError:
        return []  # not a template that can be read: not this rule's to judge
    return sorted({n for n in used if n.split(".", 1)[0] not in names | builtins})


def _listed(names: list[str]) -> str:
    return ", ".join(f"'{n}'" for n in names)
