from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends, Query

from civex.context import AppContext
from civex.server.deps import get_ctx
from civex.server.models import (
    ImportBatchResponse,
    ImportRunRequest,
    ImportSheetResponse,
)

router = APIRouter(prefix="/import", tags=["import"])


@router.get("/inspect", response_model=ImportSheetResponse)
def inspect_spreadsheet(
    sha256: str = Query(
        pattern="^[0-9a-f]{64}$",
        description="The uploaded spreadsheet (a stored file).",
    ),
    filename: str = Query(description="Its name, which says if it is Excel or text."),
    sheet: str | None = Query(
        default=None, description="Which sheet of an Excel file."
    ),
    delimiters: list[str] = Query(
        default=[],
        description="Text files: split on all of these (a name such as tab, or a string); detected when empty.",
    ),
    merge: bool | None = Query(
        default=None,
        description="Text files: a run of separators counts as one (default: when a space is one).",
    ),
    ctx: AppContext = Depends(get_ctx, scope="function"),
):
    """Look inside an uploaded spreadsheet (CSV, TSV or Excel): its sheets, its
    columns with what each looks like, its first rows and how many rows it has.
    Upload it first with `PUT /files/stream`. A read: it writes nothing. Nothing is read from a path."""
    return asdict(
        ctx.import_svc.inspect(sha256, filename, sheet, delimiters or None, merge)
    )


@router.post("/run", response_model=ImportBatchResponse)
def import_rows(
    body: ImportRunRequest, ctx: AppContext = Depends(get_ctx, scope="function")
):
    """Bring in a part of the spreadsheet (`start`, `limit`) as records, making
    the kind of record and fields the choices call for if they aren't there. Call
    again with the next `start` until `done`. With `check`, nothing is kept: the
    answer is what the same call without it will give. Send an `X-Civex-Batch`
    header (see `POST /audit/batches`) so the whole import is one event in
    history."""
    with ctx.unlimited():
        return asdict(
            ctx.import_svc.run(body.spec(), body.start, body.limit, check=body.check)
        )
