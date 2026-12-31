"""The default `StepRunner`: runs tasks (`workflows.contract`) on this machine.

A task's command is run by `bash -e` in its work folder, in its image under
docker when docker is here, else with this machine's own tools. What it prints
is the log, exit 0 is a pass, and what it gives is in `out/`.
"""

from __future__ import annotations

import json
import os
import shutil
import socket as socket_module
import sys
import subprocess
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from civex.config import ConfigError
from civex.domain.exceptions import StepExecutionError, StepTimeoutError
from civex.processes import find_program, new_group_kwargs, no_window_kwargs, program
from civex.workflows import live, step_environment, step_find
from civex.workflows.contract import (
    FAILED,
    IN,
    SOCKET,
    SUCCESS,
    Desk,
    TaskResult,
    stage,
)
from civex.workflows.definition import size_bytes
from civex.workflows.run_folder import kill_process_group
from civex.workflows.step_files import folder_size

_ERR_TAIL = 2000
_MAX_LOG_LINES = 200
_INSPECT_SECONDS = 30.0
_BUILD_SECONDS = 900.0


#: Where a container sees the work folder and the `civex` command.
_WORK = "/work"
_SDK = "/civex/sdk"

_MAX_LOG = 64 * 1024  # most of what a step printed kept
_TAIL_EVERY = 0.5  # seconds between looks at a watched step's log


def _tmp_env(tmp: Path) -> dict[str, str]:
    """A step's temporary folder, in every spelling tools look for."""
    tmp.mkdir(exist_ok=True)
    return {"TMPDIR": str(tmp), "TEMP": str(tmp), "TMP": str(tmp)}


def sandboxed_env() -> dict[str, str]:
    """The environment a step starts with on this machine: PATH/HOME and the few
    variables a tool needs to reach a package index, deliberately leaving out
    the rest of civex's own environment (database URL, AI API keys, ...) so a
    step isn't handed ambient secrets. Not a sandbox: the step runs as the
    person, and can read any file they can."""
    allowed = (
        "PATH",
        "HOME",
        "TMPDIR",
        "UV_CACHE_DIR",
        "UV_PYTHON",
        "UV_PYTHON_INSTALL_DIR",
        "UV_PYTHON_PREFERENCE",
        "UV_NATIVE_TLS",
        # Corporate networks: without these a tool can't reach a package index.
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "NO_PROXY",
        "SSL_CERT_FILE",
    )
    env = {k: os.environ[k] for k in allowed if k in os.environ}
    if sys.platform == "win32":
        for k in (
            "SYSTEMROOT",
            "WINDIR",
            "COMSPEC",
            "PATHEXT",
            "TEMP",
            "TMP",
            "USERPROFILE",
            "HOMEDRIVE",
            "HOMEPATH",
            "LOCALAPPDATA",
            "APPDATA",
            "PROGRAMDATA",
            "PROGRAMFILES",
            "PROGRAMFILES(X86)",
        ):
            if k in os.environ:
                env[k] = os.environ[k]
    return env


def find_docker_binary() -> str:
    """`docker` on PATH, or a ConfigError with an actionable message."""
    found = find_program("docker")
    if found:
        return found
    raise ConfigError(
        "No 'docker' binary found. Install Docker "
        "(https://www.docker.com/products/docker-desktop) to run steps in an image."
    )


def _kill_container(
    proc: subprocess.Popen, container_name: str, grace_seconds: float = 2.0
) -> None:
    """SIGTERM the container by name, wait a grace period, then SIGKILL it."""
    docker_bin = program("docker")
    for sig in ("TERM", "KILL"):
        subprocess.run(
            [docker_bin, "kill", "--signal", sig, container_name],
            capture_output=True,
            **no_window_kwargs(),
        )
        try:
            proc.wait(timeout=grace_seconds)
            return
        except subprocess.TimeoutExpired:
            pass


