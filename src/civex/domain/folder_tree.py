r"""What the folders of a drive are, said once a name, and the rules that makes.

A person says what each folder name stands for: a record ("s125" is an
encounter), a detail of the records inside it (their species), where its files
go, just a folder, or nothing to bring in. Folders are asked about by what they
are *in*, not how deep they are: every folder inside an encounter is one group,
so a branch with a level fewer needs nothing said about it.

A **tree** holds those choices: for each group (its key), rows in the order they
are tried. A row is for one name, for the names a pattern takes, or for the
rest (`ALL`); its `parts` say what the name is (a pattern's braces each have
their own). A row with `file` is for the loose files of one type in a group.

- `sorts` turns a tree into the rules an import runs by (`file_import.Sort`,
  read by `path_fields`): one sort for each way down to a place files go.
- `look` says what a tree makes of a folder scanned (`Folder`): the groups and
  names there are, and how many files each choice places.

A pattern: `*` is anything and `{1}` a part to read, whatever case it is
written in; between slashes, `/s(\d+)/`, it is a regular expression whose
groups are the parts.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from civex.domain import filename_extract
from civex.domain.path_fields import FieldRule
from civex.domain.plain import Plain

# What a name is.
FIELD, FILE, FOLDER, SKIP = "field", "file", "folder", "skip"
# Which names a row is for.
NAME, PATTERN, ALL = "name", "pattern", "all"

#: Names of a group told one by one; the rest are only counted.
LISTED = 200
#: Examples of what a part of a pattern reads, and records shown.
EXAMPLES = 3
RECORDS = 6

_DATE = r"(?<!\d)(?P<year>\d{4})[-_.]?(?P<month>\d{2})[-_.]?(?P<day>\d{2})"
_TIME = r"[T_ -]+(?P<hour>\d{2})[-:.]?(?P<minute>\d{2})(?:[-:.]?(?P<second>\d{2}))?"
#: A name read as each type: the capture `filename_extract` takes.
_READ = {
    "string": r"([^/]+)",
    "integer": r"[^/\d]*(\d+)[^/\d]*",
    "float": r"[^/\d]*?(-?\d+(?:\.\d+)?)[^/\d]*",
    "date": rf"[^/]*?{_DATE}(?!\d)[^/]*",
    "datetime": rf"[^/]*?{_DATE}(?:{_TIME})?(?!\d)[^/]*",
}
_GROUP = re.compile(r"\\.|\[(?:\\.|[^\]\\])*\]|\((?!\?)|\(\?P<\w+>|\(|\)")


@dataclass
class Folder:
    """A folder as a scan found it: its own files by type, and its folders."""

    files: dict[str, int] = field(default_factory=dict)
    kids: dict[str, Folder] = field(default_factory=dict)

    def add(self, path: str, extension: str) -> int:
        """Count the file at `path`; how many folders that made."""
        at, made = self, 0
        *above, _ = path.split("/")
        for name in above:
            if name not in at.kids:
                at.kids[name] = Folder()
                made += 1
            at = at.kids[name]
        at.files[extension] = at.files.get(extension, 0) + 1
        return made

    def only(self, extensions: Sequence[str], folders: Sequence[str] = ()) -> Folder:
        """The part of it chosen; folders left with no file are gone."""
        out = Folder(
            {}
            if folders
            else {
                e: n for e, n in self.files.items() if not extensions or e in extensions
            }
        )
        for name, kid in self.kids.items():
            if folders and name not in folders:
                continue
            kept = kid.only(extensions)
            if kept.files or kept.kids:
                out.kids[name] = kept
        return out

    def types(self) -> dict[str, int]:
        """Its files by type, those in its folders too."""
        out = dict(self.files)
        for kid in self.kids.values():
            for e, n in kid.types().items():
                out[e] = out.get(e, 0) + n
        return out


@dataclass(frozen=True)
class Choice(Plain):
    """What a name, or a part of one, is."""

    goes: str  # FIELD | FILE | FOLDER | SKIP
    kind: str = ""
    field: str = ""
    dtype: str = "string"
    names: bool = False  # the field that names the record: each folder is one
    create: bool = False  # the import makes the field
    label: str | None = None  # what the field made is called
    kind_label: str | None = None  # makes the kind, so called
    many: bool = False  # the file field holds a list
    ref: str | None = None  # the kind the field refers to
    only: tuple[str, ...] = ()  # the types of file the field takes; none: any

    @property
    def id(self) -> str:
        return f"{self.kind}.{self.field}"

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> Choice:
        known = {k: raw[k] for k in cls.__dataclass_fields__ if raw.get(k) is not None}
        return cls(**{**known, "only": tuple(known.get("only") or ())})


@dataclass(frozen=True)
class Row(Plain):
    how: str  # NAME | PATTERN | ALL
    match: str = ""  # the name, the pattern or the type of file (".tif")
    file: bool = False  # for loose files of that type
    parts: tuple[Choice | None, ...] = ()

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> Row:
        return cls(
            how=str(raw.get("how") or NAME),
            match=str(raw.get("match") or ""),
            file=bool(raw.get("file")),
            parts=tuple(
                Choice.from_dict(p) if p else None for p in raw.get("parts") or []
            ),
        )

    @property
    def choice(self) -> Choice | None:
        """What decides what is inside: the part that names a record (the last
        one), else the first that says anything."""
        said = [p for p in self.parts if p]
        return next((p for p in reversed(said) if p.names), said[0] if said else None)


Tree = dict[str, list[Row]]


def tree_from(raw: Mapping[str, Any]) -> Tree:
    return {str(k): [Row.from_dict(r) for r in rows] for k, rows in raw.items()}


def group_of(at: str, choice: Choice) -> str:
    """The group of what is inside a folder of the group `at`."""
    return choice.id if choice.goes == FIELD else f"{at}/in"


# -- names and patterns -----------------------------------------------------


def _capturing(regex: str, body: Mapping[int, str]) -> str:
    """`regex` with its groups reading nothing, but for those in `body` (by
    their number, from 0), each replaced by what is there."""
    out, at, n, depth, skip_to = "", 0, -1, 0, None
    for m in _GROUP.finditer(regex):
        text = m.group()
        if skip_to is None:
            out += regex[at : m.start()]
        at = m.end()
        if text == ")":
            depth -= 1
            if skip_to is not None and depth == skip_to:
                skip_to = None
            elif skip_to is None:
                out += ")"
        elif text.startswith("("):
            depth += 1
            if text != "(" or regex[m.end() : m.end() + 1] != "?":
                n += 1
                if skip_to is None and n in body:
                    out += body[n]
                    skip_to = depth - 1
                elif skip_to is None:
                    out += "(?:"
            elif skip_to is None:
                out += "("
        elif skip_to is None:
            out += text
    return out + regex[at:]


def pattern_regex(pattern: str) -> str:
    """A pattern as a regex over a whole name, a group for each part."""
    if len(pattern) > 2 and pattern[0] == pattern[-1] == "/":
        return pattern[1:-1]
    out = ""
    for piece in re.split(r"(\*|\{[^{}]*\})", pattern):
        if piece == "*":
            out += "[^/]*"
        elif piece.startswith("{") and piece.endswith("}"):
            out += "([^/]+?)"
        else:
            out += re.escape(piece)
    return f"(?i:{out})"


def _regex(row: Row) -> str:
    """The names a row is for, reading nothing."""
    if row.file:
        return rf"[^/]*(?i:{re.escape(row.match)})" if row.match else r"[^/.]+"
    if row.how == NAME:
        return re.escape(row.match)
    return "[^/]+" if row.how == ALL else _capturing(pattern_regex(row.match), {})


def in_order(rows: Iterable[Row]) -> list[Row]:
    """The rows as they are tried: a name said for itself, then patterns in
    their own order, then the rest."""
    rank = {NAME: 0, PATTERN: 1, ALL: 2}
    return sorted(rows, key=lambda r: rank[r.how])


def row_for(rows: Sequence[Row], name: str, file: bool = False) -> Row | None:
    """The row for a name of a group (`rows` in order)."""
    for row in rows:
        if row.file != file:
            continue
        if row.how == PATTERN:
            try:
                if re.fullmatch(pattern_regex(row.match), name):
                    return row
            except re.error:
                continue
        elif row.how == ALL or row.match == name:
            return row
    return None


def reads(name: str, dtype: str) -> Any:
    """A name as a value of a type; None when it isn't one."""
    pattern = _READ.get(dtype, _READ["string"])
    kind = dtype if dtype in _READ else "string"
    try:
        return filename_extract.extract(name, f"^{pattern}$", kind)
    except ValueError:
        return None


