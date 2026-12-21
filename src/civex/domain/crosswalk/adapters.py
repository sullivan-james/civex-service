"""Adapters: the code that reads and writes one standard's format.

An adapter reads and writes only its own format; every term, grade and
`civex:` property name it uses comes from the registry. A standard is
*supported* when an adapter for it is listed in `ADAPTERS`, and from then on
the registry check holds it to a verified cell for every civex concept, and
the adapter contract test round-trips it.

`ADAPTERS` is a fixed tuple, like the built-in steps: an adapter is added by
listing it here, never registered at runtime.
"""

from __future__ import annotations

from typing import Any, Literal, Protocol, runtime_checkable

from civex.domain.crosswalk.bagit import BAGIT
from civex.domain.crosswalk.datacite import DATACITE
from civex.domain.crosswalk.frictionless import FRICTIONLESS

#: What an adapter can carry. `design` is the plain document of
#: `domain/design.py` (schemas, fields, collections); `data` is records and
#: files; `release` is a release's citation and package.
Part = Literal["design", "data", "release"]

#: A standard's output: file name -> bytes.
Files = dict[str, bytes]


@runtime_checkable
class Adapter(Protocol):
    #: The registry's key for the standard (`frictionless`, `bagit`, ...).
    standard: str
    #: What people call it, e.g. "Frictionless Data Package".
    name: str
    #: The version of the standard it writes, e.g. "2.0".
    version: str
    exports: frozenset[Part]
    imports: frozenset[Part]

    def export(self, part: Part, document: Any) -> Files:
        """`document` written in the standard's format."""
        ...

    def import_(self, part: Part, files: Files) -> Any:
        """A civex document read back from the standard's format."""
        ...

    def validate(self, files: Files) -> list[str]:
        """What the standard's own validator says is wrong (empty: valid)."""
        ...


ADAPTERS: tuple[Adapter, ...] = (DATACITE, BAGIT, FRICTIONLESS)


def supported_standards(adapters: tuple[Adapter, ...] = ADAPTERS) -> frozenset[str]:
    return frozenset(a.standard for a in adapters)


def adapter_for(
    standard: str, adapters: tuple[Adapter, ...] = ADAPTERS
) -> Adapter | None:
    return next((a for a in adapters if a.standard == standard), None)
