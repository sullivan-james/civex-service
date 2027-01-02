"""A multipart upload, read once the caller has been let in.

A route that declares an `UploadFile` has the whole body written to a temporary
file before any of its dependencies run, whoever sent it. One that calls
`uploaded_file` reads it from inside the route, after they have.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, Request
from starlette.datastructures import UploadFile

#: `openapi_extra` for such a route: the body it takes, as `UploadFile` says it.
FILE_BODY: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {
                        "file": {
                            "type": "string",
                            "contentMediaType": "application/octet-stream",
                            "title": "File",
                        }
                    },
                }
            }
        },
    }
}


async def uploaded_file(request: Request) -> UploadFile:
    """The upload's `file` part; 422 when there isn't one."""
    file = (await request.form()).get("file")
    if not isinstance(file, UploadFile):
        raise HTTPException(422, detail="A 'file' part holding the file is needed")
    return file