def check(tree: Tree) -> list[str]:
    """What is wrong with the patterns, one line each."""
    out = []
    for rows in tree.values():
        for row in rows:
            if row.how != PATTERN:
                continue
            try:
                groups = re.compile(pattern_regex(row.match)).groups
                re.compile(_regex(row))
            except re.error as e:
                out.append(f"'{row.match}' isn't a pattern: {e}")
                continue
            if len(row.parts) > max(groups, 1):
                out.append(f"'{row.match}' has {groups} parts.")
    return out


# -- the rules a tree makes --------------------------------------------------


@dataclass(frozen=True)
class Way:
    """One way down a tree to a place files go."""

    pattern: str  # the paths that go this way
    dest: Choice
    rules: list[FieldRule]  # by their field's id, those of every kind
    each: bool  # each file is a record: no folder names it


def _rule(before: str, row: Row, n: int, part: Choice) -> FieldRule:
    kind = part.dtype if part.dtype in _READ else "string"
    if row.how == PATTERN and re.compile(pattern_regex(row.match)).groups:
        regex = pattern_regex(row.match)
        if kind == "string":
            body = re.compile(r"\((?!\?)|\(\?P<\w+>")
            own = _own_groups(regex)[n]
            value = _capturing(regex, {n: "(" + body.sub("(?:", own) + ")"})
        else:
            value = _capturing(regex, {n: _READ[kind]})
    else:
        value = f"(?={_regex(row)}/){_READ[kind]}"
    return FieldRule(
        part.id,
        kind,
        (f"^{before}{value}/",),
        label=part.label or part.field,
        create=part.create,
        where=row.match,
    )


