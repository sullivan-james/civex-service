"""An import's preview (`services/import_preview`) served as a project of its
own at `/previews/<id>/`: the same app and API over the copy, with no chrome,
so the import page shows the collection's ordinary page inside itself.

Only looking, and what the import can do too: changing values and deleting
records. Anything else that writes is refused here, before its route.
"""

from __future__ import annotations

import re
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from civex.project import Project
from civex.server.app_page import render_app_page
from civex.server.errors import register_error_handlers
from civex.services import import_preview

PATH = "/previews"

# What may be sent besides a GET: questions asked by POST, then changes.
_ASKS = re.compile(
    r"/api/(?:"
    r"records/(?:labels|delete-preview|summary|quality|quality/records|points"
    r"|open-notes|bulk-edit/plan|move/plan)"
    r"|schemas/from-filename/preview|schemas/[^/]+/preview-name"
    r"|schemas/[^/]+/fields/preview-formula|schemas/[^/]+/views/preview"
    r"|file-access/(?:plan|files)|analytics/.*"
    r"|records/bulk-edit|records/bulk-delete|records/restore-selected"
    r"|records/[^/]+/restore|audit/batches|audit/batches/[^/]+/revert"
    r"|audit/[^/]+/revert)"
)
_RECORD = re.compile(r"/api/(?:records/[^/]+|collections/[^/]+/records)")


def allowed(method: str, path: str) -> bool:
    if method in ("GET", "HEAD", "OPTIONS"):
        return True
    if method == "POST":
        return _ASKS.fullmatch(path) is not None
    return method in ("PATCH", "DELETE") and _RECORD.fullmatch(path) is not None


def _project(request: Request) -> Project:
    return import_preview.get(request.path_params["preview_id"]).project


def previews_app(dist: Path) -> FastAPI:
    """The app every preview is served by; `dist` is the built frontend."""
    from civex.server.app import api_routers

    app = FastAPI(openapi_url=None)
    app.state.project_resolver = _project
    register_error_handlers(app)

    @app.middleware("http")
    async def only_what_the_import_can_do(request: Request, call_next):  # noqa: ANN001, ANN202
        path = "/" + request.url.path.partition(f"{PATH}/")[2].partition("/")[2]
        if not allowed(request.method, path):
            return JSONResponse(
                {
                    "detail": "This is a preview: change values or delete records "
                    "here, and do the rest once the files are in."
                },
                status_code=403,
            )
        return await call_next(request)

    for router, _ in api_routers(import_preview.FEATURES):
        app.include_router(router, prefix="/api")
    if (dist / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=str(dist / "assets")))

    @app.get("/{full_path:path}", include_in_schema=False)
    def page(request: Request, full_path: str) -> HTMLResponse:
        preview_id = request.path_params["preview_id"]
        import_preview.get(preview_id)  # gone: says so
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(404, detail="A preview doesn't have that.")
        if not (dist / "index.html").is_file():
            # A server run from source without `npm run build`: the preview's
            # API still answers, there is no app to show it in.
            raise HTTPException(503, detail="The app has not been built.")
        return HTMLResponse(
            render_app_page(
                dist, base=f"{PATH}/{preview_id}/", boot={"chrome": "embedded"}
            ),
            headers={"Cache-Control": "no-cache"},
        )

    return app
