"""Patterns people write are matched with a limit on how long they may take."""

import re
import threading
import time

import pytest

from civex.domain import filename_extract, folder_tree, path_fields
from civex.domain.patterns import SlowPattern, compiled
from civex.workflows.builtins import save

SLOW = r"^((?:a|aa)+)$"
NAME = "a" * 60 + "!"


@pytest.mark.parametrize(
    "match",
    [
        lambda: compiled(SLOW).search(NAME),
        lambda: compiled(SLOW).fullmatch(NAME),
        lambda: filename_extract.extract(NAME, [SLOW], "string"),
        lambda: filename_extract.read(NAME, SLOW, "string"),
        lambda: filename_extract.parse_by_format(NAME, SLOW, "date"),
        lambda: save.key_of(save.compile_pattern(SLOW), NAME),
        lambda: path_fields.apply(
            NAME, [path_fields.FieldRule(field="f", dtype="string", patterns=(SLOW,))]
        ),
        lambda: folder_tree.row_for(
            [folder_tree.Row(how=folder_tree.PATTERN, match=f"/{SLOW}/")], NAME
        ),
    ],
)
def test_a_slow_pattern_is_given_up_on(match):
    start = time.monotonic()
    with pytest.raises(SlowPattern, match="takes too long"):
        match()
    assert time.monotonic() - start < 5


def test_other_threads_go_on_while_a_pattern_is_matched():
    ticks, done = [], threading.Event()

    def tick():
        while not done.wait(0.01):
            ticks.append(1)

    t = threading.Thread(target=tick, daemon=True)
    t.start()
    with pytest.raises(SlowPattern):
        compiled(SLOW).search(NAME)
    done.set()
    t.join()
    assert len(ticks) > 3


@pytest.mark.parametrize(
    ("pattern", "text"),
    [
        (r"rec(\d+)", "x_rec042.wav"),
        (r"(?P<year>\d{4})-(?P<month>\d{2})", "a 2024-05 b"),
        (r"(?i:ab)[^/]*(?<!\d)(\d{2,3})(?!\d)", "AB x 12.tif"),
        (r"a{e}", "a{e}"),
        (r"(?:abc){s<=1}", "abd"),
        (r"a\{e}[{i}]", "a{e}i"),
        (r"\N{LATIN SMALL LETTER A}b{2}", "abb"),
        (r"x{,2}y", "xxy"),
        (r"(é|ß)\w+", "über ßtraße"),
    ],
)
def test_a_pattern_means_what_it_does_to_python(pattern, text):
    want, got = re.search(pattern, text), compiled(pattern).search(text)
    assert (want and (want.span(), want.groups(), want.groupdict())) == (
        got and (got.span(), got.groups(), got.groupdict())
    )
    assert compiled(pattern).groups == re.compile(pattern).groups


@pytest.mark.parametrize("bad", ["(", "[a", "a**", r"\q", "(?<n>a)"])
def test_what_is_not_a_pattern_is_said_as_python_says_it(bad):
    with pytest.raises(re.error) as want:
        re.compile(bad)
    with pytest.raises(re.error, match=re.escape(str(want.value))):
        compiled(bad)
