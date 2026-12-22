"""Whether a text is a UCUM code by its form (The Unified Code for Units of
Measure, https://ucum.org/ucum, section 3: the grammar of unit terms).

Only the syntax is checked, never whether each atom is one UCUM defines:
civex knows the codes of its own units (`civex.domain.units.UCUM`), and a
code given for any other unit is taken as written once it is well formed.

    main-term   := "/" term | term
    term        := component (("." | "/") component)*
    component   := annotatable annotation? | annotation | factor | "(" term ")"
    annotatable := simple-unit exponent?
    exponent    := ("+" | "-")? digits
    factor      := digits
    annotation  := "{" printable ASCII but "{" and "}" "}"

A simple unit is a prefix and atom run together (`mm`, `kPa`, `10*`); it
holds printable ASCII but the operators and brackets above, may hold square
brackets around a part (`[in_i]`, `mm[Hg]`), holds at least one character
that is not a digit, and does not end in a digit (a digit there is the
exponent: `m2`, `10*3`).
"""

from __future__ import annotations

from civex.domain.exceptions import ValidationError

MAX_LENGTH = 64

_OPERATORS = "./(){}"
# What may never appear inside a simple unit outside its square brackets.
_NOT_IN_ATOM = set("./(){}[]+-")


class _Parser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.at = 0

    def fail(self, why: str) -> ValidationError:
        return ValidationError(
            f"'{self.text}' is not a UCUM code: {why} (at character {self.at + 1})"
        )

    def peek(self) -> str:
        return self.text[self.at] if self.at < len(self.text) else ""

    def main(self) -> None:
        if self.peek() == "/":
            self.at += 1
        self.term()
        if self.at != len(self.text):
            raise self.fail(f"'{self.peek()}' is out of place")

    def term(self) -> None:
        self.component()
        while self.peek() in (".", "/"):
            self.at += 1
            self.component()

    def component(self) -> None:
        c = self.peek()
        if c == "(":
            self.at += 1
            self.term()
            if self.peek() != ")":
                raise self.fail("a '(' is not closed")
            self.at += 1
            return
        if c == "{":
            self.annotation()
            return
        run = self.unit_run()
        if not run:
            raise self.fail("a unit is missing")
        if not run.isdigit():
            self.simple_unit(run)
            if self.peek() == "{":
                self.annotation()

    def unit_run(self) -> str:
        """Everything up to the next operator, square brackets taken whole."""
        start = self.at
        while (c := self.peek()) and c not in _OPERATORS:
            if c == "[":
                close = self.text.find("]", self.at + 1)
                inside = self.text[self.at + 1 : close] if close > 0 else ""
                if close < 0 or not inside or set(inside) & set("[]{}"):
                    raise self.fail("a '[' is not closed")
                self.at = close + 1
                continue
            if c == "]":
                raise self.fail("a ']' was not opened")
            self.at += 1
        return self.text[start : self.at]

    def simple_unit(self, run: str) -> None:
        end = len(run)
        while end and run[end - 1].isdigit():
            end -= 1
        if end and run[end - 1] in "+-":
            end -= 1
        atom, exponent = run[:end], run[end:]
        if exponent in ("+", "-") or (exponent and not exponent[-1].isdigit()):
            raise self.fail("an exponent has no digits")
        if not atom or atom.isdigit():
            raise self.fail("a unit is missing")
        bare = _outside_brackets(atom)
        if set(bare) & _NOT_IN_ATOM:
            raise self.fail(f"'{run}' is not a unit")

    def annotation(self) -> None:
        close = self.text.find("}", self.at + 1)
        if close < 0:
            raise self.fail("a '{' is not closed")
        if "{" in self.text[self.at + 1 : close]:
            raise self.fail("an annotation holds a '{'")
        self.at = close + 1


def _outside_brackets(atom: str) -> str:
    out, depth = [], 0
    for c in atom:
        if c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
        elif depth == 0:
            out.append(c)
    return "".join(out)


def check(code: object) -> str:
    """`code` if it is a UCUM code by its form; raises ValidationError with
    the reason otherwise."""
    if not isinstance(code, str) or not code:
        raise ValidationError("A UCUM code is text, such as 'm' or 'umol/kg'")
    if len(code) > MAX_LENGTH:
        raise ValidationError(f"A UCUM code is at most {MAX_LENGTH} characters")
    bad = next((c for c in code if not 33 <= ord(c) <= 126), None)
    if bad is not None:
        raise ValidationError(
            f"'{code}' is not a UCUM code: it holds '{bad}' (codes are plain "
            "ASCII with no spaces: 'Cel' for °C)"
        )
    _Parser(code).main()
    return code


def is_code(code: object) -> bool:
    try:
        check(code)
    except ValidationError:
        return False
    return True
