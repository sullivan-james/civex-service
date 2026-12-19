"""a8e4c2f6d1b9: `enum` fields become `string`, their history with them."""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import Engine

from civex.db.models import _JSON


_PRE = "c3e8a1f5d7b2"
_POST = "a8e4c2f6d1b9"
_WHEN = datetime(2026, 12, 1)

_schemas = sa.table(
    "schemas",
    sa.column("id", sa.Uuid()),
    sa.column("name", sa.String()),
    sa.column("created_at", sa.DateTime()),
)
_fields = sa.table(
    "fields",
    sa.column("id", sa.Uuid()),
    sa.column("schema_id", sa.Uuid()),
    sa.column("name", sa.String()),
    sa.column("dtype", sa.String()),
    sa.column("required", sa.Boolean()),
    sa.column("restrictions", _JSON),
    sa.column("created_at", sa.DateTime()),
)
_audit = sa.table(
    "audit_log",
    sa.column("id", sa.Uuid()),
    sa.column("action", sa.String()),
    sa.column("entity_type", sa.String()),
    sa.column("entity_id", sa.Uuid()),
    sa.column("old_data", _JSON),
    sa.column("new_data", _JSON),
    sa.column("delta", _JSON),
    sa.column("format", sa.SmallInteger()),
    sa.column("timestamp", sa.DateTime()),
)
_conflicts = sa.table(
    "sync_conflicts",
    sa.column("id", sa.Uuid()),
    sa.column("kind", sa.String()),
    sa.column("entity_type", sa.String()),
    sa.column("entity_id", sa.Uuid()),
    sa.column("field", sa.String()),
    sa.column("yours", _JSON),
    sa.column("theirs", _JSON),
    sa.column("created_at", sa.DateTime()),
)


def test_enum_fields_and_their_history_become_string(
    migration_engine: Engine,
    alembic_cfg: Config,
) -> None:
    cfg = alembic_cfg
    schema, field, other = (uuid.uuid4() for _ in range(3))
    choices = {"choices": ["a", "b"]}
    snapshot = {"id": str(field), "name": "kind", "dtype": "enum"}
    with migration_engine.connect() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, _PRE)
        conn.execute(
            _schemas.insert().values(id=schema, name="sample", created_at=_WHEN)
        )
        for fid, name, dtype in ((field, "kind", "enum"), (other, "code", "string")):
            conn.execute(
                _fields.insert().values(
                    id=fid,
                    schema_id=schema,
                    name=name,
                    dtype=dtype,
                    required=False,
                    restrictions=choices,
                    created_at=_WHEN,
                )
            )
        entries = [
            ("create", snapshot, None, 1),
            (
                "update",
                {"id": str(field), "dtype": "enum"},
                {"dtype": {"before": "string", "after": "enum"}},
                2,
            ),
        ]
        for action, new, delta, fmt in entries:
            conn.execute(
                _audit.insert().values(
                    id=uuid.uuid4(),
                    action=action,
                    entity_type="field",
                    entity_id=field,
                    old_data=None,
                    new_data=new,
                    delta=delta,
                    format=fmt,
                    timestamp=_WHEN,
                )
            )
        for column, value in (("dtype", "enum"), ("label", "enum")):
            conn.execute(
                _conflicts.insert().values(
                    id=uuid.uuid4(),
                    kind="edit",
                    entity_type="field",
                    entity_id=field,
                    field=column,
                    yours=value,
                    theirs="x",
                    created_at=_WHEN,
                )
            )
        conn.commit()

        command.upgrade(cfg, _POST)
        conn.commit()

        rows = conn.execute(
            sa.select(_fields.c.name, _fields.c.dtype, _fields.c.restrictions)
        ).all()
        assert {r.name: r.dtype for r in rows} == {"kind": "string", "code": "string"}
        assert all(r.restrictions == choices for r in rows)
        history = conn.execute(
            sa.select(_audit.c.new_data, _audit.c.delta).order_by(_audit.c.format)
        ).all()
        assert history[0].new_data["dtype"] == "string"
        assert history[1].new_data["dtype"] == "string"
        assert history[1].delta == {"dtype": {"before": "string", "after": "string"}}
        kept = conn.execute(sa.select(_conflicts.c.field, _conflicts.c.yours)).all()
        # A conflict over the type is renamed; one over a label that says
        # "enum" is somebody's text and stays.
        assert {k: v for k, v in kept} == {
            "dtype": "string",
            "label": "enum",
        }
