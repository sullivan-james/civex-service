"""The default `StepRunner`: runs a step on this machine.

A step is `run` commands: a shell script (`bash -e`) run in the workspace, the
workflow's own files checked out (`workflows.workspace`), in the step's `image`
under docker when docker is here, else on this machine. Its stdout and stderr
are the log and it passes when it exits 0; what it changes it says with the
`civex` step command or files in `$CIVEX_OUT` (`workflows.step_cli`).
"""

from __future__ import annotations

import json
import re
import os
import shutil
import sys
import subprocess
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from civex.config import ConfigError
from civex.domain.exceptions import StepExecutionError, StepTimeoutError
from civex.processes import new_group_kwargs, no_window_kwargs, terminate_tree  # noqa: F401
from civex.workflows import live, step_environment, step_find
from civex.workflows.run_folder import kill_process_group

_ERR_TAIL = 2000
_MAX_LOG_LINES = 200
_INSPECT_SECONDS = 30.0
_BUILD_SECONDS = 900.0


#: Where a container sees the workspace and the step SDK.
_WS = "/work/workspace"
_SDK = "/work/sdk"
_SOCK = "/work/sock"

_MAX_ANSWER = 16 * 1024 * 1024  # most a step may answer with
_MAX_ERR = 64 * 1024  # most of its stderr kept
_TAIL_EVERY = 0.5  # seconds between looks at a watched step's log


def sandboxed_env() -> dict[str, str]:
    """The environment a step starts with on this machine: PATH/HOME and the few
    variables a tool needs to reach a package index, deliberately leaving out
    the rest of civex's own environment (database URL, AI API keys, ...) so a
    step can't read ambient secrets."""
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
    found = shutil.which("docker")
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
    docker_bin = shutil.which("docker") or "docker"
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
    stdin_text: str,
    timeout: float,
    *,
    cwd: Path,
    env: dict[str, str] | None,
    kill: Callable[[subprocess.Popen], None],
    label: str,
    log_only: bool = False,
    tail: Callable[[list[str]], None] | None = None,
) -> tuple[str, str]:
    """Run `argv`, feeding it `stdin_text`. Output goes to temporary files, not
    memory, and only a bounded part is read back: a step that prints without end
    costs disk (bounded by the scratch limit and its timeout), not RAM.
    `log_only`: stdout and stderr are one stream, the step's log (a shell step
    answers with nothing else); the last part of it is returned as stderr.
    `tail`: told the last lines of the log about twice a second while it runs
    (a test being watched)."""

    with tempfile.TemporaryFile() as out_f, tempfile.TemporaryFile() as err_f:
        err_out = out_f if log_only else err_f  # one stream for both, or two
        try:
            proc = subprocess.Popen(
                argv,
                cwd=str(cwd),
                env=env,
                stdin=subprocess.PIPE,
                stdout=out_f,
                stderr=err_out,
                text=True,
                **new_group_kwargs(),
            )
        except FileNotFoundError as e:
            raise StepExecutionError(f"can't start '{label}': {e}") from e
        timer = threading.Timer(timeout, kill, args=(proc,))
        timer.start()
        try:
            if tail is None:
                proc.communicate(stdin_text)
            else:
                _wait_telling(proc, stdin_text, err_out.fileno(), tail)
        finally:
            timer.cancel()
        if getattr(proc, "_civex_timed_out", False):
            raise StepTimeoutError(f"step '{label}' exceeded {timeout:.0f}s timeout")
        err_out.seek(0, 2)
        err_out.seek(max(0, err_out.tell() - _MAX_ERR))
        stderr = err_out.read().decode("utf-8", "replace")
        if proc.returncode != 0:
            raise StepExecutionError(
                f"step '{label}' exited with {proc.returncode}: "
                f"{stderr[-_ERR_TAIL:].strip()}",
                kind="process_exit",
            )
        if log_only:
            return "", stderr
        size = out_f.seek(0, 2)
        if size > _MAX_ANSWER:
            raise StepExecutionError(
                f"step '{label}' answered with {size} bytes: the most is {_MAX_ANSWER}",
                kind="protocol_error",
            )
        out_f.seek(0)
        return out_f.read().decode("utf-8", "replace"), stderr


