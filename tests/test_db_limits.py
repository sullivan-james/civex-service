"""Deadlines for PostgreSQL work (`civex.db.limits`) and the anti-joins that keep
history queries linear.

The PostgreSQL half needs CIVEX_TEST_POSTGRES_URL naming a server it may create
databases on (a throwaway one); each test makes a database of its own."""

from __future__ import annotations

import ast
import os
import tomllib
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Iterator

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.dialects import postgresql

from civex.config import (
    DBConfig,
    DBLimits,
    load_config,
    parse_config,
    render_config,
)
from civex.db.models import AuditLog
from civex.domain.exceptions import ConfigError

_SERVER = os.environ.get("CIVEX_TEST_POSTGRES_URL")
pg = pytest.mark.skipif(not _SERVER, reason="CIVEX_TEST_POSTGRES_URL not set")

SRC = Path(__file__).resolve().parents[1] / "src" / "civex"


# -- settings ---------------------------------------------------------------


def test_deadlines_come_from_the_project_then_the_environment():
    assert DBLimits.for_config(DBConfig(url="x"), {}) == DBLimits()
    env = {"CIVEX_DB_STATEMENT_TIMEOUT": "90", "CIVEX_DB_CLIENT_CHECK_INTERVAL": "off"}
    from_env = DBLimits.for_config(DBConfig(url="x"), env)
    assert (from_env.statement_timeout, from_env.client_check_interval) == (90, 0)
    db = DBConfig(url="x", statement_timeout=5, idle_transaction_timeout=120)
    chosen = DBLimits.for_config(db, env)
    assert (chosen.statement_timeout, chosen.idle_transaction_timeout) == (5, 120)
    assert chosen.client_check_interval == 0
    with pytest.raises(ConfigError):
        DBLimits.from_env({"CIVEX_DB_STATEMENT_TIMEOUT": "-1"})


def test_the_deadlines_round_trip_through_config_toml(tmp_path: Path):
    text_ = '[db]\nurl = "sqlite:///x.db"\nstatement_timeout = 45\nclient_check_interval = "off"\n'
    config = parse_config(tomllib.loads(text_), tmp_path)
    assert config.db.statement_timeout == 45
    assert config.db.client_check_interval == 0
    assert config.db.idle_transaction_timeout is None
    again = parse_config(tomllib.loads(render_config(config)), tmp_path)
    assert again.db == config.db
    with pytest.raises(ConfigError):
        parse_config({"db": {"url": "x", "statement_timeout": "soon"}}, tmp_path)


# -- no NOT IN (SELECT ...) ---------------------------------------------------


def _not_in_subqueries(tree: ast.AST) -> list[int]:
    """Lines where `.not_in(...)`/`.notin_(...)` is handed a `select(...)`, or a
    name the same function assigned one to (a `.where`/`.distinct` chain on a
    select is still a select)."""

    def is_select(node: ast.AST) -> bool:
        while isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id == "select":
                return True
            if isinstance(func, ast.Attribute):
                node = func.value
            else:
                return False
        return False

    found: list[int] = []
    scopes = [
        n
        for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module))
    ]
    for scope in scopes:
        selects = {
            target.id
            for node in ast.walk(scope)
            if isinstance(node, ast.Assign) and is_select(node.value)
            for target in node.targets
            if isinstance(target, ast.Name)
        }
        for node in ast.walk(scope):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("not_in", "notin_")
                and node.args
            ):
                arg = node.args[0]
                if is_select(arg) or (isinstance(arg, ast.Name) and arg.id in selects):
                    found.append(node.lineno)
    return sorted(set(found))


def test_no_query_uses_not_in_a_subquery():
    """PostgreSQL can't make `x NOT IN (SELECT ...)` an anti-join; past
    `work_mem` it rescans the subquery for every row (hours on a big history).
    Write `~select(...).where(<correlation>).exists()` instead."""
    offenders = {
        str(path.relative_to(SRC)): lines
        for path in SRC.rglob("*.py")
        if (lines := _not_in_subqueries(ast.parse(path.read_text())))
    }
    assert offenders == {}


def test_the_lint_sees_both_spellings():
    code = (
        "def f():\n"
        "    used = select(A.id).where(A.x == 1)\n"
        "    q.where(B.id.not_in(used))\n"
        "    q.where(B.id.notin_(select(A.id)))\n"
        "    q.where(B.id.not_in(('a', 'b')))\n"
    )
    assert _not_in_subqueries(ast.parse(code)) == [3, 4]


# -- PostgreSQL ---------------------------------------------------------------


