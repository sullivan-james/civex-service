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
position by position. Paths of another shape do not fit its rules. `layout` says the same samples as a person sees them:
the levels of folder, and the shapes of file name.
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
    readings: list[ProposedField]


@dataclass(frozen=True)
class FileShape:
    """Files named alike, at one depth, with one extension."""

    shape: str
    example: str
    samples: int
    extension: str
    depth: int  # folders above it
    pattern: str  # every path of this shape, and no other, matches it
    parts: list[Part]  # of its name


@dataclass(frozen=True)
class Layout:
    folders: list[Part]  # by level, top first
    files: list[FileShape]  # most common first


#: Shapes of file a layout offers at most.
MAX_FILES = 20


def _reading(dtype: str, pattern: str, paths: Iterable[str]) -> ProposedField | None:
    """A way to read a part, with examples; None when it doesn't read every
    path that has the part."""
    rule = FieldRule("", dtype, (pattern,))
    shown: list[Any] = []
    for path in paths:
        try:
            value = read_one(path, rule)
        except ValueError:
            return None
        if value is None:
            return None
        if value not in shown and len(shown) < MAX_EXAMPLES:
            shown.append(value)
    return ProposedField(rule, shown) if shown else None


def _ways(before: str, segments: list[str], after: str, paths: list[str]) -> list:
    """How the part of `paths` between two patterns can be read: as a date
    when all of them are one, as a number when each holds just one, as text."""
    first = tokens(segments[0])
    ways = []
    dates = [t for t in first if t.kind == DATE]
    if len(first) == 1 and dates:
        dtype = "datetime" if "HH" in dates[0].fmt else "date"
        ways.append((dtype, _date_regex(dates[0].fmt, named=True)))
    if not dates and sum(t.kind == NUMBER for t in first) == 1:
        ways.append(("integer", r"[^/\d]*(\d+)[^/\d]*"))
    ways.append(("string", r"([^/]+)"))
    out = (_reading(d, f"{before}{r}{after}", paths) for d, r in ways)
    return [w for w in out if w is not None]


def layout(paths: Iterable[str]) -> Layout:
    """What the sample `paths` are made of: each level of folder, whatever
    the files in it, and each shape of file name with the parts that vary."""
    split = [(p, p.split("/")) for p in map(normalise, paths) if p]
    folders = []
    for i in range(max((len(s) - 1 for _, s in split), default=0)):
        inside = [(p, s[i]) for p, s in split if len(s) - 1 > i]
        ways = _ways(
            f"^(?:[^/]+/){{{i}}}", [s for _, s in inside], "/", [p for p, _ in inside]
        )
        folders.append(Part(f"Folder {i + 1}", ways))
    groups: dict[tuple, list[str]] = {}
    for p, s in split:
        name = tokens(s[-1])
        at = _extension_at([name])
        ext = "." + name[at[1]].text.lower() if at else ""
        groups.setdefault((len(s) - 1, ext, _signature([name])), []).append(p)
    files = []
    most = sorted(groups.items(), key=lambda g: -len(g[1]))[:MAX_FILES]
    for (depth, ext, _), of in most:
        names = [[tokens(p.rsplit("/", 1)[-1])] for p in of]
        first = names[0]
        last = _extension_at(first)
        varying = {
            (0, j)
            for j, t in enumerate(first[0])
            if t.kind != SEP
            and (
                len({n[0][j].text for n in names}) > 1
                or (len(of) == 1 and t.kind in (NUMBER, DATE))
            )
        }
        parts = []
        for at in sorted(varying - {last}):
            t = first[0][at[1]]
            pattern = f"^(?:[^/]+/){{{depth}}}" + pattern_for(first, varying, at)[1:]
            kinds = ["string"]
            if t.kind == NUMBER:
                kinds = ["integer", "string"]
            elif t.kind == DATE:
                kinds = ["datetime" if "HH" in t.fmt else "date"]
            ways = [w for k in kinds if (w := _reading(k, pattern, of)) is not None]
            if ways:
                parts.append(Part(_name_for(first, varying, at), ways))
        whole = f"^(?:[^/]+/){{{depth}}}" + pattern_for(first, varying, (-1, -1))[1:]
        files.append(
            FileShape(_shown(first, varying), of[0], len(of), ext, depth, whole, parts)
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
