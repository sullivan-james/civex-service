"""Bringing a folder of files in as records: what a saved import is, and the
one rule for a file that is already in the collection.

A saved import (`FileImportSpec`) names the collection and kind of record,
the file field each file goes in, which files of the folder are taken, how the
other fields are read from each file's path (`path_fields.FieldRule`, applied
by the one path-reading engine), and what to do with each kind of duplicate.
It names no folder for good: the same import runs on another drive with the
same layout. Paths in it are relative and `/`-separated, never a drive letter.

Duplicates (`classify`), against the records of the kind already in the
collection and the files earlier in the same run:

- same content (sha256) and same values: `skip` (default) or `add`;
- same content, other values: a red flag, `leave` out and listed (default)
  or `add`;
- same values, other content (a changed file): `leave` out and listed
  (default), `replace` the file in that record, or `add`;
- anything else is new and comes in.

A file the person must decide on is never overwritten by default.

**Levels.** A kind that belongs inside others (a Selection in a Recording in an
Encounter) is brought in with them: a rule whose field is written
`recording.start_time` reads the record above. That record is found by the
values read for it, inside the one above it, or made. `given` says what the
paths don't: values for new records, or the record a folder stands for.

**Several sorts of file.** `also` holds the other sorts an import takes (the
recording's own file beside its selections' clips), each with its kind, field,
rules and extensions. `sorts` gives each as an import of its own; a file is of
the first sort that takes its extension and reads its path. A record there
already with the file field empty has it filled (`FILL`).

**From folders.** `tree` holds what the person said each folder is
(`folder_tree`); the sorts are then made from it and `names` (what the files'
own names give, by kind), never kept on their own. `links` says which record a
name read for a reference field stands for.

**From its preview.** `edits` and `skip` are what the person changed in the
collection the import would make (`services/import_preview`): values by record,
and files left out. They are of one folder, so never saved with the import.
"""

from __future__ import annotations

from civex.domain.plain import Plain

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from civex.domain import folder_tree
from civex.domain.path_fields import FieldRule
from civex.domain.timezones import parse_datetime

# Where a file's bytes go.
COPY = "copy"  # copied into Civex storage
TRACK = "track"  # left where they are, fingerprinted and tracked (desktop only)
KEEPS = (COPY, TRACK)

# The four cases.
NEW = "new"
SAME_FILE_SAME_VALUES = "same_file_same_values"
SAME_FILE_OTHER_VALUES = "same_file_other_values"
SAME_VALUES_OTHER_FILE = "same_values_other_file"

# What becomes of a file.
ADD, SKIP, LEAVE, REPLACE = "add", "skip", "leave", "replace"
# The record is there and its file field is empty: not a duplicate, no choice.
FILL = "fill"

#: The key in `given` for every record of a kind.
ALL = ""

# What `edits` call a record: see `services/file_import_edits`.
THERE = "there:"


def file_name(path: str) -> str:
    return f"file:{path}"


def above_name(kind: str, key: str) -> str:
    return f"above:{kind}:{key}"


def link_name(field: str, name: str) -> str:
    return f"link:{field}:{name}"


#: What each duplicate case may do, the default first.
CHOICES: dict[str, tuple[str, ...]] = {
    SAME_FILE_SAME_VALUES: (SKIP, ADD),
    SAME_FILE_OTHER_VALUES: (LEAVE, ADD),
    SAME_VALUES_OTHER_FILE: (LEAVE, REPLACE, ADD),
}
DEFAULTS = {case: options[0] for case, options in CHOICES.items()}

#: Above this many bytes a run starts only when the caller repeats the size it
#: was shown (`confirm_bytes`): no terabyte copy starts by accident.
CONFIRM_ABOVE = 1024**3


def split_field(name: str) -> tuple[str | None, str]:
    """A rule's field as (the kind above it reads, the field); None: the
    file's own record."""
    kind, dot, own = name.rpartition(".")
    return (kind, own) if dot else (None, name)


def path_key(values: Iterable[Any]) -> str:
    """Which record of a level: the values read for it and those above it."""
    return json.dumps(list(values), default=str)


@dataclass(frozen=True)
class Sort(Plain):
    """One more sort of file an import takes (see `FileImportSpec`)."""

    kind: str
    file_field: str
    rules: list[FieldRule] = field(default_factory=list)
    extensions: list[str] = field(default_factory=list)
    kind_label: str | None = None
    create_file_field: bool = False
    pattern: str | None = None

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> Sort:
        return cls(
            kind=str(raw.get("kind") or ""),
            file_field=str(raw.get("file_field") or ""),
            rules=[FieldRule.from_dict(r) for r in raw.get("rules") or []],
            extensions=[str(e).lower() for e in raw.get("extensions") or []],
            kind_label=raw.get("kind_label"),
            create_file_field=bool(raw.get("create_file_field")),
            pattern=raw.get("pattern"),
        )


