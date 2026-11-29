from __future__ import annotations

import glob as _glob
import logging
from pathlib import Path
from typing import Any

import typer
from rich.table import Table

from civex.cli.utils import cli_load_config, drain_jobs, get_ctx
from civex.console import console
from civex.domain.exceptions import CivexError, NotFoundError, WorkflowValidationError
from civex.workflows.definition import WorkflowDef, load_workflow, run_inputs

log = logging.getLogger(__name__)

app = typer.Typer(help="Manage and run data processing workflows")

_INPUT_STEP = "__input__"


def _find_workflow(name: str, workflows_dir: Path) -> WorkflowDef | None:
    if not workflows_dir.exists():
        return None
    for path in sorted(workflows_dir.glob("*.yaml")) + sorted(
        workflows_dir.glob("*.yml")
    ):
        try:
            candidate = load_workflow(path)
            if candidate.name == name or path.stem == name:
                return candidate
        except Exception as e:
            log.warning("Skipping unparseable workflow file %s: %s", path, e)
            continue
    return None


def _resolve_inputs(
    wf_def: WorkflowDef,
    raw_args: list[str],
    app_ctx: Any,
) -> dict[str, dict[str, Any]]:
    """Parse --input name=value args and resolve them against the workflow's declared inputs.

    Returns initial_outputs seeded under the "__input__" virtual step key, or an empty
    dict if no inputs were provided.
    """
    if not raw_args:
        return {}

    declared = run_inputs(wf_def)
    resolved: dict[str, Any] = {}

    for arg in raw_args:
        if "=" not in arg:
            console.print(
                f"[error]--input must be in name=value format, got: {arg}[/error]"
            )
            raise typer.Exit(1)
        input_name, value = arg.split("=", 1)

        decl = declared.get(input_name)
        if decl is None:
            console.print(
                f"[error]Workflow has no declared input '{input_name}'. "
                f"Declared inputs: {list(declared.keys()) or 'none'}[/error]"
            )
            raise typer.Exit(1)

        if decl.type == "files":
            paths = sorted(_glob.glob(value, recursive=True))
            if not paths:
                console.print(f"[error]No files matched: {value}[/error]")
                raise typer.Exit(1)
            refs = []
            for p in paths:
                file_path = Path(p)
                ref = app_ctx.file_svc.store(file_path)
                refs.append(ref.to_dict())
                console.print(f"  stored {file_path.name} ({ref.size} bytes)")
            resolved[input_name] = refs

        elif decl.type == "value":
            resolved[input_name] = value

        else:
            console.print(
                f"[error]Unknown input type '{decl.type}' for input '{input_name}'[/error]"
            )
            raise typer.Exit(1)

    return {_INPUT_STEP: resolved}


@app.command("list")
def workflow_list() -> None:
    """List all workflow definitions in _civex/workflows/."""
    config = cli_load_config()
    workflows_dir = config.civex_dir / "workflows"
    if not workflows_dir.exists():
        console.print("[info]No workflows directory. Run `civex init` first.[/info]")
        return

    yamls = sorted(workflows_dir.glob("*.yaml")) + sorted(workflows_dir.glob("*.yml"))
    if not yamls:
        console.print(
            "[info]No workflows defined. Add a YAML file to _civex/workflows/.[/info]"
        )
        return

    table = Table("Name", "On", "Description", "Steps", "Inputs", "File")
    for path in yamls:
        try:
            wf = load_workflow(path)
            inputs_summary = (
                ", ".join(f"{k} ({v.type})" for k, v in run_inputs(wf).items()) or "—"
            )
            table.add_row(
                wf.name,
                "yes" if wf.enabled else "[dim]off[/dim]",
                wf.description or "",
                str(len(wf.steps)),
                inputs_summary,
                path.name,
            )
        except Exception as e:
            table.add_row(path.stem, "-", f"[error]{e}[/error]", "-", "-", path.name)
    console.print(table)


