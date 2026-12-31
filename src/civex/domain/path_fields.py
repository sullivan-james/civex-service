r"""Values read out of where a file is: its folders and its name.

One engine, in two halves:

- **apply** is `filename_extract`: a rule is a field, a type and one or more
  patterns, and a file's value is `filename_extract.extract(path, patterns,
  kind)` on its path relative to the folder brought in (parts joined by `/`).
  The `from_filename` field rule and the `civex.value_from_filename` step read
  names the same way, so a rule made here means what it means there.
- **propose** (`propose`) looks at sample paths and says what varies between
  them: each place in the path whose value changes from file to file becomes a
  proposed field, typed by `table_import.infer_dtype` (the spreadsheet
  wizard's rule: `0412` stays text, never silently a number) or as a date when
  it is written as one. Its pattern is an ordinary regex over the path, so the
  person can confirm it, change the type or the field, or, as a last resort,
  edit the pattern itself.

No guessing beyond that: a path is split into dates, digits, letters and the
characters between them; samples with the same split ("shape") are compared
position by position. Paths of another shape do not fit its rules. `layout` says the same
samples as a person sees them: the levels of folder, and the types of file by
the folders they are in.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from civex.domain import filename_extract
from civex.domain.table_import import derive_key, infer_dtype

#: Shapes offered at most, most common first.
MAX_SHAPES = 3
#: Examples kept for each proposed field.
MAX_EXAMPLES = 5

# A date, optionally with a time, written as digits with or without one
# separator between the parts: 2024-03-14, 20240314, 2024_03_14T10-30-00.
_DATE_RE = re.compile(
    r"(?<!\d)(?P<y>\d{4})(?P<s1>[-_.]?)(?P<m>\d{2})(?P=s1)(?P<d>\d{2})"
    r"(?:(?P<t>[T_ -])(?P<H>\d{2})(?P<s2>[-:.]?)(?P<M>\d{2})(?:(?P=s2)(?P<S>\d{2}))?)?"
    r"(?!\d)"
)
_TOKEN_RE = re.compile(r"\d+|[^\W\d_]+|.", re.UNICODE)

# Kinds of token.
DATE, NUMBER, WORD, SEP = "date", "number", "word", "sep"
_GENERIC = {NUMBER: r"\d+", WORD: r"[^\W\d_]+"}
_NAMED = re.compile(r"\(\?P<\w+>")


@dataclass(frozen=True)
class Token:
    kind: str  # DATE | NUMBER | WORD | SEP
    text: str
    fmt: str = ""  # a date's token format (YYYY-MM-DD...), else ""


@dataclass(frozen=True)
class FieldRule:
    """How one field is filled from a path: the patterns `filename_extract`
    applies (first match wins), read as `dtype`. `create`: the field is made
    when the import first runs (labelled `label`)."""

    field: str
    dtype: str
    patterns: tuple[str, ...]
    label: str | None = None
    create: bool = False
    where: str = ""  # said to the person: "Folder 1", "Name, part 2"

    def to_dict(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "dtype": self.dtype,
            "patterns": list(self.patterns),
            "label": self.label,
            "create": self.create,
            "where": self.where,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> FieldRule:
        return cls(
            field=str(raw["field"]),
            dtype=str(raw.get("dtype") or "string"),
            patterns=filename_extract.patterns_of(raw.get("patterns")),
            label=raw.get("label"),
            create=bool(raw.get("create")),
            where=str(raw.get("where") or ""),
        )


@dataclass(frozen=True)
class ProposedField:
    rule: FieldRule
    examples: list[Any]  # the values read from the samples, as they'd be saved


@dataclass(frozen=True)
class Proposal:
    """One shape of path and the fields that vary within it."""

    shape: str  # the shape as a person reads it: site_*/<date>/cam*_*.tif
    fields: list[ProposedField]
    samples: int  # samples of this shape
    example: str  # one of them


@dataclass(frozen=True)
class Reading:
    """What the rules read from one path: each field's value, or why the path
    doesn't fit (`problem`; the values are then incomplete)."""

    values: dict[str, Any] = field(default_factory=dict)
    problem: str | None = None


def normalise(path: str) -> str:
    """A relative path as rules read it: parts joined by `/`, never a drive
    letter, a leading slash or a backslash."""
    parts = [p for p in re.split(r"[\\/]+", path) if p and p != "."]
    return "/".join(parts)


