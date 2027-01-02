"""Matching a pattern a person wrote, with a limit on how long it may take.

Python's own `re` can't be interrupted and holds up every other thread while it
runs, and some patterns take longer than anyone would wait on some names. So a
pattern that comes from a rule, an import or a workflow is matched here, never
with `re` itself. It is still written as `re` has it, and `re` says what is
wrong with one that isn't a pattern.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

import regex

from civex.domain.exceptions import ValidationError

#: Seconds one match may take. An ordinary one takes microseconds.
TIME_LIMIT = 0.25

# `regex` reads `{e}` and the like as "with an error or so"; `re` as text.
_BRACE = re.compile(r"\\N\{[^{}]*\}|\\.|\{(?=[^\d,])", re.S)


class SlowPattern(ValidationError):
    """A pattern took too long. Not a ValueError, as a bad value is: what is
    trying the pattern on many names stops here, not at each of them."""


class Pattern:
    """A compiled pattern: `re.Pattern`'s searches, each with the time limit."""

    def __init__(self, pattern: str) -> None:
        """`re.error` when it isn't a pattern."""
        self.pattern = pattern
        self.groups = re.compile(pattern).groups
        try:
            self._compiled = regex.compile(
                _BRACE.sub(lambda m: r"\{" if m[0] == "{" else m[0], pattern)
            )
        except regex.error as e:
            raise re.error(str(e)) from None

    def search(self, text: str) -> Any:
        return self._run(self._compiled.search, text)

    def fullmatch(self, text: str) -> Any:
        return self._run(self._compiled.fullmatch, text)

    def _run(self, match: Any, text: str) -> Any:
        try:
            # concurrent: other threads go on while this one matches.
            return match(text, timeout=TIME_LIMIT, concurrent=True)
        except TimeoutError:
            raise SlowPattern(
                f"The pattern '{self.pattern[:200]}' takes too long on "
                f"'{text[:200]}'. Write it more simply: a repeat inside a "
                "repeat, like (a+)+, is the usual cause."
            ) from None


@lru_cache(maxsize=256)
def compiled(pattern: str) -> Pattern:
    """`pattern` ready to match, or `re.error` saying what is wrong with it."""
    return Pattern(pattern)
