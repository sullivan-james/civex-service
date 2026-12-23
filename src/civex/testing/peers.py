"""Helpers for tests that play devices against an authority."""

from __future__ import annotations

from collections.abc import Callable
import json
import os
import time
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any

from civex import keys, user_state
from civex.db import write_guard
from civex.domain.exceptions import CivexError
from civex.domain.sync import (
    ENTITY_ORDER,
    PROTOCOL_MAX,
    DeviceCredentials,
    Joined,
    OpResult,
    Principal,
    PushResult,
    SyncEntry,
    SyncError,
    session_answer,
    session_request,
    snapshot_cursor,
)


def device_uuid(name: str) -> str:
    """A device id for a test device of this name: the same every time."""
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, name))


def wire(obj: Any) -> Any:
    """Send something over a wire: what arrives is what JSON would carry."""
    return json.loads(json.dumps(obj))


def join(authority, device) -> None:
    """Make `device` a copy of `authority` as it is now, as joining would."""
    head = authority.authority_svc.head()  # (numbers its own changes, as a join)
    authority.commit()
    for kind in ENTITY_ORDER:
        after = None
        while True:
            items = authority.sync_repo.snapshots_page(kind, after, 200)
            for snap in items:
                device.sync_repo.apply_snapshot(kind, wire(snap))
            if len(items) < 200:
                break
            after = snapshot_cursor(items[-1])
    device.sync_repo.set_cursor(head)
    device.sync_repo.mark_all_synced()
    device.commit()


def push(
    authority, device, name: str = "laptop", device_id: str | None = None
) -> PushResult:
    """Send everything `device` has not sent, to `authority`, and record the
    answers on the device, as the client does."""
    entries = [
        SyncEntry.from_dict(wire(e.to_dict()))
        for e in device.sync_repo.pending_entries(1000)
    ]
    result = authority.authority_svc.push(
        principal(authority, name, device_id), entries
    )
    authority.commit()
    result = PushResult.from_dict(wire(result.to_dict()))
    device.sync_repo.mark_sent(result.results)
    device.commit()
    return result


def principal(authority, name: str, device_id: str | None = None) -> Principal:
    """The device called `name` as the authority's authenticator would prove
    it: allowed (given a token) the first time it is asked for."""
    device_id = device_id or device_uuid(name)
    found = authority.sync_repo.device_named(name) or authority.sync_repo.add_device(
        name, device_id, keys.public_of(keys.new_private_key())
    )
    return Principal(found.name, found.id, device_id)


def statuses(result: PushResult) -> list[str]:
    return [r.status for r in result.results]


def by_status(result: PushResult, status: str) -> list[OpResult]:
    return [r for r in result.results if r.status == status]


def snapshots(ctx) -> dict[str, list[dict]]:
    return {k: ctx.sync_repo.snapshots_page(k, None, 1000) for k in ENTITY_ORDER}


def new_id() -> str:
    return str(uuid.uuid4())


