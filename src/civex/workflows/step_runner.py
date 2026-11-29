"""The default `StepRunner`: runs a step on this machine.

A `script` step is a file run by uv (the plugin runtime's own command, sandbox
folder and minimal environment, process group killed on timeout); an `image`
step is a container run with `docker`. A step with `run` commands is a shell
script (`bash -e`) run in the workspace, the workflow's own files checked out
(`workflows.workspace`), in the step's `image` under docker when docker is
here, else on this machine; its stdout and stderr are the log and it passes
when it exits 0. A script step runs with the same workspace as its working
directory. The request goes in on stdin as one
JSON document, the answer is the one JSON document on stdout, stderr is the
log. An image with a `cmd` is an existing program (sox, ffmpeg) civex runs once
per record, mapping the record's files in and the files it writes back.
"""

from __future__ import annotations

import json
import os
import re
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

from civex.domain.exceptions import PluginExecutionError, PluginTimeoutError
from civex.processes import new_group_kwargs, no_window_kwargs, terminate_tree  # noqa: F401
from civex.workflows.run_folder import kill_process_group
from civex.workflows.step_files import is_safe_output

_ERR_TAIL = 2000
_MAX_LOG_LINES = 200
_INSPECT_SECONDS = 30.0
_BUILD_SECONDS = 900.0


#: Where a container sees the workspace and the step SDK.
_WS = "/work/workspace"
_SDK = "/work/sdk"

_MAX_ANSWER = 16 * 1024 * 1024  # most a step may answer with
_MAX_ERR = 64 * 1024  # most of its stderr kept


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
) -> tuple[str, str]:
    """Run `argv`, feeding it `stdin_text`. Output goes to temporary files, not
    memory, and only a bounded part is read back: a step that prints without end
    costs disk (bounded by the scratch limit and its timeout), not RAM.
    `log_only`: stdout and stderr are one stream, the step's log (a shell step
    answers with nothing else); the last part of it is returned as stderr."""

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
            raise PluginExecutionError(f"can't start '{label}': {e}") from e
        timer = threading.Timer(timeout, kill, args=(proc,))
        timer.start()
        try:
            proc.communicate(stdin_text)
        finally:
            timer.cancel()
        if getattr(proc, "_civex_timed_out", False):
            raise PluginTimeoutError(f"step '{label}' exceeded {timeout:.0f}s timeout")
        err_out.seek(0, 2)
        err_out.seek(max(0, err_out.tell() - _MAX_ERR))
        stderr = err_out.read().decode("utf-8", "replace")
        if proc.returncode != 0:
            raise PluginExecutionError(
                f"step '{label}' exited with {proc.returncode}: "
                f"{stderr[-_ERR_TAIL:].strip()}",
                kind="process_exit",
            )
        if log_only:
            return "", stderr
        size = out_f.seek(0, 2)
        if size > _MAX_ANSWER:
            raise PluginExecutionError(
                f"step '{label}' answered with {size} bytes: the most is {_MAX_ANSWER}",
                kind="protocol_error",
            )
        out_f.seek(0)
        return out_f.read().decode("utf-8", "replace"), stderr


def _kill_group(proc: subprocess.Popen) -> None:
    proc._civex_timed_out = True  # type: ignore[attr-defined]
    kill_process_group(proc)


def _answer(stdout: str, stderr: str, label: str) -> dict[str, Any]:
    text = stdout.strip()
    if not text:
        raise PluginExecutionError(
            f"step '{label}' wrote no answer", kind="protocol_error"
        )
    try:
        try:
            answer = json.loads(text)
        except json.JSONDecodeError:
            answer = json.loads(text.splitlines()[-1])  # a chatty step: last line
    except json.JSONDecodeError as e:
        raise PluginExecutionError(
            f"step '{label}' answered with something that isn't JSON: {e}",
            kind="protocol_error",
        ) from e
    if isinstance(answer, dict):
        log = list(answer.get("log") or [])
        log += [line for line in stderr.splitlines() if line.strip()][-_MAX_LOG_LINES:]
        answer["log"] = log
    return answer


