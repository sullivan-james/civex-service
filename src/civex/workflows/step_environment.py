"""What a step ran in, kept with its result so "it works on my machine" can be
checked from a run page: a small, bounded dict. `{"where": "image", ...}` for a
container, `{"where": "this machine", ...}` for the machine's own tools. The
facts are gathered once per process (a tool is asked its version once)."""

from __future__ import annotations

import platform
import re
import subprocess
from functools import lru_cache
from typing import Any

from civex.processes import find_program

MACHINE = "this machine"
IMAGE = "image"
_MAX = 200  # characters of any one value
_ASK_SECONDS = 5.0


def _clip(text: object) -> str:
    return str(text).strip().splitlines()[0][:_MAX] if str(text).strip() else ""


def _first_line(argv: list[str]) -> str:
    try:
        done = subprocess.run(
            argv, capture_output=True, text=True, timeout=_ASK_SECONDS
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return _clip(done.stdout or done.stderr) if done.returncode == 0 else ""


@lru_cache(maxsize=8)
def _tool_version(path: str) -> str:
    return _first_line([path, "--version"])


@lru_cache(maxsize=1)
def _os_name() -> str:
    name = platform.system() or "unknown"
    if name == "Linux":
        try:
            pretty = platform.freedesktop_os_release().get("PRETTY_NAME")
        except OSError:
            pretty = None
        if pretty:
            return _clip(pretty)
    if name == "Darwin":
        return f"macOS {platform.mac_ver()[0]}".strip()
    return _clip(f"{name} {platform.release()}")


@lru_cache(maxsize=1)
def _civex_version() -> str:
    try:
        from importlib.metadata import version

        return version("civex")
    except Exception:  # noqa: BLE001 - not installed as a package
        return ""


@lru_cache(maxsize=16)
def machine_facts(shell: str | None = None) -> dict[str, Any]:
    """The facts of this machine for a step run by `shell` (a command like
    `bash -e`, or None for the default). Cached per process."""
    words = (shell or "bash").split()
    found = find_program(words[0]) if words else None
    facts: dict[str, Any] = {
        "where": MACHINE,
        "os": _os_name(),
        "arch": platform.machine(),
        "shell": words[0] if words else "bash",
        "python": platform.python_version(),
        "civex": _civex_version(),
    }
    if found:
        facts["shell_version"] = _tool_version(found)
    uv = find_program("uv")
    if uv:
        facts["uv"] = _tool_version(uv).removeprefix("uv ")
    return {k: v for k, v in facts.items() if v}


@lru_cache(maxsize=1)
def docker_version(docker: str) -> str:
    return _first_line([docker, "--version"]).removeprefix("Docker version ")


@lru_cache(maxsize=32)
def image_digest(docker: str, image: str) -> str:
    """The resolved image id (or repo digest) of a local image; "" if unknown."""
    out = _first_line(
        [
            docker,
            "image",
            "inspect",
            "--format",
            "{{if .RepoDigests}}{{index .RepoDigests 0}}{{else}}{{.Id}}{{end}}",
            image,
        ]
    )
    return out if re.fullmatch(r"[\w./:@-]+", out) else ""


def image_facts(docker: str, image: str) -> dict[str, Any]:
    facts: dict[str, Any] = {"where": IMAGE, "image": _clip(image)}
    digest = image_digest(docker, image)
    if digest:
        facts["digest"] = digest
    version = docker_version(docker)
    if version:
        facts["docker"] = version
    return facts


def missing_image_warning(image: str | None, env: dict[str, Any] | None) -> dict | None:
    """The run warning for a step that names an `image` but ran on this machine,
    where nothing holds it to the workflow's permissions."""
    if image and env and env.get("where") == MACHINE:
        return {
            "level": "warn",
            "message": "Ran with this computer's own tools, not in its image: "
            "Docker isn't installed here. Its programs could reach your files and "
            "the internet, whatever the workflow's permissions say.",
        }
    return None


def bounded(env: Any) -> dict[str, str]:
    """A host's `environment` as a small dict of short strings."""
    if not isinstance(env, dict):
        return {}
    return {
        _clip(k)[:40]: _clip(v)
        for k, v in list(env.items())[:20]
        if str(k).strip() and v not in (None, "")
    }


__all__ = ["bounded", "image_facts", "machine_facts", "missing_image_warning"]