def _only(choice: Choice, row: Row) -> str:
    """The end of a path of a type the choice's field takes."""
    if row.file or not choice.only:
        return ""
    return rf"(?i:.*(?:{'|'.join(map(re.escape, choice.only))}))$"


def _own_groups(regex: str) -> list[str]:
    """What is inside each group of a regex, by its number."""
    out: dict[int, str] = {}
    open_: list[tuple[int | None, int]] = []
    n = 0
    for m in _GROUP.finditer(regex):
        text = m.group()
        if text == ")":
            number, start = open_.pop()
            if number is not None:
                out[number] = regex[start : m.start()]
        elif text.startswith("("):
            plain = text == "(" and regex[m.end() : m.end() + 1] == "?"
            open_.append((None if plain else n, m.end()))
            n += not plain
    return [out[i] for i in sorted(out)]


def ways(tree: Tree) -> list[Way]:
    """Every way down the tree to a place files go."""
    out: list[Way] = []

    def go(at: str, before: str, rules: dict[str, FieldRule], named: set[str]) -> None:
        tried: list[tuple[bool, str]] = []
        for row in in_order(tree.get(at, [])):
            here = _regex(row)
            end = "$" if row.file else "/"
            others = [t for f, t in tried if f == row.file]
            rest = f"(?!(?:{'|'.join(others)}){end})" if others else ""
            tried.append((row.file, here))
            choice = row.choice
            if choice is None or choice.goes == SKIP:
                continue
            if choice.goes == FILE:
                each = choice.kind not in named
                out.append(
                    Way(
                        f"^{before}{rest}{here}{end}" + _only(choice, row),
                        choice,
                        [*rules.values()],
                        each,
                    )
                )
                continue
            if row.file or choice.goes == FIELD and choice.id in rules:
                continue
            read = dict(rules)
            for n, part in enumerate(row.parts):
                if part and part.goes == FIELD and part.id not in read:
                    read[part.id] = _rule(before + rest, row, n, part)
            go(
                group_of(at, choice),
                f"{before}{rest}{here}/",
                read,
                named | {p.kind for p in row.parts if p and p.names},
            )

    go("", "", {}, set())
    return out