class Loopback:
    """A transport that calls an authority in this process, carrying real JSON
    both ways, as a device on a network would see it. It joins and signs in as
    the HTTP transport does: with the device's key, checking the authority's
    signature, and it is refused once the device is revoked."""

    def __init__(self, authority, credentials: DeviceCredentials) -> None:
        self._authority = authority
        self._credentials = credentials
        self._token: str | None = None
        self.calls: list[str] = []
        # The device's own database: the authority answers on the same thread,
        # and its writes are not the device's (`_net`). Set by `_use`.
        self.device_engine: Any = None
        # JSON bytes answered so far, as the HTTP transport counts them.
        self.bytes_received = 0

    def _net(self, name: str) -> None:
        """A request goes out: as over a network, the device must not hold a
        write transaction open while it waits (`civex.db.write_guard`)."""
        write_guard.check(f"the {name} request", only=self.device_engine)
        self.calls.append(name)

    def join(self, invite):
        self._net("join")
        creds = self._credentials
        joined = self._authority.device_keys.join(
            invite, creds.device_id, keys.public_of(creds.private_key)
        )
        self._authority.commit()
        joined = Joined.from_dict(wire(joined.to_dict()))
        self._credentials = replace(creds, authority_key=joined.authority_key)
        return joined

    def request_login(self):
        self._net("request_login")
        creds = self._credentials
        started = self._authority.device_keys.request_login(
            creds.device_id, keys.public_of(creds.private_key)
        )
        self._authority.commit()
        from civex.domain.sync import LoginStarted

        return LoginStarted.from_dict(wire(started.to_dict()))

    def poll_login(self, device_code):
        self._net("poll_login")
        joined = self._authority.device_keys.poll_login(device_code)
        self._authority.commit()
        if joined is None:
            return None
        joined = Joined.from_dict(wire(joined.to_dict()))
        self._credentials = replace(
            self._credentials, authority_key=joined.authority_key
        )
        return joined

    def _svc(self):
        svc = self._authority.authority_svc
        if self._token is not None:
            try:
                self._device = svc.authenticate(self._token)
                return svc
            except SyncError:  # no longer good: sign in again, as HTTP does
                self._token = None
        self._sign_in()
        self._device = svc.authenticate(self._token)
        return svc

    def _sign_in(self) -> None:
        creds = self._credentials
        if self._token is None:
            if not creds.authority_key:
                raise SyncError("Not joined", retryable=False)
            at = int(time.time())
            signature = keys.sign(
                creds.private_key,
                session_request(creds.authority_key, creds.device_id, at),
            )
            grant = self._authority.device_keys.start_session(
                creds.device_id, at, signature
            )
            self._authority.commit()
            assert keys.verifies(
                creds.authority_key, session_answer(signature), grant.signature
            )
            self._token = grant.token

    def _done(self, value):
        self._authority.commit()
        carried = json.dumps(value)
        self.bytes_received += len(carried)
        return json.loads(carried)

    def hello(self):
        from civex.domain.sync import Hello

        self._net("hello")
        hello = self._svc().hello(self._device, PROTOCOL_MAX)
        return Hello.from_dict(self._done(hello.to_dict()))

    def push(self, entries):
        from civex.domain.sync import PushResult

        self._net("push")
        svc = self._svc()
        sent = [SyncEntry.from_dict(wire(e.to_dict())) for e in entries]
        try:
            result = svc.push(self._device, sent)
        except Exception as e:
            # As over HTTP: the request's work is undone, and a fault that is
            # not an answer reaches the device as a 500.
            self._authority._session.rollback()
            if isinstance(e, (CivexError, SyncError)):
                raise
            raise SyncError(f"The server failed: {e}", status=500) from e
        return PushResult.from_dict(self._done(result.to_dict()))

    def feed(self, after, limit, mark=None):
        from civex.domain.sync import FeedPage

        self._net("feed")
        page = self._svc().feed(after, limit, mark)
        return FeedPage.from_dict(self._done(page.to_dict()))

    def snapshot(self, kind, after, limit, dataset=None, left_after=None):
        from civex.domain.sync import SnapshotPage

        self._net("snapshot")
        page = self._svc().snapshot(
            kind, after, limit, uuid.UUID(dataset) if dataset else None, left_after
        )
        return SnapshotPage.from_dict(self._done(page.to_dict()))

    def changes(self, after, start, limit, collection=None):
        from civex.domain.sync import ChangesPage

        self._net("changes")
        page = self._svc().changes(
            after, start, limit, uuid.UUID(collection) if collection else None
        )
        return ChangesPage.from_dict(self._done(page.to_dict()))

    def missing_files(self, shas):
        self._net("missing_files")
        return self._done(self._svc().missing_files(list(shas)))

    def upload_file(self, sha256, source, size):
        self._net("upload_file")
        why = self._svc().refuses_file(sha256)
        if why is not None:  # as the peer API refuses it (415)
            from civex.domain.sync import FILE_NOT_STORED

            raise SyncError(why, retryable=False, status=415, code=FILE_NOT_STORED)
        stored = self._authority.file_svc.store_bytes(source.read(size), "upload")
        assert stored.sha256 == sha256
        self._authority.commit()

    def file_chunks(self, sha256):
        self._net("file_chunks")
        self._svc()
        data = self._authority.file_svc.retrieve(sha256)  # FileNotFoundError
        return iter([data[i : i + 4096] for i in range(0, len(data), 4096)])

    # -- the library, answered as the peer API answers it ----------------

    def _library(self, call):
        from civex.domain.exceptions import (
            NotAllowedError,
            NotFoundError,
            ValidationError,
        )

        self._svc()
        try:
            return self._done(call(self._authority.library_svc))
        except NotAllowedError as e:
            raise SyncError(str(e), retryable=False, status=403)
        except NotFoundError:
            raise FileNotFoundError
        except ValidationError as e:
            raise SyncError(str(e), retryable=False)

    def library(self):
        self._net("library")
        return self._library(
            lambda lib: [i.to_dict(with_content=False) for i in lib.listing()]
        )

    def library_item(self, kind, name, version=None):
        self._net("library_item")
        return self._library(lambda lib: lib.item(kind, name, version).to_dict())

    def publish(self, items):
        from civex.domain.library import LibraryItemDTO

        self._net("publish")
        sent = [LibraryItemDTO.from_dict(wire(i)) for i in items]
        return self._library(lambda lib: lib.accept(self._device, sent).to_dict())

    def unpublish(self, kind, name, version=None, force=False):
        self._net("unpublish")
        self._library(
            lambda lib: lib.withdraw(self._device, kind, name, version, force)
        )


