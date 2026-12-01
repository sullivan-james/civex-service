"""The default `StepRunner`: runs a step on this machine.

A `script` step is a file run by uv (the plugin runtime's own command, sandbox
folder and minimal environment, process group killed on timeout); an `image`
step is a container run with `docker`. The request goes in on stdin as one
JSON document, the answer is the one JSON document on stdout, stderr is the
log. An image with a `cmd` is an existing program (sox, ffmpeg) civex runs once
per record, mapping the record's files in and the files it writes back.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from civex.domain.exceptions import PluginExecutionError, PluginTimeoutError
from civex.workflows.step_files import is_safe_output

_ERR_TAIL = 2000
_MAX_LOG_LINES = 200
_INSPECT_SECONDS = 30.0
_BUILD_SECONDS = 900.0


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
) -> tuple[str, str]:
    """Run `argv`, feeding it `stdin_text`. Output goes to temporary files, not
    memory, and only a bounded part is read back: a step that prints without end
    costs disk (bounded by the scratch limit and its timeout), not RAM."""
    from civex.processes import new_group_kwargs

    with tempfile.TemporaryFile() as out_f, tempfile.TemporaryFile() as err_f:
        try:
            proc = subprocess.Popen(
                argv,
                cwd=str(cwd),
                env=env,
                stdin=subprocess.PIPE,
                stdout=out_f,
                stderr=err_f,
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
        err_f.seek(0, 2)
        err_f.seek(max(0, err_f.tell() - _MAX_ERR))
        stderr = err_f.read().decode("utf-8", "replace")
        if proc.returncode != 0:
            raise PluginExecutionError(
                f"step '{label}' exited with {proc.returncode}: "
                f"{stderr[-_ERR_TAIL:].strip()}",
                kind="process_exit",
            )
        size = out_f.seek(0, 2)
        if size > _MAX_ANSWER:
            raise PluginExecutionError(
                f"step '{label}' answered with {size} bytes: the most is {_MAX_ANSWER}",
                kind="protocol_error",
            )
        out_f.seek(0)
        return out_f.read().decode("utf-8", "replace"), stderr


def _kill_group(proc: subprocess.Popen) -> None:
    from civex.plugins.subprocess_runtime import _kill_process_group

    proc._civex_timed_out = True  # type: ignore[attr-defined]
    _kill_process_group(proc)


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
        own `python`, the script's folder mounted read-only at /work/script. The
        image supplies everything the script imports (add it with `setup:`)."""
        scratch = Path(tempfile.mkdtemp(prefix="civex-step-"))
        try:
            path = self._script_path(spec, request, scratch)
            request["context"]["root"] = "/work"
            name = f"civex-step-{uuid.uuid4().hex}"
            argv = [
                *self._docker_argv(spec, request, work, name),
                "--volume",
                f"{path.parent}:/work/script:ro",
                "--",
                self._image(spec),
                "python",
                f"/work/script/{path.name}",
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
            path = self._script_path(spec, request, scratch)
            argv = (
                self._script_argv(path)
                if self._script_argv
                else sr._build_command(sr.find_uv_binary(), path)
            )
            request["context"]["root"] = str(work)
            out, err = _exec(
                argv,
                json.dumps(request),
                timeout,
                cwd=scratch,
                env=sr.sandboxed_env(),
                kill=_kill_group,
                label=spec.script,
            )
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        return _answer(out, err, spec.script)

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