def _date_token(m: re.Match[str]) -> Token:
    s1 = m.group("s1") or ""
    fmt = f"YYYY{s1}MM{s1}DD"
    if m.group("H"):
        s2 = m.group("s2") or ""
        fmt += f"{m.group('t')}HH{s2}mm"
        if m.group("S"):
            fmt += f"{s2}SS"
    return Token(DATE, m.group(0), fmt)


def _real_date(m: re.Match[str]) -> bool:
    try:
        datetime(
            int(m.group("y")),
            int(m.group("m")),
            int(m.group("d")),
            int(m.group("H") or 0),
            int(m.group("M") or 0),
            int(m.group("S") or 0),
        )
    except ValueError:
        return False
    return 1800 <= int(m.group("y")) <= 2200


def _plain_tokens(text: str) -> list[Token]:
    out: list[Token] = []
    for piece in _TOKEN_RE.findall(text):
        if piece.isdigit():
            out.append(Token(NUMBER, piece))
        elif re.fullmatch(r"[^\W\d_]+", piece):
            out.append(Token(WORD, piece))
        elif out and out[-1].kind == SEP:
            out[-1] = Token(SEP, out[-1].text + piece)
        else:
            out.append(Token(SEP, piece))
    return out


def tokens(segment: str) -> list[Token]:
    """One part of a path split into dates, numbers, words and what is between."""
    out: list[Token] = []
    at = 0
    for m in _DATE_RE.finditer(segment):
        if not _real_date(m):
            continue
        out.extend(_plain_tokens(segment[at : m.start()]))
        out.append(_date_token(m))
        at = m.end()
    out.extend(_plain_tokens(segment[at:]))
    return out


def _split(path: str) -> list[list[Token]]:
    return [tokens(part) for part in normalise(path).split("/")]


def _signature(split: list[list[Token]]) -> tuple:
    # Separators are part of the shape; a date's format is too (a path with
    # 2024-03-14 and one with 20240314 are told apart, each a pattern).
    return tuple(
        tuple((t.kind, t.text if t.kind == SEP else t.fmt) for t in segment)
        for segment in split
    )


def _shown(split: list[list[Token]], varying: set[tuple[int, int]]) -> str:
    parts = []
    for i, segment in enumerate(split):
        text = ""
        for j, t in enumerate(segment):
            if (i, j) in varying:
                text += "<date>" if t.kind == DATE else "*"
            else:
                text += t.text
        parts.append(text)
    return "/".join(parts)


def _date_regex(fmt: str, named: bool) -> str:
    regex = filename_extract.token_regex(re.escape(fmt).replace(r"\ ", " "))
    # re.escape leaves the tokens' letters alone, so they are still tokens.
    return regex if named else _NAMED.sub("(?:", regex)


def _token_regex(t: Token, varying: bool, mine: bool) -> str:
    if not varying:
        return re.escape(t.text)
    if t.kind == DATE:
        return _date_regex(t.fmt, named=mine)
    body = _GENERIC[t.kind]
    return f"({body})" if mine else body


def pattern_for(
    split: list[list[Token]], varying: set[tuple[int, int]], at: tuple[int, int]
) -> str:
    """The regex over a whole path of this shape that reads the token `at`."""
    extension = _extension_at(split)
    segments = [
        "".join(
            r"[^/.]+"
            if (i, j) == extension and (i, j) in varying
            else _token_regex(t, (i, j) in varying, (i, j) == at)
            for j, t in enumerate(segment)
        )
        for i, segment in enumerate(split)
    ]
    return "^" + "/".join(segments) + "$"


def _part_no(split: list[list[Token]], at: tuple[int, int]) -> int:
    i, j = at
    return sum(1 for t in split[i][:j] if t.kind != SEP) + 1


def _where(split: list[list[Token]], at: tuple[int, int]) -> str:
    i, j = at
    if i < len(split) - 1:
        whole = sum(1 for t in split[i] if t.kind != SEP) == 1
        return (
            f"Folder {i + 1}"
            if whole
            else f"Folder {i + 1}, part {_part_no(split, at)}"
        )
    return f"Name, part {_part_no(split, at)}"


def _extension_at(split: list[list[Token]]) -> tuple[int, int] | None:
    """Where the file's extension is (the last part of the name, after a
    dot): it may vary between files, but is never a field."""
    last = split[-1]
    if len(last) >= 3 and last[-2].kind == SEP and last[-2].text.endswith("."):
        return (len(split) - 1, len(last) - 1)
    return None