# -- what a tree makes of a folder --------------------------------------------


@dataclass
class Tally:
    """What one row (or name) of a group comes to."""

    folders: int = 0
    files: int = 0
    records: int = 0  # folders that are records, those alike once
    over: int = 0  # files past the one their record's field holds
    other: int = 0  # files of a type the field doesn't take


@dataclass
class Item(Tally):
    name: str = ""
    file: bool = False
    row: int | None = None  # which of the group's rows it is for, as given
    types: list[str] = field(default_factory=list)
    reads: list[str] = field(default_factory=list)  # types it reads as


@dataclass
class Group:
    key: str
    within: list[str]  # the fields said above it (`Choice.id`), in order
    named: list[str]  # the kinds named above it, in order
    items: list[Item] = field(default_factory=list)  # at most LISTED
    more: int = 0  # names not listed
    rows: list[Tally] = field(default_factory=list)  # by the tree's own order
    # For each row that is a pattern: what each part reads, a few of them.
    read: list[list[list[str]]] = field(default_factory=list)
    types: list[str] = field(default_factory=list)
    reads: list[str] = field(default_factory=list)


@dataclass
class Made:
    """A record the folders make, inside no other."""

    kind: str
    name: str
    values: dict[str, str]  # by field
    files: int = 0
    inside: dict[str, int] = field(default_factory=dict)  # kind -> records


