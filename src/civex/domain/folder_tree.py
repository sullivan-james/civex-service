r"""What the folders of a drive are, said once a name, and the rules that makes.

A person says what each folder name stands for: a record ("s125" is an
encounter), a detail of the records inside it (their species), where its files
go, just a folder, or nothing to bring in. Folders are asked about by what they
are *in*, not how deep they are: every folder inside an encounter is one group,
so a branch with a level fewer needs nothing said about it.

A **tree** holds those choices: for each group (its key), rows in the order they
are tried. A row is for one name, for the names a pattern takes, or for the
rest (`ALL`); its `parts` say what the name is (a pattern's braces each have
their own). A row with `file` is for the loose files of one type in a group;
with a pattern as well it is a **file rule**: every file so called, however deep
it is (`inside`: only under a folder so called). File rules are tried before
anything else said of the group or of the folders in it, so what they take need
not be said folder by folder, and holds for folders not met yet.

- `sorts` turns a tree into the rules an import runs by (`file_import.Sort`,
  read by `path_fields`): one sort for each way down to a place files go.
- `look` says what a tree makes of a folder scanned (`Folder`): the groups and
  names there are, and how many files each choice places.
- `view` is the folder itself, to look through: where each file goes.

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
from civex.domain.patterns import Pattern, compiled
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
_MONTH = (
    r"(?P<month>(?i:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?"
    r"|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?))"
)
#: The month as a word: only then does the order of the rest not matter.
_WORDED = (
    rf"(?<!\d)(?P<day>\d{{1,2}})[-_. ]*{_MONTH}[-_., ]*(?P<year>\d{{4}})",
    rf"(?<!\d)(?P<year>\d{{4}})[-_. ]*{_MONTH}[-_., ]*(?P<day>\d{{1,2}})",
)
_TIME = r"[T_ -]+(?P<hour>\d{2})[-:.]?(?P<minute>\d{2})(?:[-:.]?(?P<second>\d{2}))?"
#: A name read as each type: the captures `filename_extract` takes, in order.
_READ = {
    "string": (r"([^/]+)",),
    "integer": (r"[^/\d]*(\d+)[^/\d]*",),
    "float": (r"[^/\d]*?(-?\d+(?:\.\d+)?)[^/\d]*",),
    "date": tuple(rf"[^/]*?{d}(?!\d)[^/]*" for d in (_DATE, *_WORDED)),
    "datetime": tuple(rf"[^/]*?{d}(?:{_TIME})?(?!\d)[^/]*" for d in (_DATE, *_WORDED)),
}
_GROUP = re.compile(r"\\.|\[(?:\\.|[^\]\\])*\]|\((?!\?)|\(\?P<\w+>|\(|\)")


@dataclass
class Folder:
    """A folder as a scan found it: its own files by type, and its folders."""

    files: dict[str, int] = field(default_factory=dict)
    kids: dict[str, Folder] = field(default_factory=dict)
    # What its own files are called, by type; a scan of very many stops keeping them.
    names: dict[str, list[str]] = field(default_factory=dict)

    def add(self, path: str, extension: str, named: bool = True) -> int:
        """Count the file at `path`; how many folders that made."""
        at, made = self, 0
        *above, name_ = path.split("/")
        for name in above:
            if name not in at.kids:
                at.kids[name] = Folder()
                made += 1
            at = at.kids[name]
        at.files[extension] = at.files.get(extension, 0) + 1
        if named:
            at.names.setdefault(extension, []).append(name_)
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
        out.names = {e: self.names[e] for e in out.files if e in self.names}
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
    file: bool = False  # for loose files of that type; a pattern: a file rule
    inside: str = ""  # a file rule's: only under a folder so called (a pattern)
    parts: tuple[Choice | None, ...] = ()

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> Row:
        return cls(
            how=str(raw.get("how") or NAME),
            match=str(raw.get("match") or ""),
            file=bool(raw.get("file")),
            inside=str(raw.get("inside") or ""),
            parts=tuple(
                Choice.from_dict(p) if p else None for p in raw.get("parts") or []
            ),
        )

    @property
    def deep(self) -> bool:
        """Whether it is a file rule."""
        return self.file and self.how == PATTERN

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


_PIECE = re.compile(r"\\.|\[\^?\]?(?:\\.|[^\]\\])*\]|\(\?|[.^$/]")


def _within_a_name(regex: str) -> str:
    """A person's regular expression, never running past the name it is for:
    the rules it goes in are read over whole paths."""

    def one(m: re.Match[str]) -> str:
        text = m.group()
        if text == "." or text in (r"\D", r"\W", r"\S"):
            return "[^/]" if text == "." else f"[^/{text.lower()}]"
        if text in ("^", r"\A"):
            return "(?<![^/])"
        if text in ("$", r"\Z"):
            return "(?![^/])"
        if text in ("/", r"\/"):
            return "(?!)"
        if text[0] == "[" and re.match(text, "/"):
            return f"(?:(?!/){text})"
        return text

    return _PIECE.sub(one, regex)


def pattern_regex(pattern: str) -> str:
    """A pattern as a regex over a whole name, a group for each part."""
    if len(pattern) > 2 and pattern[0] == pattern[-1] == "/":
        re.compile(pattern[1:-1])  # what is wrong with it is said of it as written
        return _within_a_name(pattern[1:-1])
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
        if row.how == ALL:
            return "[^/]+"
        return rf"[^/]*(?i:{re.escape(row.match)})" if row.match else r"[^/.]+"
    if row.how == NAME:
        return re.escape(row.match)
    return "[^/]+" if row.how == ALL else _takes(row.match)


def _takes(pattern: str) -> str:
    """The names a pattern takes, reading nothing."""
    return f"(?:{_capturing(pattern_regex(pattern), {})})"


def _deep_regex(row: Row) -> str:
    """The paths a file rule takes, from the folder its group is in."""
    any_ = "(?:[^/]+/)*"
    inside = f"{_takes(row.inside)}/{any_}" if row.inside else ""
    return f"{any_}{inside}{_takes(row.match)}"


def in_order(rows: Iterable[Row]) -> list[Row]:
    """The rows as they are tried: a name said for itself, then patterns in
    their own order, then the rest. File rules come before them all (`_Rules`)."""
    rank = {NAME: 0, PATTERN: 1, ALL: 2}
    return sorted((r for r in rows if not r.deep), key=lambda r: rank[r.how])


def row_for(rows: Sequence[Row], name: str, file: bool = False) -> Row | None:
    """The row for a name of a group (`rows` in order)."""
    for row in rows:
        if row.file != file:
            continue
        if row.how == PATTERN:
            try:
                if compiled(pattern_regex(row.match)).fullmatch(name):
                    return row
            except re.error:
                continue
        elif row.how == ALL or row.match == name:
            return row
    return None


def reads(name: str, dtype: str) -> Any:
    """A name as a value of a type; None when it isn't one."""
    kind = dtype if dtype in _READ else "string"
    for pattern in _READ[kind]:
        try:
            value = filename_extract.extract(name, f"^{pattern}$", kind)
        except ValueError:
            continue
        if value is not None:
            return value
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
                re.compile(_deep_regex(row) if row.deep else _regex(row))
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
            values = [_capturing(regex, {n: "(" + body.sub("(?:", own) + ")"})]
        else:
            values = [_capturing(regex, {n: r}) for r in _READ[kind]]
    else:
        values = [f"(?={_regex(row)}/){r}" for r in _READ[kind]]
    return FieldRule(
        part.id,
        kind,
        tuple(f"^{before}{value}/" for value in values),
        label=part.label or part.field,
        create=part.create,
        where=row.match,
    )


