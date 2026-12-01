"""The built-in steps (`civex.workflows.builtins.BUILTINS`): what each declares
and that `run_builtin` returns what it should."""

from __future__ import annotations

from builtin_steps._steps import get_plugin

from civex.workflows.builtins import BUILTINS
from civex.workflows.builtins.base import IO_TYPES
from civex.workflows.workflow_context import StepResult

# Declared step-wiring contract per built-in, as {step id: (input names, output
# names)}. Duplicated here deliberately rather than read back off the step:
# this table is what a workflow author is promised, so a change to a built-in's
# inputs/outputs has to be a visible, intentional edit to an expected value.
# Whether those declarations match what invoke() actually returns is enforced
# separately, in test_builtins.py.
_BUILTIN_CONTRACTS = {
    "civex.files@1": (("provided",), ("files",)),
    "civex.table@1": (("files",), ("table",)),
    "civex.value_from_filename@1": ((), ("value", "filename", "extracted")),
    "civex.save_records@1": (
        ("rows", "files", "earlier"),
        (
            "saved",
            "created",
            "updated",
            "unchanged",
            "skipped",
            "skipped_rows",
            "unmatched",
            "ambiguous",
            "not_saved",
            "not_for_step",
            "records_saved",
        ),
    ),
    "civex.set_fields@1": (("value", "updates"), ()),
}


def test_every_builtin_is_the_newest_version_the_upgrades_know():
    """`workflows.upgrades.LATEST` says which version of each step this civex
    has; a built-in added or bumped without it would never be upgraded to."""
    from civex.workflows.upgrades import LATEST, split_step

    newest: dict[str, int] = {}
    for step_id in BUILTINS:
        base, version = split_step(step_id)
        newest[base] = max(newest.get(base, 0), version)
    assert newest == LATEST
    for base, version in LATEST.items():
        assert f"{base}@{version}" in BUILTINS


def test_all_builtins_declare_their_step_wiring_contract():
    for plugin_id, (inputs, outputs) in _BUILTIN_CONTRACTS.items():
        registration = get_plugin(plugin_id)
        assert registration is not None, f"{plugin_id} not registered"
        assert tuple(spec.name for spec in registration.inputs) == inputs
        assert tuple(spec.name for spec in registration.outputs) == outputs


def test_every_builtin_declares_a_description():
    """A blank description makes the step listings useless."""
    for plugin_id in _BUILTIN_CONTRACTS:
        registration = get_plugin(plugin_id)
        assert registration is not None
        assert registration.description.strip(), f"{plugin_id} has no description"


def test_every_builtin_declares_a_contract_in_both_directions():
    """`[]` ("takes no inputs") and None ("hasn't said") are distinct, and
    only the former lets CIVEX-142 reject bad wiring. Built-ins must always
    be the former -- a built-in silently reverting to None would quietly
    disable save-time validation for every workflow using it."""
    for plugin_id in _BUILTIN_CONTRACTS:
        registration = get_plugin(plugin_id)
        assert registration is not None
        assert registration.inputs is not None, f"{plugin_id} declares no inputs"
        assert registration.outputs is not None, f"{plugin_id} declares no outputs"


def test_builtin_io_declarations_use_the_known_type_vocabulary():
    """IOSpec.type is a plain str, so in-repo declarations are the only place
    a typo'd type gets caught."""
    for step_id, step in BUILTINS.items():
        for spec in [*(step.inputs or []), *(step.outputs or [])]:
            assert spec.type in IO_TYPES, (
                f"{step_id}.{spec.name} declares unknown type {spec.type!r}"
            )


def test_builtin_invoke_returns_step_result_wrapping_outputs():
    registration = get_plugin("civex.files@1")
    assert registration is not None
    config = registration.config_model(source="field", field="anything")
    ref = {"sha256": "s" * 64, "filename": "f.txt", "size": 1}

    class _FakeRecord:
        data = {"anything": [ref]}

    class _FakeCtx:
        def get_context_record(self) -> _FakeRecord:
            return _FakeRecord()

    result = registration.invoke({}, config, _FakeCtx(), 60.0)
    assert isinstance(result, StepResult)
    assert result.outputs == {"files": [ref]}
    assert result.logs == []
    assert result.error is None