class Flaky:
    """Wraps a transport and fails calls on purpose. `lose_reply` lets the call
    happen on the authority and then loses the answer (the nastiest failure: the
    device must not redo what was done); `refuse` fails before anything happens."""

    def __init__(self, inner) -> None:
        self._inner = inner
        self._plan: dict[str, list[str]] = {}
        # Done before each call: what happens on the device while it syncs.
        self.meanwhile: Callable[[], None] | None = None

    def clear(self) -> None:
        """Drop any faults still planned, so the network behaves again."""
        self._plan.clear()
        self.meanwhile = None

    def fail(self, method: str, how: str = "refuse", times: int = 1) -> None:
        self._plan.setdefault(method, []).extend([how] * times)

    def __getattr__(self, name):
        target = getattr(self._inner, name)
        if not callable(target) or name.startswith("_") or name == "calls":
            return target

        def call(*args, **kwargs):
            if self.meanwhile is not None:
                self.meanwhile()
            plan = self._plan.get(name) or []
            how = plan.pop(0) if plan else None
            if how == "refuse":
                raise SyncError("The network is down")
            result = target(*args, **kwargs)
            if how == "lose_reply":
                raise SyncError("The connection dropped before the answer arrived")
            return result

        return call


class AsDevice:
    """A device's sync service, acting from its own machine: every call sees that
    device's own user state (its token and device id), not another's."""

    def __init__(
        self, service, state_file: Path, download_files: str | None = None
    ) -> None:
        object.__setattr__(self, "_svc", service)
        object.__setattr__(self, "_state", state_file)
        # What joining leaves `sync.download_files` as (None: as the product
        # sets it, `opened` for a new copy).
        object.__setattr__(self, "_download_files", download_files)

    def __getattr__(self, name):
        target = getattr(self._svc, name)
        if not callable(target):
            return target

        def call(*args, **kwargs):
            previous = os.environ.get("CIVEX_USER_STATE")
            os.environ["CIVEX_USER_STATE"] = str(self._state)
            try:
                done = target(*args, **kwargs)
                if name == "connect" and self._download_files is not None:
                    config = self._svc._config
                    config.sync.download_files = self._download_files
                    # Saved: a file pass reads the settings as they are now.
                    self._svc._config_store.save(config)
                return done
            finally:
                if previous is None:
                    os.environ.pop("CIVEX_USER_STATE", None)
                else:
                    os.environ["CIVEX_USER_STATE"] = previous

        return call