def _only(choice: Choice, row: Row) -> str:
    """That a path is of a type the choice's field takes."""
    if not choice.only or row.file and not row.deep:
        return ""
    return rf"(?=.*(?i:{'|'.join(map(re.escape, choice.only))})$)"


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
        said: list[str] = []
        for row in tree.get(at, []):
            if not row.deep or not row.match:
                continue
            here = _deep_regex(row)
            first = f"(?!(?:{'|'.join(said)})$)" if said else ""
            said.append(here)
            choice = row.choice
            if choice and choice.goes == FILE:
                out.append(
                    Way(
                        f"^{_only(choice, row)}{before}{first}{here}$",
                        choice,
                        [*rules.values()],
                        choice.kind not in named,
                    )
                )
        if said:
            before += f"(?!(?:{'|'.join(said)})$)"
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
                        f"^{_only(choice, row)}{before}{rest}{here}{end}",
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
    unread: int = 0  # folders so called that can't be what the row says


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
    taken: int = 0  # folders whose files the file rules all take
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
    # The names in each other field that is text, as they are written.
    texts: dict[str, list[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class _At:
    group: str = ""
    within: tuple[str, ...] = ()
    named: tuple[str, ...] = ()
    values: tuple[tuple[str, str, str], ...] = ()  # kind, field, text
    record: tuple[tuple[str, tuple], ...] = ()  # kind, which one


def look(
    root: Folder, tree: Tree, same: Mapping[str, Mapping[str, str]] | None = None
) -> Look:
    """What `tree` makes of the files under `root`. `same`: by field, names
    that are another name written differently."""
    out, texts_seen = Look([]), set[tuple[str, str]]()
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
        row = _said(ordered.get(at.group, []), name, file, at.within)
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
        if row is None:
            meant = row_for(ordered.get(at.group, []), name, file)
            if meant is not None and meant.choice is not None:
                g.rows[tree[at.group].index(meant)].unread += 1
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
            written = (part.id, text)
            if not part.ref and part.dtype == "string" and written not in texts_seen:
                texts_seen.add(written)
                out.texts.setdefault(part.id, []).append(text)
            text = ((same or {}).get(part.id) or {}).get(text, text)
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
        for whole, at in level:
            rules = _Rules(tree, at.group)
            folder, took = rules.take(whole)
            for n, types in took.items():
                tally = group(at).rows[n]
                tally.files += sum(types.values())
                place(at, tree[at.group][n].choice, [tally], types)
            if rules.rows:
                group(at).taken += len(whole.kids) - len(folder.kids)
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


def _said(
    rows: Sequence[Row], name: str, file: bool, within: Iterable[str]
) -> Row | None:
    """The row a name of a group is for; None too when it can't be what that
    says: it is still to be said."""
    row = row_for(rows, name, file)
    choice = None if row is None else row.choice
    if (
        row
        and choice
        and choice.goes == FIELD
        and (file or choice.id in within or not _reads_all(row, name))
    ):
        return None
    return row


class _Rules:
    """The file rules of a group, over the files under a folder of it."""

    def __init__(self, tree: Tree, group: str) -> None:
        #: Where each is among the group's rows, its file names, its folders.
        self.rows: list[tuple[int, Pattern, Pattern | None]] = []
        for n, row in enumerate(tree.get(group, [])):
            if not row.deep or not row.match:
                continue
            try:
                self.rows.append(
                    (
                        n,
                        compiled(_takes(row.match)),
                        compiled(_takes(row.inside)) if row.inside else None,
                    )
                )
            except re.error:
                continue  # said by `check`
        self.start = frozenset(n for n, _, inside in self.rows if inside is None)

    def under(self, on: frozenset[int], folder: str) -> frozenset[int]:
        """The rules that hold in `folder`, where `on` do in the one it is in."""
        return on.union(
            n
            for n, _, inside in self.rows
            if n not in on and inside and inside.fullmatch(folder)
        )

    def of(self, on: frozenset[int], name: str) -> int | None:
        """The first rule for a file, by its place among the group's rows."""
        return next(
            (n for n, called, _ in self.rows if n in on and called.fullmatch(name)),
            None,
        )

    def take(self, folder: Folder) -> tuple[Folder, dict[int, dict[str, int]]]:
        """What the rules leave of `folder`, and how many files of each type
        each one takes."""
        took: dict[int, dict[str, int]] = {}
        if not self.rows:
            return folder, took

        def left(at: Folder, on: frozenset[int]) -> Folder:
            out = Folder(dict(at.files))
            for ext, names in at.names.items():
                kept = []
                for name in names:
                    n = self.of(on, name)
                    if n is None:
                        kept.append(name)
                        continue
                    by = took.setdefault(n, {})
                    by[ext] = by.get(ext, 0) + 1
                    out.files[ext] -= 1
                if kept:
                    out.names[ext] = kept
                if not out.files[ext]:
                    del out.files[ext]
            for name, kid in at.kids.items():
                rest = left(kid, self.under(on, name))
                if rest.files or rest.kids:
                    out.kids[name] = rest
            return out

        return left(folder, self.start), took


# -- the folder itself, to look through -----------------------------------------

#: Files of one folder, and lines in all, a view lists.
FILES_SHOWN = 100
LINES = 500


@dataclass
class Line:
    """One folder or file of a view."""

    path: str
    folder: bool
    files: int  # of those asked for
    is_: str = ""  # a folder's: the field its name is (`Choice.id`)
    goes: dict[str, int] = field(default_factory=dict)  # where -> how many files
    open: bool = False
    more: int = 0  # of its files, not listed


@dataclass
class _Node:
    path: str
    is_: str = ""
    goes: dict[str, int] = field(default_factory=dict)
    kids: list[_Node] = field(default_factory=list)
    files: list[tuple[str, str]] = field(default_factory=list)  # name, where
    count: int = 0


def view(root: Folder, tree: Tree, opened: Iterable[str] = (), show: str = "") -> Any:
    """The folders and files under `root`, and where `tree` sends each: a
    field (`kind.field`), SKIP or "open" (nothing says). `opened`: the folders
    looked into. `show`: only files that go there, or, `row:<n>:<group>`, that
    one row places; then folders are open while there is room. A folder
    alone where it is, holding others, is always open."""
    ordered = {k: in_order(rows) for k, rows in tree.items()}
    looked = set(opened)
    every: dict[str, int] = {}  # whatever is asked for

    def where(choice: Choice | None, ext: str) -> str:
        if choice is None or choice.goes in (FIELD, FOLDER):
            return "open"
        if choice.goes == SKIP:
            return SKIP
        return choice.id if not choice.only or ext in choice.only else "open"

    def wanted(goes: str, group: str, n: int | None) -> bool:
        return not show or show == goes or show == f"row:{n}:{group}"

    def go(
        folder: Folder,
        node: _Node,
        group: str,
        within: tuple[str, ...],
        rules: tuple[tuple[str, _Rules, frozenset[int]], ...],
        settled: tuple[Choice | None, str, int | None] | None,
    ) -> _Node:
        """`settled`: what was said of a folder above holds for all in it."""

        def put(name: str, ext: str, many: int = 1) -> None:
            for key, of, on in rules:
                n = of.of(on, name) if name else None
                if n is not None:
                    choice, at = tree[key][n].choice, key
                    break
            else:
                if settled is not None:
                    choice, at, n = settled
                else:
                    row = _said(ordered.get(group, []), ext, True, within)
                    choice, at = row.choice if row else None, group
                    n = tree[group].index(row) if row else None
            goes = where(choice, ext)
            every[goes] = every.get(goes, 0) + many
            if wanted(goes, at, n):
                node.goes[goes] = node.goes.get(goes, 0) + many
                node.count += many
                if name:
                    node.files.append((name, goes))

        for ext, total in folder.files.items():
            names = folder.names.get(ext, [])
            for name in names:
                put(name, ext)
            if total > len(names):
                put("", ext, total - len(names))
        for name, kid in folder.kids.items():
            below = tuple((k, r, r.under(on, name)) for k, r, on in rules)
            at = _Node(f"{node.path}/{name}" if node.path else name)
            row = (
                None
                if settled is not None
                else _said(ordered.get(group, []), name, False, within)
            )
            choice = row.choice if row else None
            if settled is not None:
                go(kid, at, group, within, below, settled)
            elif row and choice and choice.goes in (FIELD, FOLDER):
                at.is_ = choice.id if choice.goes == FIELD else ""
                inner = group_of(group, choice)
                own = _Rules(tree, inner)
                go(
                    kid,
                    at,
                    inner,
                    (*within, *(p.id for p in row.parts if p and p.goes == FIELD)),
                    (*below, (inner, own, own.start)),
                    None,
                )
            else:
                n = tree[group].index(row) if row else None
                go(kid, at, group, within, below, (choice, group, n))
            if at.count:
                node.kids.append(at)
                node.count += at.count
                for goes, many in at.goes.items():
                    node.goes[goes] = node.goes.get(goes, 0) + many
        return node

    own = _Rules(tree, "")
    top = go(root, _Node(""), "", (), (("", own, own.start),), None)
    lines: list[Line] = []

    def tell(node: _Node) -> None:
        for kid in node.kids:
            if len(lines) >= LINES:
                return
            is_open = (
                kid.path in looked
                or bool(show)
                and len(lines) < FILES_SHOWN
                or not node.files
                and len(node.kids) == 1
                and bool(kid.kids)
            )
            line = Line(kid.path, True, kid.count, kid.is_, kid.goes, is_open)
            lines.append(line)
            if is_open:
                tell(kid)
                listed = min(len(kid.files), FILES_SHOWN)
                line.more = kid.count - sum(k.count for k in kid.kids) - listed
        for name, goes in node.files[:FILES_SHOWN]:
            if len(lines) >= LINES:
                return
            path = f"{node.path}/{name}" if node.path else name
            lines.append(Line(path, False, 1, goes={goes: 1}))

    tell(top)
    return {"lines": lines, "files": top.count, "goes": every}


def name_patterns(pattern: str, part: int, dtype: str) -> tuple[str, ...]:
    """The rules reading one part of a pattern out of a file's own name, as
    `path_fields` applies them to a path. Its ending may be left out."""
    regex = pattern_regex(pattern)
    if not pattern.startswith("/"):
        regex += r"(?:\.[^/.]+)?"
    kind = dtype if dtype in _READ else "string"
    groups = _own_groups(regex)
    if not groups:
        return tuple(rf"^(?:.*/)?(?=(?:{regex})$){r}$" for r in _READ[kind])
    own = re.sub(r"\((?!\?)|\(\?P<\w+>", "(?:", groups[min(part, len(groups) - 1)])
    n = min(part, len(groups) - 1)
    return tuple(
        rf"^(?:.*/)?(?:{_capturing(regex, {n: value})})$"
        for value in ((f"({own})",) if kind == "string" else _READ[kind])
    )


def _texts(row: Row, name: str) -> list[str]:
    """What each part of a row's pattern takes of a name."""
    if row.how != PATTERN:
        return [name]
    m = compiled(pattern_regex(row.match)).fullmatch(name)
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
