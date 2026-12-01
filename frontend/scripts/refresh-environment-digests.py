#!/usr/bin/env python3
"""Update the pinned digests of the builder's environments
(src/utils/workflowEnvironments.ts) from Docker Hub. Run it from `frontend/`
when an image has an update:  python3 scripts/refresh-environment-digests.py"""

import json
import re
import urllib.request
from pathlib import Path

FILE = Path(__file__).resolve().parents[1] / "src/utils/workflowEnvironments.ts"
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


text = FILE.read_text()
for name in sorted(set(re.findall(r"'([\w./-]+:[\w.-]+)@sha256:[0-9a-f]{64}'", text))):
    text = re.sub(
        rf"'{re.escape(name)}@sha256:[0-9a-f]{{64}}'", f"'{name}@{digest(name)}'", text
    )
    print(name, "refreshed")
FILE.write_text(text)