@dataclass(frozen=True)
class FileImportSpec(Plain):
    name: str  # what the person calls it; its key is made from it
    collection: str
    kind: str  # the kind of record: its key
    file_field: str  # the file (or file list) field each file goes in
    rules: list[FieldRule] = field(default_factory=list)
    extensions: list[str] = field(default_factory=list)  # ".tif"; empty: any
    folders: list[str] = field(default_factory=list)  # top-level; empty: all
    duplicates: dict[str, str] = field(default_factory=lambda: dict(DEFAULTS))
    keep: str = COPY
    kind_label: str | None = None  # makes the kind when it isn't there yet
    create_file_field: bool = False  # makes the file field when missing
    new_collection: bool = False  # makes the collection (the person asked)
    last_folder: str | None = None  # where it last ran, offered next time
    pattern: str | None = None  # only paths it matches (None: any)
    also: list[Sort] = field(default_factory=list)  # the other sorts of file
    # kind -> which record (`ALL`, or its `path_key`) -> {"values": {...}} for
    # a new one, or {"id": ...}: the record there already that it is.
    given: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    # What each folder is, by group (`folder_tree`), and what files' names
    # hold, by kind.
    tree: folder_tree.Tree = field(default_factory=dict)
    names: dict[str, list[FieldRule]] = field(default_factory=dict)
    # "kind.field" -> the name read -> {"id": ...}, {"new": true} or {} (none).
    links: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    # "kind.field" -> a name as it is written -> the name it is.
    same: dict[str, dict[str, str]] = field(default_factory=dict)
    edits: dict[str, dict[str, Any]] = field(default_factory=dict)
    skip: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        def rows(by: Mapping[str, Iterable[Plain]]) -> dict[str, Any]:
            return {k: [x.to_dict() for x in xs] for k, xs in by.items()}

        return {**super().to_dict(), "tree": rows(self.tree), "names": rows(self.names)}

    def sorts(self) -> list[FileImportSpec]:
        """Each sort of file, as an import of that sort alone."""
        return [
            replace(self, also=[]),
            *(replace(self, also=[], **vars(s)) for s in self.also),
        ]

    def fields_of(self, kind: str) -> list[FieldRule]:
        """The rules that read `kind`, by its own field names."""
        out = []
        for r in self.rules:
            above, name = split_field(r.field)
            if (above or self.kind) == kind:
                out.append(replace(r, field=name))
        return out

    def given_for(self, kind: str, key: str = ALL) -> dict[str, Any]:
        out = (self.given.get(kind) or {}).get(key) or {}
        if key != ALL and (more := self.edited(above_name(kind, key))):
            return {**out, "values": {**(out.get("values") or {}), **more}}
        return out

    def edited(self, name: str) -> dict[str, Any]:
        """What the person set of a record in the preview, but for other
        records the import makes: those are set once they are there."""
        return {
            f: v
            for f, v in (self.edits.get(name) or {}).items()
            if v is not None and '"made"' not in json.dumps(v, default=str)
        }

    def as_one(self, values: Mapping[str, Any]) -> dict[str, Any]:
        """What was read of a file, names that are the same made one."""
        if not self.same:
            return dict(values)
        out = {}
        for f, v in values.items():
            by = self.same.get(f if "." in f else f"{self.kind}.{f}")
            out[f] = by.get(v, v) if by and isinstance(v, str) else v
        return out

    def choice(self, case: str) -> str:
        return self.duplicates.get(case) or DEFAULTS[case]

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> FileImportSpec:
        spec = cls(
            name=str(raw.get("name") or ""),
            collection=str(raw.get("collection") or ""),
            kind=str(raw.get("kind") or ""),
            file_field=str(raw.get("file_field") or ""),
            rules=[FieldRule.from_dict(r) for r in raw.get("rules") or []],
            extensions=[str(e).lower() for e in raw.get("extensions") or []],
            folders=[str(f) for f in raw.get("folders") or []],
            duplicates={**DEFAULTS, **dict(raw.get("duplicates") or {})},
            keep=str(raw.get("keep") or COPY),
            kind_label=raw.get("kind_label"),
            create_file_field=bool(raw.get("create_file_field")),
            new_collection=bool(raw.get("new_collection")),
            last_folder=raw.get("last_folder"),
            pattern=raw.get("pattern"),
            also=[Sort.from_dict(s) for s in raw.get("also") or []],
            given=dict(raw.get("given") or {}),
            tree=folder_tree.tree_from(raw.get("tree") or {}),
            names={
                k: [_own_pattern(FieldRule.from_dict(r)) for r in rules]
                for k, rules in (raw.get("names") or {}).items()
            },
            links=dict(raw.get("links") or {}),
            same=dict(raw.get("same") or {}),
            edits=dict(raw.get("edits") or {}),
            skip=[str(p) for p in raw.get("skip") or []],
        )
        return _from_tree(spec) if spec.tree else spec