class LocalStepRunner:
    """Runs steps on this machine. `civex_dir` is where `script` paths are
    resolved from (the project's `_civex/`); `script_argv` and `docker_bin`
    exist for tests and unusual installs."""

    def __init__(
        self,
        civex_dir: Path | None = None,
        script_argv: Callable[[Path], list[str]] | None = None,
        docker_bin: str | None = None,
        cache_scope: str | None = None,
    ) -> None:
        self.civex_dir = civex_dir
        # Names the step caches; a request's `context.cache_scope` (the
        # project's) is used when this is None.
        self.cache_scope = cache_scope
        self._script_argv = script_argv
        self._docker_bin = docker_bin

    def run(
        self, spec: Any, request: dict[str, Any], work: Path, timeout: float
    ) -> dict[str, Any]:
        if spec.command is not None:
            return self._shell(spec, request, work, timeout)
        if spec.script is not None:
            if spec.image is not None and self._can_use_containers():
                return self._script_in_image(spec, request, work, timeout)
            return self._script(spec, request, work, timeout)
        if spec.cmd is not None:
            return self._cmd(spec, request, work, timeout)
        return self._image_contract(spec, request, work, timeout)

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

    def _script_in_image(self, spec, request, work, timeout) -> dict[str, Any]:
        """A script step with an `image`: the same script, run with the image's
        own `python` in the workspace (the workflow's files; a script outside
        its folder is mounted read-only at /work/script). The step SDK
        (`civex_plugin_sdk.step`, standard library only) is mounted and on
        `PYTHONPATH`, so a bare Python image runs a template script; anything
        else the script imports comes from the image (add it with `setup:`)."""
        scratch = Path(tempfile.mkdtemp(prefix="civex-step-"))
        try:
            ws, placed = self._workspace(request, scratch)
            sdk = self._sdk_folder(scratch)
            request["context"]["root"] = "/work"
            name = f"civex-step-{uuid.uuid4().hex}"
            mounts = [
                "--volume",
                f"{ws}:{_WS}",
                "--volume",
                f"{sdk}:{_SDK}:ro",
            ]
            if placed is not None and (ws / placed).is_file():
                in_container = f"{_WS}/{placed}"
            else:
                path = self._script_path(spec, request, scratch)
                mounts += ["--volume", f"{path.parent}:/work/script:ro"]
                in_container = f"/work/script/{path.name}"
            argv = [
                *self._docker_argv(spec, request, work, name),
                *self._user_args(),
                *mounts,
                "--workdir",
                _WS,
                *self._env_args(
                    {
                        **self._step_env(spec, request, _WS),
                        **self._io_env(request, work, container=True),
                        "PYTHONPATH": f"{_SDK}:{_WS}",
                    }
                ),
                "--",
                self._image(spec),
                "python",
                in_container,
            ]
            out, err = _exec(
                argv,
                json.dumps(request),
                timeout,
                cwd=work,
                env=None,
                kill=self._killer(name),
                label=spec.script,
            )
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        return _answer(out, err, spec.script)

    def _script(self, spec, request, work, timeout) -> dict[str, Any]:
        from civex.plugins import subprocess_runtime as sr

        scratch = Path(tempfile.mkdtemp(prefix="civex-step-"))
        try:
            ws, placed = self._workspace(request, scratch)
            path = (
                ws / placed
                if placed is not None and (ws / placed).is_file()
                else self._script_path(spec, request, scratch)
            )
            argv = (
                self._script_argv(path)
                if self._script_argv
                else sr._build_command(sr.find_uv_binary(), path)
            )
            request["context"]["root"] = str(work)
            env = {
                **sr.sandboxed_env(),
                **self._step_env(spec, request, str(ws)),
                **self._io_env(request, work, container=False),
                "PYTHONPATH": str(ws),
            }
            out, err = _exec(
                argv,
                json.dumps(request),
                timeout,
                cwd=ws,
                env=env,
                kill=_kill_group,
                label=spec.script,
            )
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        return _answer(out, err, spec.script)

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
                }
                out_name = str(item.get("out") or "")
                left = min(float(item["timeout"]), deadline - time.monotonic())
                started = time.monotonic()
                try:
                    if left <= 0:
                        raise PluginTimeoutError(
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
                    results.append(
                        {
                            "id": item["id"],
                            "status": "success",
                            "seconds": time.monotonic() - started,
                            "log": answer.get("log", []),
                        }
                    )
                except PluginExecutionError as e:
                    results.append(
                        {
                            "id": item["id"],
                            "status": "failed",
                            "error": str(e),
                            "seconds": time.monotonic() - started,
                            "log": [],
                        }
                    )
                    if not item.get("continue_on_error"):
                        break
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        return {"steps": results, "log": []}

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
        label = request["context"].get("step") or "run"
        cwd = ws.joinpath(*(spec.working_directory or "").split("/"))
        if not cwd.is_dir():
            raise PluginExecutionError(
                f"working-directory '{spec.working_directory}' isn't a folder "
                "in the workflow's files",
                kind="setup_failed",
            )
        run_dir = scratch / f"run-{uuid.uuid4().hex[:8]}"
        run_dir.mkdir()
        (run_dir / "step").write_text(spec.command, encoding="utf-8")
        words = shell_words(spec.shell)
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
                *self._docker_argv(spec, request, work, name),
                *self._user_args(),
                "--volume",
                f"{ws}:{_WS}",
                "--volume",
                f"{sdk}:{_SDK}:ro",
                "--volume",
                f"{run_dir}:/work/run:ro",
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
                        "PYTHONPATH": f"{_SDK}:{_WS}",
                    }
                ),
                "--",
                self._image(spec),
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
            from civex.plugins import subprocess_runtime as sr

            argv = [*words, str(run_dir / "step")]
            bare = sr.sandboxed_env()
            sdk = self._sdk_folder(scratch, sys.executable)
            env = {
                **bare,
                **self._step_env(spec, request, str(ws)),
                **self._io_env(
                    request, work, container=False, out_name=out_name, prior=prior
                ),
                "PATH": f"{sdk / 'bin'}{os.pathsep}{bare.get('PATH', os.defpath)}",
                "PYTHONPATH": str(ws),
            }
            kill = _kill_group
            run_cwd = cwd
        _, log = _exec(
            argv,
            "",
            timeout,
            cwd=run_cwd,
            env=env,
            kill=kill,
            label=label,
            log_only=True,
        )
        return _shell_answer(log)

    def _workspace(self, request, scratch: Path) -> tuple[Path, str | None]:
        """The workspace under `scratch`, the workflow's files written into it
        (`workflows.workspace`), and where the step's own script is in it."""
        from civex.workflows.workspace import write_files

        ws = scratch / "workspace"
        ws.mkdir()
        doc = request.get("workspace") or {}
        write_files(doc, ws)
        return ws, doc.get("script")

    @staticmethod
    def _sdk_folder(scratch: Path, python: str | None = None) -> Path:
        """The step SDK (`workflows.step_sdk`) as a folder to put on PYTHONPATH,
        its `bin/` (the `civex` step command) to put on PATH. `python`: the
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
        `CIVEX_PRIOR_OUT` (the job's earlier steps' folders). Paths as the step sees
        them: under /work in a container, else under `work`."""
        from civex.workflows.step_cli import ARTIFACTS_IN, CHILDREN_FILE, RECORDS_FILE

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
        if (work / "in" / CHILDREN_FILE).is_file():
            env["CIVEX_CHILDREN"] = f"{base}/in/{CHILDREN_FILE}"
            env["CIVEX_CHILD_COUNT"] = str(len(request.get("child_ids") or []))
        if len(request["records"]) == 1:
            env["CIVEX_RECORD_ID"] = str(request["records"][0]["id"])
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

    def _script_path(self, spec, request, scratch: Path) -> Path:
        """Where the step's script is. The text the request carries wins (it is
        what the caller meant to run: an unsaved edit, or the version a host
        pinned), checked against its hash and written into `scratch`; without
        one, the file under the project's `_civex/`."""
        sent = request.get("script")
        if (
            isinstance(sent, dict)
            and sent.get("path") == spec.script
            and isinstance(sent.get("text"), str)
        ):
            import hashlib

            text = sent["text"]
            if hashlib.sha256(text.encode("utf-8")).hexdigest() != sent.get("sha256"):
                raise PluginExecutionError(
                    f"step script '{spec.script}' arrived damaged (its hash "
                    "doesn't match)"
                )
            path = scratch / "step-script" / Path(spec.script).name
            path.parent.mkdir()
            path.write_text(text, encoding="utf-8")
            return path
        if self.civex_dir is not None:
            base = self.civex_dir.resolve()
            path = (base / spec.script).resolve()
            if path.is_relative_to(base) and path.is_file():
                return path
        raise PluginExecutionError(
            f"step script '{spec.script}' isn't a file inside the project's "
            "_civex folder, and none was published with the workflow"
        )

    # -- containers

    def _docker(self) -> str:
        from civex.plugins import container_runtime as cr

        return self._docker_bin or cr.find_docker_binary()

    def _docker_argv(self, spec, request, work, name: str) -> list[str]:
        net = request["context"].get("network", "none")
        argv = [self._docker(), "run", "-i", "--rm", "--name", name]
        if net == "none":
            argv += ["--network", "none"]
        argv += ["--volume", f"{work / 'in'}:/work/in:ro"]
        out = request["context"].get("out", "out")
        argv += ["--volume", f"{work / out}:/work/out"]
        (work / "artifacts").mkdir(exist_ok=True)
        argv += ["--volume", f"{work / 'artifacts'}:/work/artifacts"]
        argv += self._cache_mounts(spec, request["context"])
        return argv

    def _killer(self, name: str) -> Callable[[subprocess.Popen], None]:
        from civex.plugins import container_runtime as cr

        def kill(proc: subprocess.Popen) -> None:
            proc._civex_timed_out = True  # type: ignore[attr-defined]
            cr._kill_container(proc, name)

        return kill

    def _image(self, spec: Any) -> str:
        """The image to run: the base, or, with `setup`, the image built from it
        once (tagged by `setup_hash`, so an unchanged setup is never rebuilt)."""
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
            raise PluginTimeoutError("docker didn't answer in time") from e
        if have.returncode != 0:
            dockerfile = "\n".join(
                [f"FROM {spec.image}", *(f"RUN {line}" for line in spec.setup)]
            )
            try:
                built = subprocess.run(
                    [docker, "build", "-t", tag, "-"],
                    input=dockerfile,
                    capture_output=True,
                    text=True,
                    timeout=_BUILD_SECONDS,
                )
            except subprocess.TimeoutExpired as e:
                raise PluginTimeoutError(
                    f"building the step image took over {_BUILD_SECONDS}s"
                ) from e
            if built.returncode != 0:
                raise PluginExecutionError(
                    f"building the step image failed: {built.stderr[-_ERR_TAIL:].strip()}",
                    kind="setup_failed",
                )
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

    def _image_contract(self, spec, request, work, timeout) -> dict[str, Any]:
        request["context"]["root"] = "/work"
        name = f"civex-step-{uuid.uuid4().hex}"
        argv = [
            *self._docker_argv(spec, request, work, name),
            "--",
            self._image(spec),
        ]
        out, err = _exec(
            argv,
            json.dumps(request),
            timeout,
            cwd=work,
            env=None,
            kill=self._killer(name),
            label=spec.image,
        )
        return _answer(out, err, spec.image)

    def _cmd(self, spec, request, work, timeout) -> dict[str, Any]:
        files: list[dict[str, Any]] = []
        log: list[str] = []
        deadline = time.monotonic() + timeout  # one budget for every record
        out_dir = work / request["context"].get("out", "out")
        for rec in request["records"]:
            left = deadline - time.monotonic()
            if left <= 0:
                raise PluginTimeoutError(
                    f"step '{spec.image}' used its {timeout:.0f}s before record "
                    f"{rec['id'][:8]}"
                )
            argv, outs = expand_cmd(spec, rec, request["params"])
            name = f"civex-step-{uuid.uuid4().hex}"
            # The program's own command line: root is /work inside.
            docker = [
                *self._docker_argv(spec, request, work, name),
                "--",
                self._image(spec),
                *argv,
            ]
            # "-i" with no stdin to give is harmless; the program gets EOF.
            _, err = _exec(
                docker,
                "",
                left,
                cwd=work,
                env=None,
                kill=self._killer(name),
                label=spec.image,
            )
            log += [ln for ln in err.splitlines() if ln.strip()][-20:]
            stem = _stem(rec)
            for field, rel in outs.items():
                if is_safe_output(out_dir, rel):
                    files.append(
                        {
                            "record": rec["id"],
                            "field": field,
                            "path": rel,
                            "filename": f"{stem}{Path(rel).suffix}",
                        }
                    )
        return {"files": files, "log": log}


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