def _wait_telling(
    proc: subprocess.Popen, stdin_text: str, fd: int, tail: Callable[[list[str]], None]
) -> None:
    """`proc.communicate(stdin_text)` for output that goes to a file (`fd`),
    telling `tail` the last lines of it as they come."""
    assert proc.stdin is not None
    try:
        if stdin_text:
            proc.stdin.write(stdin_text)
        proc.stdin.close()
    except (BrokenPipeError, OSError):
        pass  # it didn't read its input: as `communicate` does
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


def _answer(stdout: str, stderr: str, label: str) -> dict[str, Any]:
    text = stdout.strip()
    if not text:
        raise StepExecutionError(
            f"step '{label}' wrote no answer", kind="protocol_error"
        )
    try:
        try:
            answer = json.loads(text)
        except json.JSONDecodeError:
            answer = json.loads(text.splitlines()[-1])  # a chatty step: last line
    except json.JSONDecodeError as e:
        raise StepExecutionError(
            f"step '{label}' answered with something that isn't JSON: {e}",
            kind="protocol_error",
        ) from e
    if isinstance(answer, dict):
        log = list(answer.get("log") or [])
        log += [line for line in stderr.splitlines() if line.strip()][-_MAX_LOG_LINES:]
        answer["log"] = log
    return answer