def _own_pattern(rule: FieldRule) -> FieldRule:
    """A rule read by the person's own pattern, with what that comes to."""
    if not rule.shape:
        return rule
    try:
        made = folder_tree.name_patterns(rule.shape, rule.part, rule.dtype)
        for pattern in made:
            re.compile(pattern)
    except re.error:
        made = (rule.shape,)  # not a pattern: said by `problems`
    return replace(rule, patterns=made)


def _from_tree(spec: FileImportSpec) -> FileImportSpec:
    """`spec` with the sorts of file its tree makes."""
    try:
        ways = folder_tree.ways(spec.tree)
    except re.error:
        ways = []  # said by `problems`
    sorts = []
    for way in ways:
        dest = way.dest
        rules = []
        for r in way.rules:
            above, name = split_field(r.field)
            rules.append(replace(r, field=name) if above == dest.kind else r)
        # What a file is called says which record it is, unless a folder does.
        said = {r.field for r in rules}
        if way.each:
            rules += [r for r in spec.names.get(dest.kind, []) if r.field not in said]
        sorts.append(
            Sort(
                dest.kind,
                dest.field,
                rules,
                spec.extensions,
                dest.kind_label,
                dest.create,
                way.pattern,
            )
        )
    first = sorts[0] if sorts else Sort("", "", extensions=spec.extensions)
    return replace(spec, **vars(first), also=sorts[1:])


def problems(spec: FileImportSpec) -> list[str]:
    """What stops the import from running as it is, one line each."""
    from civex.domain import path_fields

    out: list[str] = []
    if spec.keep not in KEEPS:
        out.append(f"'{spec.keep}' is not a way to keep the files.")
    if not spec.name.strip():
        out.append("Name the import.")
    if not spec.collection.strip():
        out.append("Choose the collection.")
    if spec.tree:
        out += folder_tree.check(spec.tree)
        if not spec.kind:
            return [*out, "Say where the files go."]
    for s in spec.sorts():
        if not s.kind.strip():
            out.append("Choose the kind of record.")
        if not s.file_field.strip():
            out.append("Choose the field the files go in.")
        elif any(r.field == s.file_field for r in s.rules):
            out.append(f"'{s.file_field}' holds the file, so no rule can fill it.")
        for ext in s.extensions:
            if not ext.startswith(".") or "/" in ext:
                out.append(f"'{ext}' is not an extension (like .tif).")
        out.extend(path_fields.check(s.rules))
        try:
            re.compile(s.pattern or "")
        except re.error as e:
            out.append(f"'{s.pattern}' isn't a pattern: {e}")
    for case, choice in spec.duplicates.items():
        if case not in CHOICES:
            out.append(f"'{case}' is not a kind of duplicate.")
        elif choice not in CHOICES[case]:
            out.append(
                f"'{choice}' is not a choice for {case} ({', '.join(CHOICES[case])})."
            )
    for folder in spec.folders:
        if not folder or "/" in folder or "\\" in folder or folder in (".", ".."):
            out.append(f"'{folder}' is not a folder at the top of the drive.")
    return list(dict.fromkeys(out))


def same(value: Any, dtype: str = "string", tz: str | None = None) -> Any:
    """A value as two files' values are compared, read as a field of `dtype`
    stores it: numbers by value ("01", 1 and 1.0 alike), a datetime as the
    UTC instant it stands for (offset-less ones read in `tz`, the
    collection's zone), a date by its day, anything else by its text ("007"
    is not "7" in a text field)."""
    if value is None:
        return None
    if dtype in ("integer", "float"):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return str(value)
        return number if number == number else "nan"
    if dtype == "datetime":
        try:
            return parse_datetime(str(value), tz)
        except ValueError:
            return str(value)
    if dtype == "date":
        return str(value)[:10]
    if isinstance(value, bool):
        return value
    return str(value)


def values_key(
    values: Mapping[str, Any], dtypes: Mapping[str, str], tz: str | None = None
) -> tuple | None:
    """The values a file is compared by, in `dtypes` order (field: dtype);
    None when there are no fields to compare, or a field has no value (a
    path read only in part): then only the content decides."""
    if not dtypes:
        return None
    key = tuple(same(values.get(n), d, tz) for n, d in dtypes.items())
    return None if any(v is None for v in key) else key


def classify(
    key: tuple | None,
    content_holders: Iterable[tuple | None],
    value_holders: Iterable[str],
    sha256: str,
) -> str:
    """Which case a file is: `content_holders` are the value keys of the
    records (and files earlier in the run) holding its content;
    `value_holders` are the contents of those holding its values."""
    holders = list(content_holders)
    if holders:
        if key is None or key in holders:
            return SAME_FILE_SAME_VALUES
        return SAME_FILE_OTHER_VALUES
    if key is not None and any(sha != sha256 for sha in value_holders):
        return SAME_VALUES_OTHER_FILE
    return NEW


def action(spec: FileImportSpec, case: str) -> str:
    """What becomes of a file of `case` under the import's choices."""
    return ADD if case == NEW else spec.choice(case)