def _name_for(
    split: list[list[Token]], varying: set[tuple[int, int]], at: tuple[int, int]
) -> str:
    """What a field is called: the fixed word written just before it
    (`site_A` -> site), a date's "date", else where it is."""
    i, j = at
    t = split[i][j]
    for k in range(j - 1, -1, -1):
        before = split[i][k]
        if before.kind == SEP:
            continue
        if before.kind == WORD and (i, k) not in varying:
            return before.text
        break
    if t.kind == DATE:
        return "datetime" if "HH" in t.fmt else "date"
    last = len(split) - 1
    return f"folder {i + 1}" if i < last else f"name part {_part_no(split, at)}"


def _dtype(t: Token, values: list[str]) -> str:
    if t.kind == DATE:
        return "datetime" if "HH" in t.fmt else "date"
    if t.kind == WORD:
        return "string"
    dtype = infer_dtype(values)
    return dtype if dtype in ("integer", "float") else "string"


def propose(paths: Iterable[str], taken: Iterable[str] = ()) -> list[Proposal]:
    """The shapes the sample `paths` have (most common first, at most
    `MAX_SHAPES`) and, for each, the fields that vary within it. With a single
    sample of a shape, every number and date in it is proposed (there is
    nothing to compare with). `taken`: field keys the proposals must not reuse
    (a field already proposed elsewhere may be matched by name instead)."""
    groups: dict[tuple, list[list[list[Token]]]] = {}
    counts: Counter[tuple] = Counter()
    examples: dict[tuple, str] = {}
    for path in paths:
        norm = normalise(path)
        if not norm:
            continue
        split = _split(norm)
        sig = _signature(split)
        counts[sig] += 1
        examples.setdefault(sig, norm)
        group = groups.setdefault(sig, [])
        if len(group) < 500:  # enough to compare; bounded however many samples
            group.append(split)
    out: list[Proposal] = []
    for sig, n in counts.most_common(MAX_SHAPES):
        group = groups[sig]
        first = group[0]
        varying: set[tuple[int, int]] = set()
        for i, segment in enumerate(first):
            for j, t in enumerate(segment):
                if t.kind == SEP:
                    continue
                values = {s[i][j].text for s in group}
                if len(values) > 1 or (len(group) == 1 and t.kind in (NUMBER, DATE)):
                    varying.add((i, j))
        used = set(taken)
        fields: list[ProposedField] = []
        extension = _extension_at(first)
        for at in sorted(varying - {extension}):
            i, j = at
            t = first[i][j]
            texts = [s[i][j].text for s in group]
            dtype = _dtype(t, texts)
            name = _name_for(first, varying, at)
            key = derive_key(name, used, len(fields) + 1)
            pattern = pattern_for(first, varying, at)
            rule = FieldRule(
                field=key,
                dtype=dtype,
                patterns=(pattern,),
                label=name[:1].upper() + name[1:],
                create=True,
                where=_where(first, at),
            )
            shown: list[Any] = []
            for s in group:
                value = read_one(_joined(s), rule)
                if value is not None and value not in shown:
                    shown.append(value)
                if len(shown) >= MAX_EXAMPLES:
                    break
            fields.append(ProposedField(rule, shown))
        out.append(Proposal(_shown(first, varying), fields, n, examples[sig]))
    return out


@dataclass(frozen=True)
class Part:
    """One place in the paths a value can be read from, and each way to read
    it (one a type: a date, a number, the text)."""

    name: str  # "Folder 1", or a name part's own name
    files: int  # samples that have it
    readings: list[ProposedField]


@dataclass(frozen=True)
class FileGroup:
    """The files of one type in folders of one name, or with a text in their
    path; a type is split no further than the person needs it."""

    extension: str
    folder: str | None  # the name of the folder they are in; None: any
    text: str | None  # what their paths contain, when split by it
    example: str
    samples: int
    depth: int  # folders above them, at most
    pattern: str  # their paths, and no others of the type, match it
    parts: list[Part]  # of their names


@dataclass(frozen=True)
class Layout:
    folders: list[Part]  # by level, top first
    files: list[FileGroup]  # by type, most files first


#: A type of file in more folders than this isn't split by their names: they
#: are values (a site, a day), not sorts of file.
MAX_FOLDERS = 30
#: Parts of a name offered at most, those most files have first.
MAX_PARTS = 6