class LocalStepRunner:
    """Runs steps on this machine. `docker_bin` exists for tests and unusual
    installs."""

    def __init__(
        self,
        civex_dir: Path | None = None,
        docker_bin: str | None = None,
        cache_scope: str | None = None,
    ) -> None:
        self.civex_dir = civex_dir
        # Names the step caches; a request's `context.cache_scope` (the
        # project's) is used when this is None.
        self.cache_scope = cache_scope
        self._docker_bin = docker_bin

    def run(
        self, spec: Any, request: dict[str, Any], work: Path, timeout: float
    ) -> dict[str, Any]:
        if spec.command is not None:
            return self._shell(spec, request, work, timeout)
        raise StepExecutionError(
            "a step is `run` commands; custom plugins and `script:`/`cmd:` steps "
            "were removed"
        )

    # -- a script

    def _can_use_containers(self) -> bool:
        """Whether this machine runs steps in containers (docker is found): a
        script that names an `image` then runs in it; without docker the image
        is not used and the script runs under uv, as one with no image does."""
        try:
            self._docker()
        except Exception:  # noqa: BLE001 - no docker here
            return False
        return True

    # -- shell commands

    def _shell(self, spec, request, work, timeout) -> dict[str, Any]:
        """A step with `run` commands: the text is written to a file and run by
        the step's shell (`bash -e`) in the workspace (or its `working-directory`
        inside it). In the step's `image` under docker when docker is here, else
        on this machine. stdout and stderr are the log; exit 0 is a pass."""
        scratch = Path(tempfile.mkdtemp(prefix="civex-step-"))
        try:
            ws, _ = self._workspace(request, scratch)
            return self._shell_in(spec, request, work, timeout, scratch, ws)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    def run_job(
        self, job: dict[str, Any], request: dict[str, Any], work: Path, timeout: float
    ) -> dict[str, Any]:
        """A job (`workflows.jobs`): its steps in order in one workspace, the
        files one step writes there are the next step's. Answers each step it
        ran: `{id, status, error, seconds, log}`; the first failing step ends
        the job unless it says `continue-on-error`. (A device keeps no `cache`.)"""
        from civex.workflows.definition import StepRun

        scratch = Path(tempfile.mkdtemp(prefix="civex-job-"))
        results: list[dict[str, Any]] = []
        deadline = time.monotonic() + timeout
        try:
            ws, _ = self._workspace(request, scratch)
            done: list[str] = []  # the folders of the steps that ran
            for item in job["steps"]:
                spec = StepRun.model_validate(item["spec"])
                req = {
                    **request,
                    "context": {**request["context"], "step": item["id"]},
                    "params": item.get("params") or {},
                    "inputs": item.get("inputs") or {},
                }
                out_name = str(item.get("out") or "")
                left = min(float(item["timeout"]), deadline - time.monotonic())
                started = time.monotonic()
                live.say(item["id"], "running")
                try:
                    if left <= 0:
                        raise StepTimeoutError(
                            f"the job used its {timeout:.0f}s before step '{item['id']}'"
                        )
                    answer = self._shell_in(
                        spec,
                        req,
                        work,
                        left,
                        scratch,
                        ws,
                        out_name=out_name,
                        prior=tuple(done),
                    )
                    done.append(out_name)
                    live.say(item["id"], "done", time.monotonic() - started)
                    results.append(
                        {
                            "id": item["id"],
                            "status": "success",
                            "seconds": time.monotonic() - started,
                            "log": answer.get("log", []),
                            "environment": self._environment(spec),
                        }
                    )
                except StepExecutionError as e:
                    live.say(item["id"], "failed", time.monotonic() - started)
                    results.append(
                        {
                            "id": item["id"],
                            "status": "failed",
                            "error": str(e),
                            "seconds": time.monotonic() - started,
                            "log": [],
                            "environment": self._environment(spec),
                        }
                    )
                    if not item.get("continue_on_error"):
                        break
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        return {"steps": results, "log": []}

    def _shell_plan(
        self,
        spec,
        request,
        work,
        scratch: Path,
        ws: Path,
        out_name: str = "",
        prior: tuple[str, ...] = (),
        tty: bool = False,
    ) -> tuple[list[str], dict[str, str] | None, Any, Any, str | None, str]:
        """How one shell step is started in an existing workspace `ws` (under
        `scratch`): `(argv, env, cwd, kill, socket path, label)`. The one place a
        step's sandbox is built, whether it runs or a person opens a terminal in it
        (`tty`). Its answer goes in its own out folder (`out_name` under `out/`; a
        job's steps each have one), where `prior` are the earlier steps' folders."""
        label = request["context"].get("step") or "run"
        cwd = ws.joinpath(*(spec.working_directory or "").split("/"))
        if not cwd.is_dir():
            raise StepExecutionError(
                f"working-directory '{spec.working_directory}' isn't a folder "
                "in the workflow's files",
                kind="setup_failed",
            )
        run_dir = scratch / f"run-{uuid.uuid4().hex[:8]}"
        run_dir.mkdir()
        # The socket for `civex records find`, when the workflow allows it: in a
        # private folder of its own (a unix socket path is short), which a
        # container gets as a mount.
        sock_dir = sock_path = None
        if step_find.wanted(request):
            sock_dir = scratch / "k"
            sock_dir.mkdir(mode=0o700, exist_ok=True)
            sock_path = str(sock_dir / "s")
        words = shell_words(spec.shell)
        (run_dir / "step").write_text(
            with_line_trap(spec.command, words), encoding="utf-8"
        )
        (work / request["context"].get("out", "out") / out_name).mkdir(
            parents=True, exist_ok=True
        )
        (work / "artifacts").mkdir(exist_ok=True)
        if spec.image is not None and self._can_use_containers():
            sdk = self._sdk_folder(scratch)
            name = f"civex-step-{uuid.uuid4().hex}"
            inside = (
                f"{_WS}/{spec.working_directory}" if spec.working_directory else _WS
            )
            argv = [
                *self._docker_argv(spec, request, work, name, tty=tty),
                *self._user_args(),
                "--volume",
                f"{ws}:{_WS}",
                "--volume",
                f"{sdk}:{_SDK}:ro",
                "--volume",
                f"{run_dir}:/work/run:ro",
                *(["--volume", f"{sock_dir}:{_SOCK}"] if sock_dir else []),
                "--workdir",
                inside,
                *self._env_args(
                    {
                        **self._step_env(spec, request, _WS),
                        **self._io_env(
                            request,
                            work,
                            container=True,
                            out_name=out_name,
                            prior=prior,
                        ),
                        **({"CIVEX_SOCKET": f"{_SOCK}/s"} if sock_dir else {}),
                        "PYTHONPATH": _WS,
                    }
                ),
                "--",
                self._image(spec, request["context"].get("step")),
                "sh",
                "-c",
                f'PATH="{_SDK}/bin:$PATH"; export PATH; exec "$@"',
                "sh",
                *words,
                "/work/run/step",
            ]
            env = None
            kill = self._killer(name)
            run_cwd = work
        else:
            argv = [*words, str(run_dir / "step")]
            bare = sandboxed_env()
            sdk = self._sdk_folder(scratch, sys.executable)
            env = {
                **bare,
                **self._step_env(spec, request, str(ws)),
                **self._io_env(
                    request, work, container=False, out_name=out_name, prior=prior
                ),
                **({"CIVEX_SOCKET": sock_path} if sock_path else {}),
                "PATH": f"{sdk / 'bin'}{os.pathsep}{bare.get('PATH', os.defpath)}",
                "PYTHONPATH": str(ws),
            }
            kill = _kill_group
            run_cwd = cwd
        return argv, env, run_cwd, kill, sock_path, label

    def _shell_in(
        self,
        spec,
        request,
        work,
        timeout,
        scratch: Path,
        ws: Path,
        out_name: str = "",
        prior: tuple[str, ...] = (),
    ) -> dict[str, Any]:
        """One shell step in an existing workspace `ws` (under `scratch`). It
        leaves its answer in its own out folder (`out_name` under `out/`; a job's
        steps each have one), where `prior` are the earlier steps' folders."""
        argv, env, run_cwd, kill, sock_path, label = self._shell_plan(
            spec, request, work, scratch, ws, out_name, prior
        )
        # Read here: the step may run in a thread of its own (`serve_find`),
        # which doesn't see this one's test.
        watched = live.current()
        step_id = request["context"].get("step")
        tail = (
            (lambda lines: watched.tail(step_id, lines))
            if watched is not None and step_id
            else None
        )

        def go() -> Any:
            return _exec(
                argv,
                "",
                timeout,
                cwd=run_cwd,
                env=env,
                kill=kill,
                label=label,
                log_only=True,
                tail=tail,
            )

        try:
            _, log = step_find.serve_find(request, sock_path, go) if sock_path else go()
        except StepExecutionError as e:
            message, line = take_failing_line(str(e))
            if line is not None:
                e.args = (f"{message} (at line {line} of the commands)",)
            raise
        return _shell_answer(take_failing_line(log)[0])

    def terminal_plan(
        self, spec: Any, request: dict[str, Any], work: Path
    ) -> tuple[list[str], dict[str, str], str | None, Callable[[], None]]:
        """A shell in the step's own sandbox (its image under Docker, else bash
        here), built by the same `_shell_plan` a run uses: `(argv, env, cwd,
        cleanup)` for a pty. The step's commands are not run."""
        scratch = Path(tempfile.mkdtemp(prefix="civex-term-"))
        try:
            ws, _ = self._workspace(request, scratch)
            shell = spec.model_copy(update={"command": "exec bash -i"})
            argv, env, cwd, _kill, _sock, _label = self._shell_plan(
                shell, request, work, scratch, ws, tty=True
            )
        except BaseException:
            shutil.rmtree(scratch, ignore_errors=True)
            raise
        full = {**(env if env is not None else os.environ), "TERM": "xterm-256color"}
        return (
            argv,
            full,
            str(cwd) if cwd else None,
            lambda: shutil.rmtree(scratch, ignore_errors=True),
        )

    def _environment(self, spec: Any) -> dict[str, Any]:
        """Where `spec` runs here: its image under docker, else this machine."""
        try:
            if spec.image is not None and self._can_use_containers():
                digest = spec.setup_hash()
                tag = f"civex-step:{digest[:24]}" if digest else spec.image
                facts = step_environment.image_facts(self._docker(), tag)
                return {**facts, "image": spec.image}
            return step_environment.machine_facts(spec.shell)
        except Exception:  # noqa: BLE001 - facts never fail a step
            return {}

    def _workspace(self, request, scratch: Path) -> tuple[Path, str | None]:
        """The workspace under `scratch`, the workflow's files written into it
        (`workflows.workspace`)."""
        from civex.workflows.workspace import write_files

        ws = scratch / "workspace"
        ws.mkdir()
        doc = request.get("workspace") or {}
        write_files(doc, ws)
        return ws, None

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
    def _step_env(spec, request, workspace: str) -> dict[str, str]:
        """What a step with commands or a script starts with: its `env` (the
        workflow's, then its own) and where it is."""
        c = request["context"]
        env = {**spec.env, "CIVEX_WORKSPACE": workspace}
        for key, name in (("workflow", "CIVEX_WORKFLOW"), ("step", "CIVEX_STEP")):
            if c.get(key):
                env[name] = str(c[key])
        if c.get("run_id"):
            env["CIVEX_RUN_ID"] = str(c["run_id"])
        return env

    @staticmethod
    def _io_env(
        request: dict[str, Any],
        work: Path,
        *,
        container: bool,
        out_name: str = "",
        prior: tuple[str, ...] = (),
    ) -> dict[str, str]:
        """Where a step finds its records and leaves its answer (`workflows.step_cli`
        defines them): `CIVEX_RECORDS`, `CIVEX_RECORD_ID` (one record),
        `CIVEX_RECORD_COUNT`, `CIVEX_CHILDREN` and `CIVEX_CHILD_COUNT` (a step with `children:`), `CIVEX_INPUT_DIR`, `CIVEX_PARAMS`, `CIVEX_OUT` and
        `CIVEX_PRIOR_OUT` (the job's earlier steps' folders), `CIVEX_IN` and `CIVEX_IN_<NAME>` (what it gets). Paths as the step sees
        them: under /work in a container, else under `work`."""
        from civex.workflows.step_cli import (
            ARTIFACTS_IN,
            CHILDREN_FILE,
            COLLECTIONS_FILE,
            RECORDS_FILE,
            SCHEMAS_FILE,
        )

        c = request["context"]
        base = "/work" if container else str(work)
        out_root = f"{base}/{c.get('out', 'out')}"
        env = {
            "CIVEX_INPUT_DIR": f"{base}/in",
            "CIVEX_OUT": f"{out_root}/{out_name}" if out_name else out_root,
            "CIVEX_RECORD_COUNT": str(len(request["records"])),
            "CIVEX_PARAMS": json.dumps(request.get("params") or {}),
            "CIVEX_ARTIFACTS": f"{base}/artifacts",
        }
        if (work / "in" / ARTIFACTS_IN).is_dir():
            env["CIVEX_ARTIFACTS_IN"] = f"{base}/in/{ARTIFACTS_IN}"
        if (work / "in" / RECORDS_FILE).is_file():
            env["CIVEX_RECORDS"] = f"{base}/in/{RECORDS_FILE}"
        for name, file in (
            ("CIVEX_SCHEMAS", SCHEMAS_FILE),
            ("CIVEX_COLLECTIONS", COLLECTIONS_FILE),
        ):
            if (work / "in" / file).is_file():
                env[name] = f"{base}/in/{file}"
        if (work / "in" / CHILDREN_FILE).is_file():
            env["CIVEX_CHILDREN"] = f"{base}/in/{CHILDREN_FILE}"
            env["CIVEX_CHILD_COUNT"] = str(len(request.get("child_ids") or []))
        if len(request["records"]) == 1:
            env["CIVEX_RECORD_ID"] = str(request["records"][0]["id"])
        # What the step gets: the folder, and each small thing or the path of
        # each file, table or set as a variable of its own.
        env["CIVEX_IN"] = f"{base}/gets" + (f"/{out_name}" if out_name else "")
        from civex.workflows.items import env_name

        for name, got in (request.get("inputs") or {}).items():
            var = env_name("CIVEX_IN_", name)
            if var and isinstance(got, dict):
                env[var] = got["value"] if "value" in got else f"{base}/{got['path']}"
        item = c.get("item")
        if item:
            from civex.workflows.items import item_env

            value = item["value"]
            if isinstance(value, dict) and str(value.get("path", "")).startswith(
                "in/_item/"
            ):  # a file of a set: as the step sees the folder
                value = {**value, "path": f"{base}/{value['path']}"}
            env.update(item_env(value, item["index"], item["count"]))
        if prior:
            env["CIVEX_PRIOR_OUT"] = ":".join(f"{out_root}/{p}" for p in prior)
        return env

    @staticmethod
    def _env_args(env: dict[str, str]) -> list[str]:
        return [a for k, v in env.items() for a in ("--env", f"{k}={v}")]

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

    def _docker_argv(
        self, spec, request, work, name: str, tty: bool = False
    ) -> list[str]:
        net = request["context"].get("network", "none")
        argv = [self._docker(), "run", "-it" if tty else "-i", "--rm", "--name", name]
        if net == "none":
            argv += ["--network", "none"]
        argv += ["--volume", f"{work / 'in'}:/work/in:ro"]
        # What the step gets (`$CIVEX_IN`).
        (work / "gets").mkdir(exist_ok=True)
        argv += ["--volume", f"{work / 'gets'}:/work/gets:ro"]
        out = request["context"].get("out", "out")
        argv += ["--volume", f"{work / out}:/work/out"]
        (work / "artifacts").mkdir(exist_ok=True)
        argv += ["--volume", f"{work / 'artifacts'}:/work/artifacts"]
        argv += self._cache_mounts(spec, request["context"])
        return argv

    def _killer(self, name: str) -> Callable[[subprocess.Popen], None]:
        def kill(proc: subprocess.Popen) -> None:
            proc._civex_timed_out = True  # type: ignore[attr-defined]
            _kill_container(proc, name)

        return kill

    def _image(self, spec: Any, step: str | None = None) -> str:
        """The image to run: the base, or, with `setup`, the image built from it
        once (tagged by `setup_hash`, so an unchanged setup is never rebuilt).
        Building it is the step's `preparing` phase for a test being watched."""
        digest = spec.setup_hash()
        if digest is None:
            return spec.image
        tag = f"civex-step:{digest[:24]}"
        docker = self._docker()
        try:
            have = subprocess.run(
                [docker, "image", "inspect", tag],
                capture_output=True,
                text=True,
                timeout=_INSPECT_SECONDS,
            )
        except subprocess.TimeoutExpired as e:
            raise StepTimeoutError("docker didn't answer in time") from e
        if have.returncode != 0:
            if step:
                live.say(step, "preparing")
            try:
                built = subprocess.run(
                    [docker, "build", "-t", tag, "-"],
                    input=setup_context(spec.image, spec.setup),
                    capture_output=True,
                    timeout=_BUILD_SECONDS,
                )
            except subprocess.TimeoutExpired as e:
                raise StepTimeoutError(
                    f"building the step image took over {_BUILD_SECONDS}s"
                ) from e
            if built.returncode != 0:
                said = built.stderr.decode("utf-8", "replace")
                raise StepExecutionError(
                    f"building the step image failed: {said[-_ERR_TAIL:].strip()}",
                    kind="setup_failed",
                )
            if step:
                live.say(step, "running")
        return tag

    def _cache_mounts(
        self, spec: Any, context: dict[str, Any] | None = None
    ) -> list[str]:
        """Mounts for the step's cache. The scope the request carries (the
        project's) wins over the runner's own, so a runner serving several
        projects keeps them apart. With no scope at all and no real project
        folder (a host: `context.project_folder` false) there is nothing to
        tell projects apart by, so no cache is kept."""
        cache = spec.cache
        if cache is None:
            return []
        context = context or {}
        scope = context.get("cache_scope") or self.cache_scope
        if scope is None and context.get("project_folder") is False:
            return []
        key = cache_key(spec, self.civex_dir, scope)
        base = Path.home() / ".cache" / "civex" / "step-cache" / key
        argv: list[str] = []
        for i, d in enumerate(cache.dirs):
            host = base / str(i)
            host.mkdir(parents=True, exist_ok=True)
            argv += ["--volume", f"{host}:{d}"]
        return argv