@dataclass
class Look:
    groups: list[Group]
    placed: int = 0
    skipped: int = 0
    open: int = 0  # files nothing is said about, or that don't fit
    records: list[Made] = field(default_factory=list)  # at most RECORDS
    counts: dict[str, int] = field(default_factory=dict)  # kind -> records
    # The names in each field that is a reference: they stand for a record.
    refs: dict[str, list[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class _At:
    group: str = ""
    within: tuple[str, ...] = ()
    named: tuple[str, ...] = ()
    values: tuple[tuple[str, str, str], ...] = ()  # kind, field, text
    record: tuple[tuple[str, tuple], ...] = ()  # kind, which one


def look(root: Folder, tree: Tree) -> Look:
    """What `tree` makes of the files under `root`."""
    out = Look([])
    groups: dict[str, Group] = {}
    items: dict[tuple[str, bool, str], Item] = {}
    seen: dict[tuple, Made | None] = {}
    used: dict[tuple, int] = {}
    ordered = {k: in_order(rows) for k, rows in tree.items()}
    counted: set[tuple] = set()

    def group(at: _At) -> Group:
        g = groups.get(at.group)
        if g is None:
            rows = tree.get(at.group, [])
            g = groups[at.group] = Group(
                at.group,
                list(at.within),
                list(at.named),
                rows=[Tally() for _ in rows],
                read=[[[] for _ in r.parts] for r in rows],
            )
            out.groups.append(g)
        return g

    def see(at: _At, name: str, file: bool, types: Mapping[str, int]) -> tuple:
        g = group(at)
        row = row_for(ordered.get(at.group, []), name, file)
        choice = None if row is None else row.choice
        if (
            row
            and choice
            and choice.goes == FIELD
            and (file or choice.id in at.within or not _reads_all(row, name))
        ):
            row = None  # it can't be that: it is still to be said
        n = None if row is None else tree[at.group].index(row)
        key = (at.group, file, name)
        item = items.get(key)
        if item is None:
            good = (
                []
                if file
                else [t for t in _READ if t != "string" and reads(name, t) is not None]
            )
            item = items[key] = Item(name=name, file=file, row=n, reads=good)
            if len(g.items) < LISTED:
                g.items.append(item)
            else:
                g.more += 1
            _join(g.reads, good)
        _join(item.types, types)
        _join(g.types, types)
        tallies = [item] if n is None else [item, g.rows[n]]
        files = sum(types.values())
        for t in tallies:
            t.folders += not file
            t.files += files
        return row, n, tallies

    def place(
        at: _At, choice: Choice | None, tallies: list, types: Mapping[str, int]
    ) -> None:
        files = sum(types.values())
        if choice is None or choice.goes in (FIELD, FOLDER):
            out.open += files
            return
        if choice.goes == SKIP:
            out.skipped += files
            return
        if choice.only:
            took = sum(n for e, n in types.items() if e in choice.only)
            for t in tallies:
                t.other += files - took
            out.open += files - took
            files = took
        fits = files
        record = dict(at.record).get(choice.kind)
        if record is not None and not choice.many:
            key = (*record, choice.field)
            fits = min(files, 1 - used.get(key, 0))
            used[key] = used.get(key, 0) + fits
            for t in tallies:
                t.over += files - fits
        out.placed += fits
        out.open += files - fits
        made = seen.get(at.record[0][1]) if at.record else None
        if made:
            made.files += fits
        if record is None:  # each file is one
            count(out.counts, choice.kind, fits)
            if made:
                count(made.inside, choice.kind, fits)

    def count(by: dict[str, int], kind: str, n: int = 1) -> None:
        by[kind] = by.get(kind, 0) + n

    def inside(at: _At, row: Row, n: int, name: str, tallies: list) -> _At:
        choice = row.choice
        assert choice is not None
        texts = _texts(row, name)
        values, within, named, record = (
            list(at.values),
            [*at.within],
            [*at.named],
            [*at.record],
        )
        for i, part in enumerate(row.parts):
            if part is None or part.goes != FIELD or part.id in within:
                continue
            text = texts[i] if i < len(texts) else name
            values.append((part.kind, part.field, text))
            within.append(part.id)
            if part.ref:
                _join(out.refs.setdefault(part.id, []), [text])
            examples = groups[at.group].read[n][i]
            if len(examples) < EXAMPLES:
                _join(examples, [text])
        for part in row.parts:
            if part is None or not part.names or part.kind in named:
                continue
            named.append(part.kind)
            own = {f: v for k, f, v in values if k == part.kind}
            which = (
                *(record[-1][1] if record else ()),
                part.kind,
                tuple(sorted(own.items())),
            )
            record.append((part.kind, which))
            for t in tallies:
                if (id(t), which) not in counted:
                    counted.add((id(t), which))
                    t.records += 1
            if which not in seen:
                seen[which] = None
                count(out.counts, part.kind)
                top = seen.get(record[0][1])
                if top:
                    count(top.inside, part.kind)
                if len(record) == 1 and len(out.records) < RECORDS:
                    made = Made(part.kind, own.pop(part.field), own)
                    seen[which] = made
                    out.records.append(made)
        return _At(
            group_of(at.group, choice),
            tuple(within),
            tuple(named),
            tuple(values),
            tuple(record),
        )

    # Level by level, so the groups come in the order they are met.
    level: list[tuple[Folder, _At]] = [(root, _At())]
    while level:
        below: list[tuple[Folder, _At]] = []
        for folder, at in level:
            for name, kid in folder.kids.items():
                row, n, tallies = see(at, name, False, kid.types())
                choice = None if row is None else row.choice
                if row and choice and choice.goes in (FIELD, FOLDER):
                    below.append((kid, inside(at, row, n, name, tallies)))
                else:
                    place(at, choice, tallies, kid.types())
            for ext, n_files in folder.files.items():
                row, _, tallies = see(at, ext, True, {ext: n_files})
                place(at, None if row is None else row.choice, tallies, {ext: n_files})
        level = below
    return out


def _texts(row: Row, name: str) -> list[str]:
    """What each part of a row's pattern takes of a name."""
    if row.how != PATTERN:
        return [name]
    m = re.fullmatch(pattern_regex(row.match), name)
    return [g or "" for g in m.groups()] if m and m.groups() else [name]


def _reads_all(row: Row, name: str) -> bool:
    """Whether a name can be the fields the row says it is."""
    texts = _texts(row, name)
    return all(
        reads(texts[i] if i < len(texts) else name, part.dtype) is not None
        for i, part in enumerate(row.parts)
        if part and part.goes == FIELD
    )


def _join(to: list[str], more: Iterable[str]) -> None:
    for x in more:
        if x not in to:
            to.append(x)