def _exec(
    argv: list[str],
    timeout: float,
    *,
    cwd: Path,
    env: dict[str, str] | None,
    kill: Callable[[subprocess.Popen], None],
    tail: Callable[[list[str]], None] | None = None,
) -> tuple[int | None, str]:
    """Run `argv`: `(exit code, what it printed)`, the code None when it ran out
    of `timeout` and was stopped. Its output goes to a temporary file, not
    memory, and only the last part is read back: a step that prints without
    end costs disk, not RAM. `tail`: told the last lines about twice a second
    while it runs (a test being watched)."""
    with tempfile.TemporaryFile() as out:
        try:
            proc = subprocess.Popen(
                argv,
                cwd=str(cwd),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=out,
                **new_group_kwargs(),
            )
        except FileNotFoundError as e:
            raise StepExecutionError(f"can't start the step: {e}") from e
        timer = threading.Timer(timeout, kill, args=(proc,))
        timer.start()
        try:
            if tail is None:
                proc.wait()
            else:
                _wait_telling(proc, out.fileno(), tail)
        finally:
            timer.cancel()
        out.seek(max(0, out.seek(0, 2) - _MAX_LOG))
        said = out.read().decode("utf-8", "replace")
        timed_out = getattr(proc, "_civex_timed_out", False)
        return None if timed_out else proc.returncode, said


def _wait_telling(
    proc: subprocess.Popen, fd: int, tail: Callable[[list[str]], None]
) -> None:
    """`proc.wait()`, telling `tail` the last lines written to `fd` as they come."""
    told = -1
    while True:
        try:
            proc.wait(timeout=_TAIL_EVERY)
            ended = True
        except subprocess.TimeoutExpired:
            ended = False
        try:
            size = os.fstat(fd).st_size
            if size != told:
                told = size
                tail(live.tail_of(fd))
        except Exception:  # noqa: BLE001 - looking on never fails the step
            pass
        if ended:
            return


def _kill_group(proc: subprocess.Popen) -> None:
    proc._civex_timed_out = True  # type: ignore[attr-defined]
    kill_process_group(proc)


@dataclass
class _Start:
    """How a task's process is started."""

    argv: list[str]
    env: dict[str, str] | None
    kill: Callable[[subprocess.Popen], None]
    #: Where its lookups are served; None when it has none.
    socket: str | None