_LINE_MARK = re.compile(r"^civex:line (\d+)$", re.M)


def with_line_trap(command: str, words: list[str]) -> str:
    """`command` for bash with a trap that names the line a failing command is
    on (`civex:line N` on stderr), put on the command's own first line so the
    numbers stay the editor's. Other shells get the commands as they are."""
    if not words or words[0] != "bash":
        return command
    return f"set -E; trap 'echo \"civex:line $LINENO\" >&2' ERR; {command}"


def take_failing_line(text: str) -> tuple[str, int | None]:
    """`text` without the trap's lines, and the last line number it named."""
    found = _LINE_MARK.findall(text)
    return _LINE_MARK.sub("", text).strip("\n") if found else text, (
        int(found[-1]) if found else None
    )


def shell_words(shell: str | None) -> list[str]:
    """The program and options a shell step runs its file with: `bash -e` by
    default; `shell: bash` and `shell: sh` are those with `-e` too (stop at the
    first failing command); any other `shell:` is run as it is written."""
    import shlex

    words = shlex.split(shell) if shell else ["bash"]
    if words in (["bash"], ["sh"]):
        words.append("-e")
    return words


def _shell_answer(log_text: str) -> dict[str, Any]:
    """What a shell step answers here: its log (the last `_MAX_LOG_LINES` lines).
    What it changes is not in this answer: it is in the step's out folder
    (`workflows.step_cli`), which the caller reads (`step_contract`, `jobs`)."""
    lines = [ln for ln in log_text.splitlines() if ln.strip()]
    return {"log": lines[-_MAX_LOG_LINES:]}