@pytest.fixture()
def pg_url() -> Iterator[str]:
    assert _SERVER
    name = f"civex_limits_{uuid.uuid4().hex[:12]}"
    admin = create_engine(_SERVER, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    yield _SERVER.rsplit("/", 1)[0] + f"/{name}"
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
    admin.dispose()


@pytest.fixture()
def pg_project(project_dir: Path, pg_url: str) -> Path:
    """The temp project, its database moved to a fresh PostgreSQL database, with
    a one-second statement deadline and a two-second idle one."""
    config_path = project_dir / "_civex" / "config.toml"
    config = load_config()
    db = replace(config.db, url=pg_url, statement_timeout=1, idle_transaction_timeout=2)
    config_path.write_text(render_config(replace(config, db=db)))
    return project_dir


def _orphan(ctx, n: int) -> None:
    for _ in range(n):
        ghost = uuid.uuid4()
        snap = {"id": str(ghost), "data": {"v": "x"}}
        ctx.audit_svc.log_change("update", "record", ghost, snap, snap)


@pg
def test_orphaned_history_is_an_anti_join_on_postgres(
    pg_project, ctx, make_schema, make_collection, make_record
):
    assert ctx._session.get_bind().dialect.name == "postgresql"
    make_schema("site", fields=[("name", "string")])
    make_collection("survey")
    kept = make_record("survey", "site", {"name": "kept"})
    ctx.record_svc.update(str(kept.id), {"name": "kept-2"})
    _orphan(ctx, 3)
    ctx.commit()

    audit = ctx.audit_svc
    query = ctx._session.query(AuditLog).filter(
        *audit._orphaned(), *audit._holds_values()
    )
    sql = str(
        query.statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    plan = "\n".join(row[0] for row in ctx._session.execute(text(f"EXPLAIN {sql}")))
    assert "Anti Join" in plan, plan
    assert "SubPlan" not in plan, plan

    assert audit.count_orphaned_records() == 3
    assert ctx.retention_svc.forget_purged(dry_run=False) == 3
    ctx.commit()
    assert audit.count_orphaned_records() == 0
    # The kept record's history is untouched.
    assert len(ctx.history_svc.page(entity_id=kept.id, limit=10)) == 2


def _setting(conn, name: str) -> str:
    return conn.execute(text(f"SHOW {name}")).scalar()


@pg
def test_requests_get_the_deadlines_and_other_work_does_not(pg_project):
    from civex.context import _get_engine
    from civex.db.migrate import ensure_schema_current
    from civex.project import Project
    from civex.server.app import create_app
    from civex.server.deps import get_ctx

    app = create_app()

    @app.get("/_t/settings")
    def settings(ctx=Depends(get_ctx)):
        s = ctx._session
        return {
            "statement": _setting(s, "statement_timeout"),
            "idle": _setting(s, "idle_in_transaction_session_timeout"),
        }

    @app.get("/_t/slow")
    def slow(ctx=Depends(get_ctx)):
        ctx._session.execute(text("SELECT pg_sleep(1.5)"))
        return {}

    @app.get("/_t/slow-but-long-work")
    def long_work(ctx=Depends(get_ctx)):
        with ctx.unlimited():
            ctx._session.execute(text("SELECT 1"))
            ctx.commit()  # still lifted in the next transaction
            ctx._session.execute(text("SELECT pg_sleep(1.5)"))
            return {"statement": _setting(ctx._session, "statement_timeout")}

    @app.get("/_t/sync/v1/settings")
    def sync_settings(ctx=Depends(get_ctx)):
        s = ctx._session
        return {
            "statement": _setting(s, "statement_timeout"),
            "idle": _setting(s, "idle_in_transaction_session_timeout"),
        }

    client = TestClient(app, raise_server_exceptions=False)
    assert client.get("/_t/settings").json() == {"statement": "1s", "idle": "2s"}
    answer = client.get("/_t/slow")
    assert answer.status_code == 503, answer.text
    assert "took too long" in answer.json()["detail"]
    assert "Retry-After" in answer.headers
    assert client.get("/_t/slow-but-long-work").json() == {"statement": "0"}
    # A sync request applies pushes: longer statements. It holds no transaction
    # while it moves bytes, so the idle deadline applies to it as well.
    assert client.get("/_t/sync/v1/settings").json() == {
        "statement": "4s",
        "idle": "2s",
    }

    # Anything else on the same engine: none, and the client check is on.
    db = load_config().db
    engine = _get_engine(db.url, DBLimits.for_config(db).client_check_interval)
    with engine.connect() as conn:
        assert _setting(conn, "statement_timeout") == "0"
        assert _setting(conn, "idle_in_transaction_session_timeout") == "0"
        assert _setting(conn, "client_connection_check_interval") == "10s"
        conn.rollback()  # a rollback does not undo it
        assert _setting(conn, "client_connection_check_interval") == "10s"
        conn.execute(text("SELECT pg_sleep(1.5)"))  # longer than the request's
    # Migrations run on their own connection, so never under the deadline.
    ensure_schema_current(create_engine(db.url))

    # A host's own engine is the host's: nothing is set on it.
    host_engine = create_engine(db.url)
    app.state.project_resolver = lambda request: replace(
        Project.local(load_config()), engine=host_engine, migrated=True
    )
    assert client.get("/_t/settings").json() == {"statement": "0", "idle": "0"}
    with host_engine.connect() as conn:
        assert _setting(conn, "client_connection_check_interval") == "0"
    host_engine.dispose()