class LocalStepRunner:
    """Runs tasks on this machine, one after the other. `docker_bin` exists for
    tests and unusual installs."""

    def __init__(self, docker_bin: str | None = None) -> None:
        self._docker_bin = docker_bin

    def run_tasks(self, docs: list[dict[str, Any]], desk: Desk) -> list[TaskResult]:
        """Each task in its own work folder (`Desk.folder`), stopping at the
        first that fails."""
        results: list[TaskResult] = []
        for doc in docs:
            results.append(self._run(doc, desk))
            if results[-1].status != SUCCESS:
                break
        return results

    def _run(self, doc: dict[str, Any], desk: Desk) -> TaskResult:
        work, step = desk.folder(doc), doc["step"]
        scratch = Path(tempfile.mkdtemp(prefix="civex-step-"))
        started, phases = time.monotonic(), {}
        # Read here: the step may run in a thread of its own (`serve_find`),
        # which doesn't see this one's test.
        watched = live.current()
        tail = (lambda lines: watched.tail(step, lines)) if watched else None
        try:
            stage(doc, desk.file, work)
            phases["stage"] = time.monotonic() - started
            start = self._start(doc, work, scratch, desk.lookups is not None)
            phases["prepare"] = time.monotonic() - started - phases["stage"]
            live.say(step, "running")

            def go() -> tuple[int | None, str]:
                return _exec(
                    start.argv,
                    float(doc["timeout"]),
                    cwd=work,
                    env=start.env,
                    kill=start.kill,
                    tail=tail,
                )

            if start.socket is None:
                code, said = go()
            else:
                code, said = step_find.serve_find(desk.lookups, start.socket, go)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        seconds = time.monotonic() - started
        phases["run"] = seconds - sum(phases.values())
        result = TaskResult(
            id=doc["id"],
            status=SUCCESS,
            exit_code=code,
            seconds=seconds,
            phases=phases,
            log=[ln for ln in said.splitlines() if ln.strip()][-_MAX_LOG_LINES:],
            environment=self._environment(doc),
        )
        used, most = folder_size(work), doc["resources"].get("scratch")
        shutil.rmtree(work / IN, ignore_errors=True)  # a split step has many
        if code is None:
            result.kind = StepTimeoutError.kind
            result.error = f"step '{step}' exceeded {doc['timeout']:.0f}s timeout"
        elif code != 0:
            result.kind = "process_exit"
            result.error = f"step '{step}' exited with {code}: {said[-_ERR_TAIL:]}"
            result.error = result.error.strip(": \n")
        elif most is not None and used > size_bytes(most):
            result.kind = "scratch_exceeded"
            result.error = (
                f"the step used {used} bytes of scratch space; "
                f"`needs.resources.scratch` allows {size_bytes(most)}"
            )
        if result.error is not None:
            result.status = FAILED
        return result

    def terminal_plan(
        self, doc: dict[str, Any], desk: Desk
    ) -> tuple[list[str], dict[str, str], str, Callable[[], None]]:
        """A shell where the task would run, staged and started as `run_tasks`
        would: `(argv, env, cwd, cleanup)` for a pty. The step's command is not
        run, and nothing answers lookups."""
        work = desk.folder(doc)
        scratch = Path(tempfile.mkdtemp(prefix="civex-term-"))
        try:
            stage(doc, desk.file, work)
            shell = {**doc, "command": "exec bash -i"}
            start = self._start(shell, work, scratch, lookups=False, tty=True)
        except BaseException:
            shutil.rmtree(scratch, ignore_errors=True)
            raise
        env = start.env if start.env is not None else dict(os.environ)
        return (
            start.argv,
            {**env, "TERM": "xterm-256color"},
            str(work),
            lambda: shutil.rmtree(scratch, ignore_errors=True),
        )

    def _start(
        self,
        doc: dict[str, Any],
        work: Path,
        scratch: Path,
        lookups: bool,
        tty: bool = False,
    ) -> _Start:
        """The one place where a step runs is decided, whether it runs or a person
        opens a terminal in it (`tty`): in its image under docker when docker is
        here, else on this machine, by `bash -e` in the work folder, where only the
        image holds it to the workflow's permissions."""
        words = ["bash", "-ec", doc["command"]]
        env = dict(doc["env"])
        socket = None
        if lookups and "CIVEX_SOCKET" in env and hasattr(socket_module, "AF_UNIX"):
            # In a private folder of its own; a unix socket path is short.
            (scratch / "k").mkdir(mode=0o700)
            socket = str(scratch / "k" / "s")
        else:
            env.pop("CIVEX_SOCKET", None)
        if not self._in_image(doc):
            try:
                words[0] = program("bash")
            except FileNotFoundError as e:
                raise StepExecutionError(f"can't start the step: {e}") from e
            bare = sandboxed_env()
            sdk = self._sdk_folder(scratch, sys.executable)
            path = f"{sdk / 'bin'}{os.pathsep}{bare.get('PATH', os.defpath)}"
            here = {
                **bare,
                # Its temporary files go with the step's own scratch.
                **_tmp_env(scratch / "tmp"),
                **env,
                **({"CIVEX_SOCKET": socket} if socket else {}),
                "PATH": path,
            }
            return _Start(words, here, _kill_group, socket)
        name = f"civex-step-{uuid.uuid4().hex}"
        # "none", "full" or a list of sites. A computer cannot limit a step to
        # some sites, so only "full" gives it the internet here.
        closed = doc["network"]["steps"] != "full"
        volumes = [
            f"{work}:{_WORK}",
            f"{work / IN}:{_WORK}/{IN}:ro",
            f"{self._sdk_folder(scratch)}:{_SDK}:ro",
            *([f"{Path(socket).parent}:{Path(SOCKET).parent}"] if socket else []),
        ]
        argv = [
            *(self._docker(), "run", *(["-it"] if tty else []), "--rm"),
            *("--name", name),
            *(["--network", "none"] if closed else []),
            *self._user_args(),
            *(a for v in volumes for a in ("--volume", v)),
            *("--workdir", _WORK),
            *(a for k, v in env.items() for a in ("--env", f"{k}={v}")),
            "--",
            self._image(doc),
            *("sh", "-c", f'PATH="{_SDK}/bin:$PATH"; export PATH; exec "$@"', "sh"),
            *words,
        ]
        return _Start(argv, None, self._killer(name), socket)

    def _in_image(self, doc: dict[str, Any]) -> bool:
        """Whether the task runs in its image: it has one and docker is here.
        Without docker it runs on this machine, said on the run
        (`missing_image_warning`)."""
        if doc["environment"] is None:
            return False
        try:
            self._docker()
        except ConfigError:
            return False
        return True

    def _environment(self, doc: dict[str, Any]) -> dict[str, Any]:
        """What the task ran in: its image, or this machine."""
        try:
            if self._in_image(doc):
                env = doc["environment"]
                facts = step_environment.image_facts(self._docker(), _tag(env))
                return {**facts, "image": env["image"]}
            return step_environment.machine_facts()
        except Exception:  # noqa: BLE001 - facts never fail a step
            return {}

    @staticmethod
    def _sdk_folder(scratch: Path, python: str | None = None) -> Path:
        """The `civex` step command (`workflows.step_sdk`) as a folder whose
        `bin/` goes on PATH. `python`: the
        interpreter the command starts with (this machine's, outside a container)."""
        from civex.workflows.step_sdk import CLI_PATH, cli_source, sdk_files

        root = scratch / "sdk"
        for rel, data in sdk_files().items():
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(cli_source(python) if rel == CLI_PATH else data)
            if rel == CLI_PATH:
                target.chmod(0o755)
        return root

    @staticmethod
    def _user_args() -> list[str]:
        """Run as the person running civex, so what the step writes into its
        workspace can be removed again; `HOME` is somewhere it may write."""
        getuid = getattr(os, "getuid", None)
        if getuid is None:
            return []
        return ["--user", f"{getuid()}:{os.getgid()}", "--env", "HOME=/tmp"]

    # -- containers

    def _docker(self) -> str:
        return self._docker_bin or find_docker_binary()

    def _killer(self, name: str) -> Callable[[subprocess.Popen], None]:
        def kill(proc: subprocess.Popen) -> None:
            proc._civex_timed_out = True  # type: ignore[attr-defined]
            _kill_container(proc, name)

        return kill

    def _image(self, doc: dict[str, Any]) -> str:
        """The image to run: the environment's, or, with layers, the one built
        from it once (named by its `key`, so it is built again only when they
        change). Building is the step's `preparing` phase for a test being
        watched."""
        env, tag, docker = doc["environment"], _tag(doc["environment"]), self._docker()
        if not env["layers"]:
            return tag
        try:
            have = subprocess.run(
                [docker, "image", "inspect", tag],
                capture_output=True,
                timeout=_INSPECT_SECONDS,
            )
        except subprocess.TimeoutExpired as e:
            raise StepTimeoutError("docker didn't answer in time") from e
        if have.returncode == 0:
            return tag
        live.say(doc["step"], "preparing")
        try:
            built = subprocess.run(
                [docker, "build", "-t", tag, "-"],
                input=dockerfile(env["image"], env["layers"]).encode("utf-8"),
                capture_output=True,
                timeout=_BUILD_SECONDS,
            )
        except subprocess.TimeoutExpired as e:
            raise StepTimeoutError(
                f"building the step image took over {_BUILD_SECONDS:.0f}s"
            ) from e
        if built.returncode != 0:
            said = built.stderr.decode("utf-8", "replace")
            raise StepExecutionError(
                f"building the step image failed: {said[-_ERR_TAIL:].strip()}",
                kind="setup_failed",
            )
        return tag


def _tag(env: dict[str, Any]) -> str:
    """The image a task's environment runs as."""
    return f"civex-step:{env['sha256'][:24]}" if env["layers"] else str(env["image"])


def dockerfile(image: str, layers: list[str]) -> str:
    """The Dockerfile an environment builds: each layer a line of its own, so
    docker keeps each and builds again only from the first that changed. A
    layer is given to bash whole, as JSON, never as Dockerfile text."""
    runs = [f"RUN {json.dumps(['bash', '-ec', line])}" for line in layers]
    return "\n".join([f"FROM {image}", *runs]) + "\n"