@app.command("run")
def workflow_run(
    name: str = typer.Argument(..., help="Workflow name or filename stem"),
    record_id: str | None = typer.Option(
        None, "--record", "-r", help="Record ID or short prefix"
    ),
    input_args: list[str] = typer.Option(
        [],
        "--input",
        "-i",
        help="Workflow input as name=value. For 'files' inputs, value is a glob pattern.",
    ),
    sample: int | None = typer.Option(
        None,
        "--sample",
        "-n",
        min=1,
        help="Instead of --record: the N most recently changed records the workflow is for.",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Try it and keep nothing: print what it would change (see `workflow try`).",
    ),
) -> None:
    """Run a workflow against a specific record, or a sample of records.

    What the workflow asks for when run is given with --input name=value:
    a Files step set to "chosen when the workflow is run" is named by its step
    id, and its value is a glob pattern (e.g. --input wav-files=*.wav).
    """
    config = cli_load_config()
    wf_def = _find_workflow(name, config.civex_dir / "workflows")
    if wf_def is None:
        console.print(
            f"[error]Workflow '{name}' not found in {config.civex_dir / 'workflows'}[/error]"
        )
        raise typer.Exit(1)

    app_ctx = get_ctx()

    if (record_id is None) == (sample is None):
        console.print("[error]Give either --record or --sample.[/error]")
        raise typer.Exit(1)
    if sample is not None:
        _run_sample(app_ctx, wf_def, sample, dry_run, input_args)
        return
    assert record_id is not None
    if dry_run:
        _dry_run(app_ctx, wf_def, [record_id], input_args)
        return

    try:
        record = app_ctx.record_svc.get(record_id)
    except NotFoundError as e:
        console.print(f"[error]{e}[/error]")
        raise typer.Exit(1)

    if wf_def.record_schema and record.schema_name != wf_def.record_schema:
        console.print(
            f"[error]Workflow '{wf_def.name}' requires a {wf_def.record_schema} record, "
            f"got {record.schema_name}[/error]"
        )
        raise typer.Exit(1)

    initial_outputs = _resolve_inputs(wf_def, input_args, app_ctx)

    job = app_ctx.job_svc.enqueue_manual(
        wf_def.name, record, input_data=initial_outputs or None
    )
    app_ctx.commit()
    console.print(f"Enqueued job {str(job.id)[:8]}… — draining queue")

    drain_jobs(app_ctx)


def _dry_run(app_ctx, wf_def, record_ids: list[str], input_args: list[str]) -> None:
    from civex.workflows.trial import try_workflow

    input_data = _resolve_inputs(wf_def, input_args, app_ctx) or None
    failed = 0
    try:
        for rid in record_ids:
            result = try_workflow(app_ctx, wf_def, rid, input_data)
            app_ctx.rollback()
            console.print(f"[bold]{rid[:8]}[/bold] {'ok' if result.ok else 'failed'}")
            if result.error:
                failed += 1
                console.print(
                    f"  [error]Step '{result.error.get('step')}': "
                    f"{result.error.get('message')}[/error]"
                )
            for change in result.changes:
                for f in change.fields:
                    console.print(
                        f"  {change.action} {change.schema_name}.{f.field}: "
                        f"{_show_value(f.before)} -> {_show_value(f.after)}"
                    )
    except CivexError as e:
        console.print(f"[error]{e}[/error]")
        raise typer.Exit(1)
    finally:
        app_ctx.rollback()
        app_ctx.close()
    console.print(
        f"Dry run: nothing was kept. {len(record_ids) - failed}/{len(record_ids)} ran clean."
    )
    if failed:
        raise typer.Exit(1)


def _run_sample(app_ctx, wf_def, n: int, dry_run: bool, input_args: list[str]) -> None:
    from civex.workflows.authoring import sample_records

    try:
        records = sample_records(app_ctx, wf_def, n)
    except CivexError as e:
        console.print(f"[error]{e}[/error]")
        raise typer.Exit(1)
    if not records:
        console.print("[info]There are no records of that kind to sample.[/info]")
        return
    if dry_run:
        _dry_run(app_ctx, wf_def, [str(r.id) for r in records], input_args)
        return
    inputs = _resolve_inputs(wf_def, input_args, app_ctx) or None
    for r in records:
        app_ctx.job_svc.enqueue_manual(wf_def.name, r, input_data=inputs)
    app_ctx.commit()
    console.print(f"Enqueued {len(records)} run(s), draining the queue")
    drain_jobs(app_ctx)


