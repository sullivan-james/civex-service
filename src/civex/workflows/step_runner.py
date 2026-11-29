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
import shutil
import subprocess
import tempfile
import threading
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from civex.domain.exceptions import PluginExecutionError, PluginTimeoutError

_ERR_TAIL = 2000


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
    from civex.processes import new_group_kwargs

    try:
        proc = subprocess.Popen(
            argv,
            cwd=str(cwd),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            **new_group_kwargs(),
        )
    except FileNotFoundError as e:
        raise PluginExecutionError(f"can't start '{label}': {e}") from e
    timer = threading.Timer(timeout, kill, args=(proc,))
    timer.start()
    try:
        stdout, stderr = proc.communicate(stdin_text)
    finally:
        timer.cancel()
    if getattr(proc, "_civex_timed_out", False):
        raise PluginTimeoutError(f"step '{label}' exceeded {timeout}s timeout")
    if proc.returncode != 0:
        raise PluginExecutionError(
            f"step '{label}' exited with {proc.returncode}: {stderr[-_ERR_TAIL:].strip()}",
            kind="process_exit",
        )
    return stdout, stderr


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
        log += [line for line in stderr.splitlines() if line.strip()]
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
    ) -> None:
        self.civex_dir = civex_dir
        self._script_argv = script_argv
        self._docker_bin = docker_bin

    def run(
        self, spec: Any, request: dict[str, Any], work: Path, timeout: float
    ) -> dict[str, Any]:
        if spec.script is not None:
            return self._script(spec, request, work, timeout)
        if spec.cmd is not None:
            return self._cmd(spec, request, work, timeout)
        return self._image_contract(spec, request, work, timeout)

    # -- a script

    def _script(self, spec, request, work, timeout) -> dict[str, Any]:
        from civex.plugins import subprocess_runtime as sr

        if self.civex_dir is None:
            raise PluginExecutionError("no project folder to find the step script in")
        base = self.civex_dir.resolve()
        path = (base / spec.script).resolve()
        if not path.is_relative_to(base) or not path.is_file():
            raise PluginExecutionError(
                f"step script '{spec.script}' isn't a file inside the project's _civex folder"
            )
        argv = (
            self._script_argv(path)
            if self._script_argv
            else sr._build_command(sr.find_uv_binary(), path)
        )
        request["context"]["root"] = str(work)
        scratch = Path(tempfile.mkdtemp(prefix="civex-step-"))
        try:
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
        argv += ["--volume", f"{work / 'out'}:/work/out"]
        argv += self._cache_mounts(spec)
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
        have = subprocess.run(
            [docker, "image", "inspect", tag], capture_output=True, text=True
        )
        if have.returncode != 0:
            dockerfile = "\n".join(
                [f"FROM {spec.image}", *(f"RUN {line}" for line in spec.setup)]
            )
            built = subprocess.run(
                [docker, "build", "-t", tag, "-"],
                input=dockerfile,
                capture_output=True,
                text=True,
            )
            if built.returncode != 0:
                raise PluginExecutionError(
                    f"building the step image failed: {built.stderr[-_ERR_TAIL:].strip()}",
                    kind="setup_failed",
                )
        return tag

    def _cache_mounts(self, spec: Any) -> list[str]:
        cache = spec.cache
        if cache is None:
            return []
        key = cache_key(spec, self.civex_dir)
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
        argv = [*self._docker_argv(spec, request, work, name), self._image(spec)]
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
        for rec in request["records"]:
            argv, outs = expand_cmd(spec, rec, request["params"])
            name = f"civex-step-{uuid.uuid4().hex}"
            # The program's own command line: root is /work inside.
            docker = [
                *self._docker_argv(spec, request, work, name),
                self._image(spec),
                *argv,
            ]
            # "-i" with no stdin to give is harmless; the program gets EOF.
            _, err = _exec(
                docker,
                "",
                timeout,
                cwd=work,
                env=None,
                kill=self._killer(name),
                label=spec.image,
            )
            log += [ln for ln in err.splitlines() if ln.strip()][-20:]
            stem = _stem(rec)
            for field, rel in outs.items():
                if (work / "out" / rel).is_file():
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
    argv: list[str] = []

    def fill(arg: str) -> str:
        out = arg
        while "{" in out:
            start = out.index("{")
            end = out.index("}", start)
            key = out[start + 1 : end]
            kind, _, name = key.partition(".")
            if key == "id":
                val = rec["id"]
            elif kind == "in":
                if name not in rec["files"]:
                    raise PluginExecutionError(
                        f"record {rec['id'][:8]} has no file in '{name}' for the command"
                    )
                val = "/work/" + rec["files"][name]
            elif kind == "out":
                ext = spec.outputs.get(name)
                if ext is None:
                    raise PluginExecutionError(f"'{key}' isn't listed in `outputs`")
                rel = f"{rec['id']}-{name}.{ext.lstrip('.')}"
                outs[name] = rel
                val = f"/work/out/{rel}"
            elif kind == "param":
                if name not in params:
                    raise PluginExecutionError(f"'{key}' isn't in `params`")
                val = str(params[name])
            else:
                raise PluginExecutionError(f"unknown placeholder '{{{key}}}' in cmd")
            out = out[:start] + val + out[end + 1 :]
        return out

    for arg in spec.cmd:
        argv.append(fill(arg))
    return argv, outs


def cache_key(spec: Any, civex_dir: Path | None) -> str:
    """What a step's cache is named by: the contents of its `cache.key` files
    (relative to `_civex/`) and its setup. Pure, so a host can compute the same
    key for its own storage. A missing key file counts as empty."""
    import hashlib

    h = hashlib.sha256()
    h.update((spec.setup_hash() or spec.image or spec.script or "").encode())
    for rel in spec.cache.key:
        path = (civex_dir / rel) if civex_dir else Path(rel)
        h.update(b"\0" + rel.encode() + b"\0")
        if path.is_file():
            h.update(path.read_bytes())
    return h.hexdigest()[:32]