def _stem(rec: dict[str, Any]) -> str:
    for rel in rec["files"].values():
        return Path(rel).stem
    return rec["id"]


SETUP_SCRIPT = "civex-setup.sh"


def setup_context(image: str, setup: list[str]) -> bytes:
    """The build context (a tar, for `docker build -`) of the image `setup`
    makes from `image`: its entries run as ONE shell script, stopping at the
    first command that fails, as a host's runner runs them."""
    import io
    import tarfile

    script = ("set -e\n" + "\n".join(setup) + "\n").encode()
    dockerfile = (
        f"FROM {image}\n"
        f"COPY {SETUP_SCRIPT} /tmp/{SETUP_SCRIPT}\n"
        f"RUN sh /tmp/{SETUP_SCRIPT} && rm -f /tmp/{SETUP_SCRIPT}\n"
    ).encode()
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, data in (("Dockerfile", dockerfile), (SETUP_SCRIPT, script)):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def cache_key(spec: Any, civex_dir: Path | None, scope: str | None = None) -> str:
    """What a step's cache is named by: the contents of its `cache.key` files
    (relative to `_civex/`) and its setup. Pure, so a host can compute the same
    key for its own storage. A missing key file counts as empty. `scope` names
    the project (a host passes its project id; by default the project's folder),
    so no two projects share a cache."""
    import hashlib

    h = hashlib.sha256()
    h.update((scope or (str(civex_dir.resolve()) if civex_dir else "")).encode())
    h.update(b"\0")
    h.update((spec.setup_hash() or spec.image or "").encode())
    for rel in spec.cache.key:
        h.update(b"\0" + rel.encode() + b"\0")
        if civex_dir is None:
            continue
        base = civex_dir.resolve()
        path = (base / rel).resolve()
        if path.is_relative_to(base) and path.is_file():
            h.update(path.read_bytes())
    return h.hexdigest()[:32]