@app.command("test")
def workflow_test(
    name: str | None = typer.Argument(
        None, help="Workflow name or stem; all workflows with saved tests when left out"
    ),
) -> None:
    """Run a workflow's saved test cases (`_civex/workflow-tests/<name>.yaml`).

    Each case makes a record with its `fields`, runs the workflow on it, and
    checks the record against `expect`. Everything is undone afterwards.
    """
    from civex.workflows.authoring import parse_cases, run_cases, tests_path

    config = cli_load_config()
    wf_dir = config.civex_dir / "workflows"
    tests_dir = config.civex_dir / "workflow-tests"
    app_ctx = get_ctx()
    stems = [name] if name else sorted(p.stem for p in tests_dir.glob("*.yaml"))
    bad = 0
    try:
        for stem in stems:
            wf_def = _find_workflow(stem, wf_dir)
            if wf_def is None:
                console.print(f"[error]Workflow '{stem}' not found[/error]")
                raise typer.Exit(1)
            path = tests_path(config.civex_dir, stem)
            if not path.exists():
                path = tests_path(config.civex_dir, wf_def.name)
            if not path.exists():
                console.print(f"[info]{wf_def.name}: no saved tests[/info]")
                continue
            try:
                results = run_cases(
                    app_ctx, wf_def, parse_cases(path.read_text("utf-8"))
                )
            except CivexError as e:
                console.print(f"[error]{e}[/error]")
                raise typer.Exit(1)
            finally:
                app_ctx.rollback()
            for r in results:
                console.print(f"  {'✓' if r.ok else '✗'} {wf_def.name}: {r.name}")
                for p in r.problems:
                    console.print(f"      [error]{p}[/error]")
                bad += 0 if r.ok else 1
    finally:
        app_ctx.close()
    if bad:
        raise typer.Exit(1)


@app.command("templates")
def workflow_templates(
    use: str | None = typer.Argument(None, help="Template id to write into _civex/"),
    schema: str = typer.Option(
        "SCHEMA", "--schema", help="Replaces SCHEMA in the template"
    ),
    field: str = typer.Option(
        "FIELD", "--field", help="Replaces FIELD in the template"
    ),
) -> None:
    """List the starting points, or write one (workflow and step script) into
    this project to edit."""
    from civex.workflows.authoring import TEMPLATES, template

    if use is None:
        for t in TEMPLATES:
            console.print(
                f"[bold]{t.id}[/bold]  {t.title}\n    [dim]{t.description}[/dim]"
            )
        return
    try:
        t = template(use)
    except CivexError as e:
        console.print(f"[error]{e}[/error]")
        raise typer.Exit(1)
    config = cli_load_config()
    wf_path = config.civex_dir / "workflows" / f"{t.id}.yaml"
    if wf_path.exists():
        console.print(f"[error]{wf_path.name} already exists[/error]")
        raise typer.Exit(1)
    wf_path.parent.mkdir(parents=True, exist_ok=True)
    wf_path.write_text(
        t.workflow.replace("SCHEMA", schema).replace("FIELD", field), encoding="utf-8"
    )
    console.print(f"Wrote {wf_path}")
    if t.script:
        sp = config.civex_dir / "steps" / f"{t.id}.py"
        sp.parent.mkdir(parents=True, exist_ok=True)
        sp.write_text(t.script, encoding="utf-8")
        console.print(f"Wrote {sp}")


def _show_value(value: Any) -> str:
    if value is None or value == "":
        return "—"
    if isinstance(value, dict) and "filename" in value:
        return str(value["filename"])
    if isinstance(value, list) and value and isinstance(value[0], dict):
        return ", ".join(str(v.get("filename", v)) for v in value)
    text = str(value)
    return text if len(text) <= 60 else text[:57] + "…"


