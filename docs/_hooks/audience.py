"""One set of sources, two sites: the public civex docs and a host's /help.

CIVEX_DOCS_AUDIENCE=desktop (default) builds everything. CIVEX_DOCS_AUDIENCE=host
leaves out every page whose front matter says ``audience: desktop`` (and its nav
entry), and keeps a shared page's one-line differences apart with markers:

    <!-- desktop -->  ...only on the public site...  <!-- /desktop -->
    <!-- host -->     ...only in a host's build...    <!-- /host -->

A host adds its own pages by listing them in its own mkdocs config's nav.
"""

from __future__ import annotations

import logging
import os
import posixpath
import re
from pathlib import Path

AUDIENCE = os.environ.get("CIVEX_DOCS_AUDIENCE", "desktop").strip() or "desktop"
_LINK = re.compile(r"(?<!!)\[([^\]]+)\]\(([^)\s#]+\.md)(#[^)\s]*)?\)")
_FRONT = re.compile(r"\A---\n(.*?)\n---\n", re.S)
_desktop_only: set[str] = set()
log = logging.getLogger("mkdocs.hooks.audience")


def _page_audience(path: Path) -> str | None:
    m = _FRONT.match(path.read_text(encoding="utf-8"))
    if not m:
        return None
    for line in m.group(1).splitlines():
        key, _, value = line.partition(":")
        if key.strip() == "audience":
            return value.strip()
    return None


def _prune(nav):
    out = []
    for item in nav:
        if isinstance(item, dict):
            ((title, value),) = item.items()
            if isinstance(value, list):
                value = _prune(value)
                if value:
                    out.append({title: value})
            elif value not in _desktop_only:
                out.append(item)
        elif item not in _desktop_only:
            out.append(item)
    return out


def on_config(config):
    if AUDIENCE == "desktop":
        return config
    docs = Path(config["docs_dir"])
    for md in docs.rglob("*.md"):
        rel = md.relative_to(docs).as_posix()
        if not rel.startswith("_") and _page_audience(md) == "desktop":
            _desktop_only.add(rel)
    config["nav"] = _prune(config["nav"])
    log.info("audience=%s: leaving out %d desktop pages", AUDIENCE, len(_desktop_only))
    return config


def on_files(files, config):
    if not _desktop_only:
        return files
    for f in [f for f in files if f.src_uri in _desktop_only]:
        files.remove(f)
    return files


def on_page_markdown(markdown, page, config, files):
    drop = "host" if AUDIENCE == "desktop" else "desktop"
    markdown = re.sub(
        rf"[ \t]*<!-- {drop} -->.*?<!-- /{drop} -->[ \t]*\n?", "", markdown, flags=re.S
    )
    if _desktop_only:
        # A shared page's link to a left-out page becomes its plain text.
        here = posixpath.dirname(page.file.src_uri)

        def unlink(m: re.Match[str]) -> str:
            target = posixpath.normpath(posixpath.join(here, m.group(2)))
            return m.group(1) if target in _desktop_only else m.group(0)

        markdown = _LINK.sub(unlink, markdown)
    keep = "desktop" if drop == "host" else "host"
    return re.sub(rf"^[ \t]*<!-- /?{keep} -->[ \t]*\n", "", markdown, flags=re.M)