def expand_cmd(
    spec: Any, rec: dict[str, Any], params: dict[str, Any]
) -> tuple[list[str], dict[str, str]]:
    """The `cmd` template filled in for one record: the command line as the
    container sees it (/work/in, /work/out), and the output files it writes
    (field -> path under out/). A template naming a file the record doesn't
    have is an error saying which."""
    outs: dict[str, str] = {}

    def value(match: re.Match[str]) -> str:
        key = match.group(1)
        kind, _, name = key.partition(".")
        if key == "id":
            return rec["id"]
        if kind == "in":
            if name not in rec["files"]:
                raise PluginExecutionError(
                    f"record {rec['id'][:8]} has no file in '{name}' for the command"
                )
            return "/work/" + rec["files"][name]
        if kind == "out":
            ext = spec.outputs.get(name)
            if ext is None:
                raise PluginExecutionError(f"'{key}' isn't listed in `outputs`")
            rel = f"{rec['id']}-{name}.{ext.lstrip('.')}"
            outs[name] = rel
            return f"/work/out/{rel}"
        if name not in params:
            raise PluginExecutionError(f"'{key}' isn't in `params`")
        return str(params[name])

    # One pass: what is put in is never read again, so braces in a value stay
    # as they are; a brace that isn't one of ours is just text.
    argv = [_PLACEHOLDER.sub(value, arg) for arg in spec.cmd]
    return argv, outs


_PLACEHOLDER = re.compile(r"\{(id|(?:in|out|param)\.[A-Za-z0-9_-]+)\}")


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
    h.update((spec.setup_hash() or spec.image or spec.script or "").encode())
    for rel in spec.cache.key:
        h.update(b"\0" + rel.encode() + b"\0")
        if civex_dir is None:
            continue
        base = civex_dir.resolve()
        path = (base / rel).resolve()
        if path.is_relative_to(base) and path.is_file():
            h.update(path.read_bytes())
    return h.hexdigest()[:32]