@app.command("try")
def workflow_try(
    name: str = typer.Argument(
        ..., help="Workflow name, filename stem, or a path to a YAML file"
    ),
    record_id: str = typer.Option(
        ..., "--record", "-r", help="Record ID or short prefix"
    ),
    input_args: list[str] = typer.Option(
        [],
        "--input",
        "-i",
        help="Workflow input as name=value. For 'files' inputs, value is a glob pattern.",
    ),
) -> None:
    """Try a workflow on a record without keeping anything it does.

    It runs as a real run would, then everything it wrote is undone, and what
    it would have done is printed: the records it would create, change or
    delete, with each value before and after, and the runs its saves would
    start. Works whether the workflow is on or off. A plugin that reaches
    outside civex (a web request, a file of its own) still does so.
    """
    from civex.workflows.trial import try_workflow

    config = cli_load_config()
    app_ctx = get_ctx()
    try:
        as_path = Path(name)
        if as_path.suffix in (".yaml", ".yml") and as_path.exists():
            wf_def = app_ctx.workflow_svc.check(as_path.read_text(encoding="utf-8"))
        else:
            found = _find_workflow(name, config.civex_dir / "workflows")
            if found is None:
                console.print(f"[error]Workflow '{name}' not found[/error]")
                raise typer.Exit(1)
            wf_def = found
        input_data = _resolve_inputs(wf_def, input_args, app_ctx) or None
        result = try_workflow(app_ctx, wf_def, record_id, input_data)
    except CivexError as e:
        console.print(f"[error]{e}[/error]")
        raise typer.Exit(1)
    finally:
        app_ctx.rollback()
        app_ctx.close()

    for step in result.steps:
        mark = {"success": "✓", "skipped": "⏭", "failed": "✗"}.get(step["status"], "?")
        console.print(f"  {mark} {step['step_id']} [dim]({step['plugin']})[/dim]")
    if result.error:
        console.print(
            f"[error]Step '{result.error.get('step')}' failed: "
            f"{result.error.get('message')}[/error]"
        )
    if not result.changes:
        console.print("[info]It would change no records.[/info]")
    for change in result.changes:
        title = change.name or change.record_id[:8]
        console.print(
            f"\n[bold]{change.action.capitalize()}[/bold] {change.schema_name} {title}"
        )
        if change.fields:
            table = Table("Field", "Before", "After")
            for f in change.fields:
                table.add_row(f.label, _show_value(f.before), _show_value(f.after))
            console.print(table)
    for workflow, count in result.would_start.items():
        console.print(f"[info]Would start '{workflow}' on {count} record(s).[/info]")
    console.print("[dim]Nothing was kept.[/dim]")
    if result.error:
        raise typer.Exit(1)


def _switch(stem: str, enabled: bool) -> None:
    app_ctx = get_ctx()
    try:
        app_ctx.workflow_svc.set_enabled(stem, enabled)
    except WorkflowValidationError as e:
        for err in e.errors:
            console.print(
                f"[error]{err['step'] or 'workflow'}: {err['message']}[/error]"
            )
        raise typer.Exit(1)
    except CivexError as e:
        console.print(f"[error]{e}[/error]")
        raise typer.Exit(1)
    finally:
        app_ctx.close()
    state = (
        "on: its triggers start runs"
        if enabled
        else ("off: it runs only when started by hand")
    )
    console.print(f"[success]'{stem}' is {state}.[/success]")


@app.command("enable")
def workflow_enable(
    stem: str = typer.Argument(..., help="Workflow filename stem"),
) -> None:
    """Switch a workflow on, so its triggers start runs."""
    _switch(stem, True)


@app.command("disable")
def workflow_disable(
    stem: str = typer.Argument(..., help="Workflow filename stem"),
) -> None:
    """Switch a workflow off: its triggers start nothing, and it runs only when
    someone starts or tries it."""
    _switch(stem, False)
