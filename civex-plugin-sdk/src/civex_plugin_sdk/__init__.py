"""SDK for authoring out-of-process (subprocess/container tier) civex workflow plugins.

Subclass `Plugin`, declare `id`/`name`/`inputs`/`outputs`/`Config`,
implement `invoke()`, and call `serve()` (Tier 1) or `serve_container()`
(Tier 2) from the plugin script's `__main__` -- see
docs/extending/writing-a-plugin.md for the full authoring guide.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # the names below, for type checkers and editors
    from civex_plugin_sdk.ctx import Ctx
    from civex_plugin_sdk.errors import (
        CapabilityDeniedError,
        ConfigValidationError,
        PluginError,
        RpcError,
    )
    from civex_plugin_sdk.plugin import Plugin
    from civex_plugin_sdk.plugin_base import IO_TYPES, IOSpec, PluginBase
    from civex_plugin_sdk.protocol import PROTOCOL_VERSION
    from civex_plugin_sdk.serve import serve, serve_container

# Imported on first use, not here: the plugin classes need pydantic, and a step
# script (`civex_plugin_sdk.step`, standard library only) must import in a bare
# Python with nothing installed.
_LAZY = {
    "Ctx": "ctx",
    "CapabilityDeniedError": "errors",
    "ConfigValidationError": "errors",
    "PluginError": "errors",
    "RpcError": "errors",
    "Plugin": "plugin",
    "IO_TYPES": "plugin_base",
    "IOSpec": "plugin_base",
    "PluginBase": "plugin_base",
    "PROTOCOL_VERSION": "protocol",
    "serve": "serve",
    "serve_container": "serve",
}


def __getattr__(name: str) -> Any:
    module = _LAZY.get(name)
    if module is None:
        raise AttributeError(f"module 'civex_plugin_sdk' has no attribute {name!r}")
    value = getattr(importlib.import_module(f"civex_plugin_sdk.{module}"), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted([*globals(), *_LAZY])


__all__ = [
    "Ctx",
    "IOSpec",
    "IO_TYPES",
    "PROTOCOL_VERSION",
    "Plugin",
    "PluginBase",
    "serve",
    "serve_container",
    "PluginError",
    "CapabilityDeniedError",
    "ConfigValidationError",
    "RpcError",
]
