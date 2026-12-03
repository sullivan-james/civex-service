"""What a step can refer to: every earlier thing it could get, by where it comes
from, for the editor's one chooser (inputs, a built-in step's settings, what a
loop repeats over).

Each entry says what it is (`kind`: value, table, files), a one-line preview from
the last Try (what `trial_cache` kept), the path the step will see, how many
later steps use it, and whether it can be chosen here: one that comes later, or
of the wrong kind, is listed greyed with the reason, never left out.
"""

from __future__ import annotations

from typing import Any

from civex.workflows.io_convert import table_rows

RECORD = "__record__"
INPUT = "__input__"
_DTYPE_KIND = {"file": "files", "file_list": "files"}
_IO_KIND = {"table": "table", "files": "files", "bytes": "files"}


def kind_of(value: Any) -> str | None:
    """The kind of a result that was kept: a table, a set of files, or a value."""
    if isinstance(value, dict) and value.get("encoding") in ("inline", "ndjson_path"):
        return "table"
    if (
        isinstance(value, list)
        and value
        and all(isinstance(x, dict) and set(x) == {"name", "path"} for x in value)
    ):
        return "files"
    if isinstance(value, (str, int, float, bool)):
        return "value"
    return None


def preview_of(value: Any) -> str | None:
    """A line about a kept result: rows and columns, files, or the value."""
    kind = kind_of(value)
    if kind == "table":
        if value.get("encoding") == "inline":
            columns = list(value["columns"])
            n = max((len(v) for v in value["data"].values()), default=0)
            return f"{n} row{'' if n == 1 else 's'} · columns {', '.join(columns)}"
        return "a table"
    if kind == "files":
        return f"{len(value)} file{'' if len(value) == 1 else 's'}"
    if kind == "value":
        text = str(value)
        return text if len(text) <= 60 else text[:60] + "…"
    return None


def sees(kind: str | None, name: str) -> str:
    """Where a commands step finds `name` of this kind."""
    if kind == "table":
        return f"$CIVEX_IN/{name}.csv"
    if kind == "files":
        return f"$CIVEX_IN/{name}/"
    return f"$CIVEX_IN/{name}"


def sample_columns(table: Any, samples: int = 3) -> dict[str, Any] | None:
    """The columns of a kept table with the first few values of each, and how
    many rows there are; None when `table` isn't one."""
    rows = table_rows(table) if kind_of(table) == "table" else None
    if rows is None:
        return None
    heads = list(table["columns"]) if table.get("encoding") == "inline" else []
    if not heads and rows:
        heads = list(rows[0])
    return {
        "rows": len(rows),
        "columns": [
            {"heading": h, "values": [str(r.get(h, "")) for r in rows[:samples]]}
            for h in heads
        ],
    }


def sources_for(
    wf: Any,
    step_index: int,
    *,
    record: Any,
    schema: Any,
    plugins: dict[str, Any],
    kept: dict[str, dict[str, Any]],
    want: str | None = None,
    children: list[dict[str, Any]] | None = None,
    status: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """The groups of things step number `step_index` (from 0) could refer to.
    `record` and `schema` are the sample record and its kind, `kept` the last
    Try's outputs by step id, `want` the kind the control needs (None: any)."""
    steps = wf.steps
    used: dict[str, int] = {}
    for s in steps:
        for ref in [*s.inputs.values(), *([s.for_each] if s.for_each else [])]:
            used[ref] = used.get(ref, 0) + 1

    def entry(
        ref: str, name: str, kind: str | None, preview: str | None, later: bool
    ) -> dict[str, Any]:
        reason = None
        if later:
            reason = "comes later"
        elif want and kind and kind != want:
            reason = {"table": "needs a table", "files": "needs files"}.get(
                want, "needs a value"
            )
        return {
            "ref": ref,
            "name": name,
            "kind": kind,
            "preview": preview,
            "sees": sees(kind, name),
            "used_by": used.get(ref, 0),
            "available": reason is None,
            "reason": reason,
        }

    groups: list[dict[str, Any]] = []
    fields = []
    for f in getattr(schema, "fields", []) or []:
        k = _DTYPE_KIND.get(f.dtype, "value")
        v = (getattr(record, "data", None) or {}).get(f.name)
        if k == "files":
            files = [v] if isinstance(v, dict) else (v or [])
            shown = ", ".join(str(x.get("filename", "")) for x in files[:2])
            pv = shown or None
        else:
            pv = None if v is None else str(v)[:60]
        fields.append(entry(f"{RECORD}.{f.name}", f.name, k, pv, False))
    # The records beneath this one, which a step can be given (`children:`).
    for c in children or []:
        cols = ", ".join(c.get("columns", []))
        fields.append(
            entry(
                f"__children__.{c['schema']}",
                c["name"],
                "table",
                f"{c['count']} row{'' if c['count'] == 1 else 's'} on the sample"
                + (f" · columns {cols}" if cols else ""),
                False,
            )
        )
    groups.append({"origin": "record", "label": "This record", "entries": fields})

    # The values the workflow asks for when it starts (`inputs:`), which a step
    # reads as `__input__.<name>`; the preview is the default. (Files asked for
    # at start are a Files step, listed with the steps.)
    asked = []
    for name, spec in (getattr(wf, "inputs", None) or {}).items():
        if spec.type == "files":
            continue
        pv = None if spec.default is None else str(spec.default)[:60]
        asked.append(entry(f"{INPUT}.{name}", name, "value", pv, False))
    if asked:
        groups.append({"origin": "start", "label": "Given at start", "entries": asked})

    for j, s in enumerate(steps):
        if j == step_index:
            continue
        outs: list[tuple[str, str | None]] = []
        if s.run is not None:
            outs = [(n, None) for n in s.run.outputs]
        else:
            reg = plugins.get(s.plugin)
            outs = [
                (o.name, _IO_KIND.get(o.type, "value"))
                for o in (getattr(reg, "outputs", None) or [])
                if not getattr(o, "detail", False)
            ]
        got = kept.get(s.id, {})
        entries = []
        for name, declared in outs:
            value = got.get(name)
            kind = kind_of(value) or declared
            entries.append(
                entry(f"{s.id}.{name}", name, kind, preview_of(value), j > step_index)
            )
        given = (
            s.plugin.partition("@")[0] == "civex.files"
            and (s.config or {}).get("source") == "run"
        )
        groups.append(
            {
                "origin": "step",
                "step": j + 1,
                "id": s.id,
                **({"name": s.name} if s.name else {}),
                # files someone gives when they start it
                **({"label": "Given at start"} if given else {}),
                "entries": entries,
                # what it did to records in the last Try (never hidden)
                "writes": got.get("updates"),
                # ran / stale / new for this sample, and when it ran
                **(status or {}).get(s.id, {}),
            }
        )

    me = steps[step_index] if 0 <= step_index < len(steps) else None
    if me is not None and me.for_each:
        loop_src, _, loop_name = me.for_each.partition(".")
        table = kept.get(loop_src, {}).get(loop_name)
        found_cols: dict[str, Any] = (
            sample_columns(table) if table is not None else None
        ) or {}
        groups.append(
            {
                "origin": "loop",
                "label": f"The current row of {loop_name}",
                "entries": [
                    {
                        "ref": f"__item__.{c['heading']}",
                        "name": c["heading"],
                        "kind": "value",
                        "preview": ", ".join(c["values"]),
                        "sees": f"$CIVEX_ITEM_{c['heading'].upper()}",
                        "used_by": 0,
                        "available": True,
                        "reason": None,
                    }
                    for c in found_cols.get("columns", [])
                ],
            }
        )
    return groups