def device(
    project, authority, name, *, flaky: bool = False, download_files: str | None = "all"
):
    """A new, empty project that syncs to `authority` over a loopback, invited
    as `name`. The transport is the Flaky wrapper if asked. It keeps every file
    (`download_files`) unless told otherwise, so a test of what a device does
    with files need not choose; joining sets `opened` in the product."""
    ctx = project(name)
    if download_files is not None:
        ctx.config.sync.download_files = download_files
        ctx.config_store.save(ctx.config)
    _, invite = authority.device_keys.invite(name)
    authority.commit()
    ctx._holder = {}  # type: ignore[attr-defined]
    _use(ctx, authority, flaky)
    root = ctx.config.project_root
    ctx.sync_svc = AsDevice(
        ctx.sync_svc, root.parent / f"{name}-user-state.toml", download_files
    )
    ctx._invite = invite  # type: ignore[attr-defined]
    return ctx


def _use(ctx, authority, flaky: bool = False) -> None:
    holder = ctx._holder

    def factory(url, credentials):
        # One transport per device, so a fault planned on it outlives the
        # service asking for a fresh one each time it syncs.
        if holder.get("device_id") != credentials.device_id:
            inner = Loopback(authority, credentials)
            inner.device_engine = ctx._session.get_bind()
            holder["inner"] = inner
            holder["transport"] = Flaky(inner) if flaky else inner
            holder["device_id"] = credentials.device_id
        return holder["transport"]

    service = ctx.sync_svc
    if isinstance(service, AsDevice):  # the service itself, not the wrapper
        service = object.__getattribute__(service, "_svc")
    service._make_transport = factory


def follow(ctx, other, name):
    """Point the device `ctx` (made by `device`) at another authority, with an
    invite of its own there, as a person moving to a new server would."""
    _, invite = other.device_keys.invite(name)
    other.commit()
    ctx._holder.clear()
    _use(ctx, other)
    ctx._invite = invite


def read_earlier(ctx, limit: int = 5) -> list:
    """Every change of the history from before `ctx` was copied, read from its
    authority a page at a time as the app does (none of it is stored)."""
    out, before = [], None
    while True:
        page = ctx.sync_svc.earlier(before, limit)
        out += page.entries
        before = page.next_before
        if before is None:
            return out


def connect(ctx, authority_url: str = "https://authority.test") -> str:
    """Connect as a person would: with the invite the first time, and without
    once this computer has joined that address."""
    state = object.__getattribute__(ctx.sync_svc, "_state")
    previous = os.environ.get("CIVEX_USER_STATE")
    os.environ["CIVEX_USER_STATE"] = str(state)
    try:
        joined = user_state.authority_for(authority_url) is not None
    finally:
        if previous is None:
            os.environ.pop("CIVEX_USER_STATE", None)
        else:
            os.environ["CIVEX_USER_STATE"] = previous
    return ctx.sync_svc.connect(authority_url, None if joined else ctx._invite)


def flaky(ctx) -> Flaky:
    """The Flaky wrapper for a device made with flaky=True (after connect)."""
    return ctx._holder["transport"]


def build_study(ctx):
    ctx.schema_svc.create("encounter")
    ctx.schema_svc.add_field("encounter", "site", "string")
    ctx.schema_svc.add_field("encounter", "depth", "float")
    ctx.collection_svc.create("study")
    record = ctx.record_svc.add("study", "encounter", {"site": "x", "depth": 1.0})
    ctx.commit()
    return record
