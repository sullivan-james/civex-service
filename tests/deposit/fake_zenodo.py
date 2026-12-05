"""A small InvenioRDM records server on a local port, for deposit tests.

Never the real Zenodo. Holds drafts, files, a reserved DOI and publishing in
memory; fails on demand (`fail`: a list of (method, path-fragment, status)
used once each) and can corrupt a stored file (`corrupt`).
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

TOKEN = "test-token"


class FakeZenodo:
    def __init__(self) -> None:
        self.communities = {"birds"}
        self.records: dict[str, dict[str, Any]] = {}
        self.log: list[tuple[str, str]] = []
        self.fail: list[tuple[str, str, int]] = []
        self.corrupt = False
        self.scopes_ok = True
        self._legacy = False
        self._next = 1000
        self._lock = threading.Lock()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:
                pass

            def _go(self) -> None:
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                with fake._lock:
                    status, out = fake._handle(
                        self.command, self.path, self.headers, raw
                    )
                data = json.dumps(out).encode() if out is not None else b""
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PUT = do_DELETE = _go

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> FakeZenodo:
        self._thread.start()
        return self

    def __exit__(self, *a: Any) -> None:
        self.server.shutdown()
        self.server.server_close()

    # -- behaviour ---------------------------------------------------------

    def calls(self, method: str, fragment: str) -> int:
        return sum(1 for m, p in self.log if m == method and fragment in p)

    def _handle(self, method: str, path: str, headers: Any, raw: bytes):
        self.log.append((method, path))
        # Plain application/json gets Zenodo's LEGACY deposit shape (no `pids`,
        # the DOI at top-level `doi`); only the InvenioRDM media type gets pids.
        self._legacy = "inveniordm" not in (headers.get("Accept") or "")
        if headers.get("Authorization") != f"Bearer {TOKEN}":
            return 401, {"message": "The server could not verify the credentials."}
        for i, (m, frag, status) in enumerate(self.fail):
            if m == method and frag in path:
                del self.fail[i]
                return status, {"message": "injected"}
        if not self.scopes_ok and method != "GET":
            return 403, {"message": "Permission denied."}
        body = (
            json.loads(raw)
            if raw and headers.get("Content-Type") == "application/json"
            else None
        )
        if method == "GET" and path.startswith("/api/user/records"):
            return 200, {"hits": {"hits": []}}
        if (method, path) == ("POST", "/api/records"):
            self._next += 1
            rid = str(self._next)
            self.records[rid] = {
                "draft": body,
                "files": {},
                "published": False,
                "doi": None,
                "has_draft": True,
            }
            return 201, self._view(rid)
        m = re.fullmatch(r"/api/records/(\w+)(/.*)?", path)
        if not m:
            return 404, {"message": "no such route"}
        rid, rest = m.group(1), m.group(2) or ""
        rec = self.records.get(rid)
        if rec is None:
            return 404, {"message": "not found"}
        if rest == "" and method == "GET":
            return (
                (200, self._view(rid))
                if rec["published"]
                else (404, {"message": "not found"})
            )
        if rest == "/communities" and method == "POST":
            if not rec["published"]:
                return 400, {"message": "not published"}
            out, errors = [], []
            for c in body["communities"]:
                if c["id"] in self.communities:
                    rec.setdefault("asked", []).append(c["id"])
                    out.append(
                        {"community_id": c["id"], "request": {"status": "submitted"}}
                    )
                else:
                    errors.append(
                        {"community_id": c["id"], "message": "Community not found."}
                    )
            return 201, {"processed": out, "errors": errors}
        if rest == "/draft" and method == "POST" and rec["published"]:
            # Edit a published record: a draft of it, DOI and files kept.
            rec["has_draft"] = True
            rec["edits"] = rec.get("edits", 0) + 1
            return 201, self._view(rid)
        if not rec["has_draft"]:
            return 404, {"message": "no draft"}
        if rest == "/draft":
            if method == "GET":
                return 200, self._view(rid)
            if method == "PUT":
                rec["draft"] = body
                if rec["doi"] and "pids" not in body:
                    pass  # a draft updated without its pids loses the reserved DOI
                    rec["doi"] = None
                return 200, self._view(rid)
            if method == "DELETE":
                if rec["published"]:
                    rec["has_draft"] = False
                else:
                    del self.records[rid]
                return 204, None
        if rest == "/draft/pids/doi" and method == "POST":
            if rec["doi"]:
                return 400, {"message": "PID already exists"}
            rec["doi"] = f"10.5072/zenodo.{rid}"
            return 201, self._view(rid)
        if rest == "/draft/files":
            if method == "GET":
                return 200, {
                    "entries": [self._file(k, f) for k, f in rec["files"].items()]
                }
            if method == "POST":
                for item in body:
                    if item["key"] in rec["files"]:
                        return 400, {"message": "file exists"}
                    rec["files"][item["key"]] = {"status": "pending", "data": None}
                return 201, {
                    "entries": [
                        self._file(i["key"], rec["files"][i["key"]]) for i in body
                    ]
                }
        fm = re.fullmatch(r"/draft/files/([^/]+)(/content|/commit)?", rest)
        if fm:
            from urllib.parse import unquote

            key, tail = unquote(fm.group(1)), fm.group(2)
            f = rec["files"].get(key)
            if f is None:
                return 404, {"message": "no such file"}
            if tail == "/content" and method == "PUT":
                f["data"] = raw + (b"!" if self.corrupt else b"")
                return 200, self._file(key, f)
            if tail == "/commit" and method == "POST":
                if f["data"] is None:
                    return 400, {"message": "no content"}
                f["status"] = "completed"
                return 200, self._file(key, f)
            if tail is None and method == "DELETE":
                del rec["files"][key]
                return 204, None
        if rest == "/draft/actions/publish" and method == "POST":
            d = (rec["draft"] or {}).get("metadata") or {}
            errors = []
            if not d.get("creators"):
                errors.append(
                    {"field": "metadata.creators", "messages": ["Missing data."]}
                )
            if any(f["status"] != "completed" for f in rec["files"].values()):
                errors.append(
                    {"field": "files", "messages": ["Files are not committed."]}
                )
            if errors:
                return 400, {"message": "Validation error", "errors": errors}
            if rec["published"] and not rec["doi"]:
                return 400, {
                    "message": "Validation error",
                    "errors": [
                        {
                            "field": "pids",
                            "messages": ["A published record keeps its DOI."],
                        }
                    ],
                }
            rec["published"] = True
            rec["has_draft"] = False
            rec["public"] = rec["draft"]
            rec["doi"] = rec["doi"] or f"10.5072/zenodo.{rid}"
            return 202, self._view(rid)
        return 404, {"message": "no such route"}

    def _file(self, key: str, f: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {"key": key, "status": f["status"]}
        if f["status"] == "completed":
            out["size"] = len(f["data"])
            out["checksum"] = "md5:" + hashlib.md5(f["data"]).hexdigest()
        return out

    def _view(self, rid: str) -> dict[str, Any]:
        rec = self.records[rid]
        out: dict[str, Any] = {
            "id": rid,
            "links": {"self_html": f"{self.url}/uploads/{rid}"},
            "is_published": rec["published"],
            "access": (rec["draft"] or {}).get("access") or {},
            "metadata": (rec["draft"] or {}).get("metadata") or {},
        }
        if self._legacy:
            out["doi"] = rec["doi"] or ""
        elif rec["doi"]:
            out["pids"] = {
                "doi": {
                    "identifier": rec["doi"],
                    "provider": "datacite",
                    "client": "datacite",
                }
            }
        return out