def _reading(
    dtype: str, patterns: Sequence[str], paths: Sequence[str]
) -> ProposedField | None:
    """A way to read a part, with examples; None when it reads fewer than half
    of the paths. The odd one out is said when the import is checked."""
    rule = FieldRule("", dtype, tuple(patterns))
    shown: list[Any] = []
    read = 0
    for path in paths:
        try:
            value = read_one(path, rule)
        except ValueError:
            continue
        if value is None:
            continue
        read += 1
        if value not in shown and len(shown) < MAX_EXAMPLES:
            shown.append(value)
    return ProposedField(rule, shown) if shown and read * 2 >= len(paths) else None


def _readings(
    ways: Iterable[tuple[str, Sequence[str]]], paths: Sequence[str]
) -> list[ProposedField]:
    return [r for d, p in ways if p and (r := _reading(d, p, paths)) is not None]


def _by_format(dates: Iterable[Token]) -> dict[str, list[str]]:
    """The formats of some dates, by the type they are read as."""
    out: dict[str, list[str]] = {}
    for fmt, _ in Counter(t.fmt for t in dates).most_common():
        out.setdefault("datetime" if "HH" in fmt else "date", []).append(fmt)
    return out


def _folder(level: int, inside: list[tuple[str, str]]) -> Part:
    """A level of folder, read whole: as a date, as the one number in it, as
    text. `inside`: the paths that have it, with its name in each."""
    before = f"^(?:[^/]+/){{{level}}}"
    split = [tokens(name) for _, name in inside]
    dates = _by_format(t[0] for t in split if len(t) == 1 and t[0].kind == DATE)
    ways = [
        (d, [f"{before}{_date_regex(f, named=True)}/" for f in fmts])
        for d, fmts in dates.items()
    ]
    if not dates:
        ways.append(("integer", [rf"{before}[^/\d]*(\d+)[^/\d]*/"]))
    ways.append(("string", [f"{before}([^/]+)/"]))
    return Part(
        f"Folder {level + 1}", len(inside), _readings(ways, [p for p, _ in inside])
    )


#: The start of a pattern for something in a file's name, whatever its folders.
_IN_NAME = "^(?:.*/)?[^/]*?"


def _name_parts(paths: list[str]) -> list[Part]:
    """What the names of `paths` hold that a field may want. A number is known
    by the word before it and a date by being one, wherever they are, so names
    written differently still give them; anything else by its place in the
    commonest shape of name."""
    shapes: dict[tuple, list[list[list[Token]]]] = {}
    for p in paths:
        split = [tokens(p.rsplit("/", 1)[-1])]
        shapes.setdefault(_signature(split), []).append(split)
    found: dict[str, tuple[int, list[tuple[str, list[str]]]]] = {}

    def add(name: str, files: int, ways: list[tuple[str, list[str]]]) -> None:
        had = found.get(name)
        found[name] = (files + (had[0] if had else 0), had[1] if had else ways)

    dates = _by_format(
        next(t for t in names[0][0] if t.kind == DATE)
        for names in shapes.values()
        if any(t.kind == DATE for t in names[0][0])
        for _ in names
    )
    for n, names in enumerate(sorted(shapes.values(), key=len, reverse=True)):
        first = names[0]
        varying = {
            (0, j)
            for j, t in enumerate(first[0])
            if t.kind != SEP
            and (
                len({other[0][j].text for other in names}) > 1
                or (len(names) == 1 and t.kind in (NUMBER, DATE))
            )
        }
        dated = False
        for at in sorted(varying - {_extension_at(first)}):
            token, name = first[0][at[1]], _name_for(first, varying, at)
            before = first[0][: at[1]]
            if token.kind == DATE and not dated:
                dated = True
                add(
                    "date",
                    len(names),
                    [
                        (
                            d,
                            [
                                rf"{_IN_NAME}(?<!\d){_date_regex(f, named=True)}(?!\d)"
                                for f in fmts
                            ],
                        )
                        for d, fmts in dates.items()
                    ],
                )
            elif token.kind == NUMBER and any(t.text == name for t in before):
                word = rf"{_IN_NAME}(?<![^\W\d_]){re.escape(name)}[^\w/]*_*(\d+)"
                add(name, len(names), [("integer", [word]), ("string", [word])])
            elif n == 0:
                pattern = "^(?:.*/)?" + pattern_for(first, varying, at)[1:]
                kinds = {
                    DATE: ["datetime" if "HH" in token.fmt else "date"],
                    NUMBER: ["integer", "string"],
                }.get(token.kind, ["string"])
                add(name, len(names), [(k, [pattern]) for k in kinds])
    parts = []
    for name, (_, ways) in sorted(found.items(), key=lambda f: -f[1][0]):
        have = [p for p in paths if any(re.search(x, p) for _, w in ways for x in w)]
        if readings := _readings(ways, have):
            parts.append(Part(name, len(have), readings))
    return parts[:MAX_PARTS]


