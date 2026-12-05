"""A binary file of a workflow's folder reaches the library over the wire, and a
refused request says which field was wrong."""

import json

from civex.server.routers.sync_peer import LibraryItemBody
from civex.services.http_wire import detail_of


class _Reply:
    def __init__(self, body: dict):
        self.body = json.dumps(body).encode()


def test_binary_item_needs_no_content():
    item = LibraryItemBody(
        kind="script", name="steps/w/lib/a.jar", sha256="ab" * 32, size=5, binary=True
    )
    assert item.binary and item.content is None


def test_validation_detail_names_the_field():
    reply = _Reply(
        {
            "detail": "Request validation failed",
            "errors": [
                {"loc": ["body", "items", 4, "content"], "msg": "Field required"}
            ],
        }
    )
    assert detail_of(reply) == (
        "Request validation failed (items.4.content: Field required)"
    )
