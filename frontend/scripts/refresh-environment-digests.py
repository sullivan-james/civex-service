#!/usr/bin/env python3
"""Update the pinned digests of the builder's environments
(src/utils/workflowEnvironments.ts) and of civex's defaults for a step's code
file (src/civex/workflows/languages.py) from Docker Hub. Run it from
`frontend/` when an image has an update:
python3 scripts/refresh-environment-digests.py"""

import json
import re
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = [
    ROOT / "frontend/src/utils/workflowEnvironments.ts",
    ROOT / "src/civex/workflows/languages.py",
]
ACCEPT = ", ".join(
    [
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    ]
)


def digest(name: str) -> str:
    repo, tag = name.rsplit(":", 1)
    repo = repo if "/" in repo else f"library/{repo}"
    with urllib.request.urlopen(
        f"https://auth.docker.io/token?service=registry.docker.io&scope=repository:{repo}:pull"
    ) as r:
        token = json.load(r)["token"]
    req = urllib.request.Request(
        f"https://registry-1.docker.io/v2/{repo}/manifests/{tag}",
        method="HEAD",
        headers={"Authorization": f"Bearer {token}", "Accept": ACCEPT},
    )
    with urllib.request.urlopen(req) as r:
        return r.headers["Docker-Content-Digest"]


found: dict[str, str] = {}
for file in FILES:
    text = file.read_text()
    for name in sorted(set(re.findall(r"['\"]([\w./-]+:[\w.-]+)@sha256:[0-9a-f]{64}['\"]", text))):
        if name not in found:
            found[name] = digest(name)
            print(name, "refreshed")
        text = re.sub(
            rf"(['\"]){re.escape(name)}@sha256:[0-9a-f]{{64}}(['\"])",
            rf"\g<1>{name}@{found[name]}\g<2>",
            text,
        )
    file.write_text(text)