def layout(paths: Iterable[str], texts: Sequence[str] = ()) -> Layout:
    """What the sample `paths` are made of: each level of folder, and the types
    of file by the name of the folder they are in, or by the first of `texts`
    their path contains."""
    split = [(p, p.split("/")) for p in map(normalise, paths) if p]
    folders = [
        _folder(i, [(p, s[i]) for p, s in split if len(s) - 1 > i])
        for i in range(max((len(s) - 1 for _, s in split), default=0))
    ]
    types: dict[str, dict[tuple[str | None, str | None], list[str]]] = {}
    called: dict[str, str] = {}  # folders that differ in case are one
    for p, s in split:
        last = [tokens(s[-1])]
        at = _extension_at(last)
        ext = "." + last[0][at[1]].text.lower() if at else ""
        text = next((t for t in texts if t.lower() in p.lower()), None)
        above = s[-2] if len(s) > 1 else ""
        key = (None, text) if text else (called.setdefault(above.lower(), above), None)
        types.setdefault(ext, {}).setdefault(key, []).append(p)
    files = []
    for ext, groups in sorted(
        types.items(), key=lambda t: -sum(map(len, t[1].values()))
    ):
        if sum(folder is not None for folder, _ in groups) > MAX_FOLDERS:
            whole = [p for (f, _), of in groups.items() if f is not None for p in of]
            groups = {k: of for k, of in groups.items() if k[0] is None}
            groups[(None, None)] = whole
        for (folder, text), of in sorted(groups.items(), key=lambda g: -len(g[1])):
            earlier = texts[: texts.index(text)] if text else texts
            pattern = "".join(f"(?!.*{re.escape(t)})" for t in earlier)
            if text:
                pattern += f".*{re.escape(text)}"
            elif folder is not None:
                inside = f"(?:.*/)?{re.escape(folder)}/" if folder else ""
                pattern += f"{inside}[^/]*$"
            files.append(
                FileGroup(
                    ext,
                    folder,
                    text,
                    of[0],
                    len(of),
                    max(p.count("/") for p in of),
                    f"(?i:^{pattern})",
                    _name_parts(of),
                )
            )
    return Layout(folders, files)


def _joined(split: list[list[Token]]) -> str:
    return "/".join("".join(t.text for t in segment) for segment in split)


def read_one(path: str, rule: FieldRule) -> Any:
    """The value `rule` reads from `path` (None when no pattern matches).
    ValueError when a pattern is bad or what it takes isn't the type."""
    return filename_extract.extract(normalise(path), rule.patterns, rule.dtype)


def apply(path: str, rules: Sequence[FieldRule]) -> Reading:
    """What the rules read from `path`. It fits when at least one rule reads a
    value (a rule taught only on another shape of path leaves its field
    empty) and no rule finds a value it can't read; with no rules, every path
    fits."""
    values: dict[str, Any] = {}
    for rule in rules:
        try:
            value = read_one(path, rule)
        except ValueError as e:
            return Reading(values, f"{rule.label or rule.field}: {e}")
        if value is not None:
            values[rule.field] = value
    if rules and not values:
        return Reading(values, "another shape of path")
    return Reading(values)


def check(rules: Sequence[FieldRule]) -> list[str]:
    """What is wrong with the rules, one line each (empty: they can be used)."""
    problems: list[str] = []
    seen: set[str] = set()
    for rule in rules:
        if rule.field in seen:
            problems.append(f"Two rules fill '{rule.field}'. Keep one.")
        seen.add(rule.field)
        if not rule.patterns:
            problems.append(f"'{rule.field}' has no pattern.")
        for pattern in rule.patterns:
            try:
                filename_extract.compile_pattern(pattern, rule.dtype)
            except ValueError as e:
                problems.append(f"'{rule.field}': {e}")
    return problems
