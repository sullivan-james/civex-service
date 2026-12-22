"""A step's outputs are always JSON-serializable: `table`/`bytes`-typed IOSpec
values are converted to a columnar-typed envelope / binary envelope by
`run_builtin`; anything else non-serializable that slips through is caught by a
strict `json.dumps` check in executor.run() and raised as StepContractError.
"""

from __future__ import annotations


import pytest
import yaml
from pydantic import BaseModel

from civex.workflows.workflow_context import StepResult, WorkflowContext
from civex.workflows.builtins import BUILTINS
from civex.workflows import executor
from civex.workflows.definition import WorkflowDef

pytestmark = pytest.mark.skip(reason="format 2: rewritten in C4")



def test_table_data_crosses_a_builtin_to_builtin_chain_as_records_not_a_dataframe(
    ctx, make_collection, make_schema, make_record
):
    """civex.table -> civex.save_records, both BUILTIN-tier -- proves
    the dataflow between two in-process steps is genuinely list[dict]
    records, the same shape a subprocess/container-tier step downstream
    would receive, rather than a raw DataFrame that only happens to work
    in-process."""
    dataset = make_collection("study")
    make_schema("trigger", fields=[])
    trigger = make_record("study", "trigger", {})
    make_schema("item", fields=[("name", "string"), ("age", "integer")])
    wf_ctx = WorkflowContext(record=trigger, dataset=dataset, _app_ctx=ctx)

    wf = WorkflowDef.model_validate(
        yaml.safe_load("""
name: csv-to-records
permissions: {data: [{collection: study, kind: item, can: [add]}]}
steps:
  - id: csv
    plugin: civex.files@1
    config: {source: run}
  - id: parse
    plugin: civex.table@1
    inputs: {files: csv.files}
  - id: create
    plugin: civex.save_records@1
    config: {schema: item}
    inputs: {rows: parse.table}
""")
    )

    csv = ctx.file_svc.store_bytes(b"name,age\nAlice,30\nBob,25\n", "t.csv")
    step_executions = executor.run(
        wf,
        wf_ctx,
        BUILTINS,
        initial_outputs={"__input__": {"csv": [csv.to_dict()]}},
    )

    parse_outputs = step_executions[1]["outputs"]
    # A raw DataFrame would persist as executor._json_safe's summary dict
    # ({"rows": ..., "columns": [...]}), never as this columnar/typed
    # envelope -- so this also proves the *actual* step_outputs value
    # threaded into "create" was already the wire form, not just that
    # display serialization tolerated it. "create" (civex.save_records)
    # still reconstructs a real DataFrame from this and calls df.iterrows()
    # -- proven by the record-creation assertion below succeeding at all.
    assert parse_outputs["table"] == {
        "encoding": "inline",
        "columns": ["name", "age"],
        "dtypes": {"name": "string", "age": "integer"},
        "data": {"name": ["Alice", "Bob"], "age": [30, 25]},
    }

    created = ctx.record_svc.find("study", schema_name="item")
    assert {r.data["name"] for r in created} == {"Alice", "Bob"}


_TABLE_PLUGIN_CODE = """\
# /// script
# requires-python = ">=3.10"
# dependencies = ["civex-plugin-sdk[table]"]
# ///
from typing import Any

from pydantic import BaseModel
from civex_plugin_sdk import Ctx, Plugin as PluginBase, serve
from civex_plugin_sdk.plugin_base import IOSpec

class Plugin(PluginBase):
    id = "project.rename_columns"
    name = "Rename Columns"
    capabilities = []
    inputs = [IOSpec(name="table", type="table")]
    outputs = [IOSpec(name="table", type="table")]

    class Config(BaseModel):
        pass

    def invoke(self, inputs: dict[str, Any], config: Config, ctx: Ctx) -> dict:
        table = inputs["table"]
        # A DataFrame method, not a dict/list one -- this is what proves the
        # host handed the step a reconstructed table rather than the raw
        # envelope, and it fails loudly rather than silently if it didn't.
        table = table.rename(columns={"name": "label"})
        table["seen"] = True
        return {"table": table}

if __name__ == "__main__":
    serve(Plugin)
"""


class _BadConfig(BaseModel):
    pass


def _bad_invoke(inputs, config, ctx, timeout):
    return StepResult(outputs={"bad": {1, 2, 3}})  # a set: not JSON-serializable


def test_a_non_serializable_output_raises_a_step_contract_error(
    ctx, make_collection, make_schema, make_record
):
    from civex.domain.exceptions import StepContractError
    from civex.workflows.builtins.base import BuiltinStep

    class Bad(BuiltinStep):
        id = "civex.test_bad"
        name = "Bad"

        class Config(BaseModel):
            pass

        def invoke(self, inputs, config, ctx):
            return {"bad": {1, 2, 3}}  # a set: not JSON-serializable

    dataset = make_collection("study")
    make_schema("trigger", fields=[])
    trigger = make_record("study", "trigger", {})
    wf_ctx = WorkflowContext(record=trigger, dataset=dataset, _app_ctx=ctx)
    wf = WorkflowDef.model_validate(
        {"name": "w", "steps": [{"id": "s", "plugin": "civex.test_bad"}]}
    )
    with pytest.raises(StepContractError, match="JSON-serializable"):
        executor.run(wf, wf_ctx, {"civex.test_bad": Bad()})
