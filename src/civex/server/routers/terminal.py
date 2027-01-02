from __future__ import annotations

import sys

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

router = APIRouter(prefix="/terminal", tags=["terminal"])

if sys.platform == "win32":
    # pty/fcntl/termios are Unix-only; expose a stub that tells the client.
    @router.websocket("/ws")
    async def terminal_ws(websocket: WebSocket) -> None:
        await websocket.accept()
        await websocket.send_text("Terminal is not supported on Windows.\r\n")
        await websocket.close(code=1011, reason="unsupported platform")

else:
    import asyncio
    from collections.abc import Callable
    from typing import Any
    import contextlib
    import fcntl
    import json
    import os
    import pty
    import signal
    import struct
    import termios
    import time

    from civex.processes import python_command

    def _set_winsize(fd: int, rows: int, cols: int) -> None:
        with contextlib.suppress(OSError):
            fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def _end(pid: int, patience: float = 3.0) -> None:
        """End what runs on a pty, whatever it ignores: told that its terminal
        was hung up (an interactive shell ignores SIGTERM), then killed with
        everything it started that is still in its process group."""
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, signal.SIGHUP)
        until = time.monotonic() + patience
        with contextlib.suppress(ChildProcessError):
            while os.waitpid(pid, os.WNOHANG)[0] == 0:
                if time.monotonic() > until:
                    with contextlib.suppress(ProcessLookupError, PermissionError):
                        os.killpg(pid, signal.SIGKILL)
                    os.waitpid(pid, 0)
                    return
                time.sleep(0.05)

    async def serve_pty(
        websocket: WebSocket,
        argv: list[str],
        env: dict[str, str],
        cwd: str | None = None,
        idle_seconds: float | None = None,
        on_end: Callable[[], None] | None = None,
    ) -> None:
        """Run `argv` on a pty and carry it over the (accepted) websocket: bytes
        in are keystrokes, text in is a JSON resize. Ends when either side does,
        or after `idle_seconds` without a keystroke. Output is passed on a chunk
        at a time, never held."""
        pid, master_fd = pty.fork()
        if pid == 0:
            try:
                if cwd:
                    os.chdir(cwd)
                os.execvpe(argv[0], argv, env)
            finally:
                os._exit(1)

        _set_winsize(master_fd, 24, 80)
        loop = asyncio.get_event_loop()
        last = [loop.time()]

        async def _read_pty() -> None:
            try:
                while True:
                    try:
                        data = await loop.run_in_executor(
                            None, os.read, master_fd, 4096
                        )
                    except OSError:
                        break
                    if not data:
                        break
                    await websocket.send_bytes(data)
            except Exception:
                pass

        async def _write_pty() -> None:
            try:
                while True:
                    msg = await websocket.receive()
                    if msg["type"] == "websocket.disconnect":
                        break
                    last[0] = loop.time()
                    if msg.get("bytes") is not None:
                        os.write(master_fd, msg["bytes"])
                    elif msg.get("text") is not None:
                        try:
                            ctrl = json.loads(msg["text"])
                        except ValueError:
                            continue
                        if ctrl.get("type") == "resize":
                            rows = int(ctrl.get("rows", 24))
                            cols = int(ctrl.get("cols", 80))
                            _set_winsize(master_fd, rows, cols)
                            with contextlib.suppress(ProcessLookupError):
                                os.kill(pid, signal.SIGWINCH)
            except (WebSocketDisconnect, Exception):
                pass

        async def _idle() -> None:
            while idle_seconds is not None:
                await asyncio.sleep(5)
                if loop.time() - last[0] > idle_seconds:
                    with contextlib.suppress(Exception):
                        await websocket.send_bytes(
                            b"\r\n\x1b[2m[closed: nobody typed for a while]\x1b[0m\r\n"
                        )
                    return
            await asyncio.Event().wait()

        tasks = [
            asyncio.create_task(_read_pty()),
            asyncio.create_task(_write_pty()),
            asyncio.create_task(_idle()),
        ]
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)

        for task in tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

        await loop.run_in_executor(None, _end, pid)
        with contextlib.suppress(OSError):
            os.close(master_fd)
        if on_end is not None:
            await loop.run_in_executor(None, on_end)

        with contextlib.suppress(Exception):
            await websocket.send_bytes(b"\r\n\x1b[2m[session ended]\x1b[0m\r\n")
            await websocket.close()

    @router.websocket("/ws")
    async def terminal_ws(websocket: WebSocket) -> None:
        await websocket.accept()
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "TERM": "xterm-256color"}
        await serve_pty(
            websocket,
            python_command("-c", "from civex.cli.shell import run_shell; run_shell()"),
            env,
        )

    _STEP_SESSIONS: dict[str, WebSocket] = {}

    @router.websocket("/step")
    async def step_terminal_ws(websocket: WebSocket) -> None:
        """A shell in a commands step's own environment (`workflows.terminal`):
        its image or this machine, its `in/` as the last Try left it, the
        workflow's files around it. The first message is JSON
        `{content, step, record_id?, scripts?, values?}`. One session for each person: a
        new one ends the one before; 15 minutes without a keystroke ends it."""
        from civex.context import build_context
        from civex.domain import features as f
        from civex.domain.exceptions import CivexError
        from civex.server.deps import current_project
        from civex.workflows import terminal

        await websocket.accept()
        project = current_project(websocket)  # type: ignore[arg-type]
        if f.LOCAL_WORKFLOWS not in project.features:
            await websocket.send_text("A terminal for a step is not offered here.\r\n")
            await websocket.close(code=1008)
            return
        try:
            ask = json.loads(await websocket.receive_text())
        except (ValueError, WebSocketDisconnect):
            await websocket.close(code=1003)
            return
        loop = asyncio.get_event_loop()

        def prepare() -> Any:
            ctx = build_context(project)
            try:
                return terminal.prepare(
                    ctx,
                    str(ask.get("content", "")),
                    str(ask.get("step", "")),
                    ask.get("record_id") or None,
                    {str(k): str(v) for k, v in (ask.get("scripts") or {}).items()},
                    ask.get("values") if isinstance(ask.get("values"), dict) else None,
                )
            finally:
                ctx.rollback()
                ctx.close()

        try:
            opened = await loop.run_in_executor(None, prepare)
        except CivexError as e:
            await websocket.send_text(f"{e}\r\n")
            await websocket.close(code=1008)
            return
        who = str(project.actor or "local")
        before = _STEP_SESSIONS.pop(who, None)
        if before is not None:  # one session for each person
            with contextlib.suppress(Exception):
                await before.close()
        _STEP_SESSIONS[who] = websocket
        try:
            await serve_pty(
                websocket,
                opened.argv,
                opened.env,
                opened.cwd,
                idle_seconds=terminal.IDLE_SECONDS,
                on_end=opened.cleanup,
            )
        finally:
            if _STEP_SESSIONS.get(who) is websocket:
                del _STEP_SESSIONS[who]
