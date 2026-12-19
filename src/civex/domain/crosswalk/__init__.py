"""The crosswalk between civex and open research-data standards.

One declarative registry (`registry.yaml`) says, for every civex concept
(field types, restrictions, schema/collection/record/file/release
attributes), what each standard (Frictionless, JSON Schema, RO-Crate,
DataCite, BagIt, Darwin Core) does with it. Exporters, importers, the release
packager and the docs all read it; adapters read and write only their own
format.

    from civex.domain import crosswalk
    crosswalk.registry().cell("field.float.restriction.unit", "frictionless")
    crosswalk.supported_standards()

This is the module a host may import.
"""

from __future__ import annotations

from civex.domain.crosswalk.adapters import (
    ADAPTERS,
    Adapter,
    Files,
    Part,
    adapter_for,
    supported_standards,
)
from civex.domain.crosswalk.registry import (
    GRADES,
    Cell,
    Concept,
    Grade,
    Registry,
    RegistryError,
    Standard,
)
from civex.domain.crosswalk.registry import load as registry

__all__ = [
    "ADAPTERS",
    "GRADES",
    "Adapter",
    "Cell",
    "Concept",
    "Files",
    "Grade",
    "Part",
    "Registry",
    "RegistryError",
    "Standard",
    "adapter_for",
    "registry",
    "supported_standards",
]
