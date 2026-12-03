"""`step_flow`: what a host keeps of each step a while, cut small and masked."""

from __future__ import annotations

import json

from civex.workflows.step_flow import (
    FLOW_STEP_BYTES,
    FLOW_VALUE_CHARS,
    FLOW_VALUE_ITEMS,
    step_flow,
)


def _one(inputs, outputs=None, **kw):
    return {
        "step_id": "s",
        "plugin": "run",
        "status": "completed",
        "inputs": inputs,
        "outputs": outputs,
        **kw,
    }


def test_values_are_cut_and_files_are_only_named() -> None:
    (s,) = step_flow(
        [
            _one(
                {
                    "t": "x" * 2000,
                    "l": list(range(50)),
                    "f": {"sha256": "a" * 64, "filename": "a.wav", "size": 3},
                },
            )
        ]
    )
    assert len(s["inputs"]["t"]) == FLOW_VALUE_CHARS
    assert len(s["inputs"]["l"]) == FLOW_VALUE_ITEMS
    assert s["inputs"]["f"] == {"file": "a.wav", "size": 3, "type": "audio/x-wav"}
    assert s["clipped"] == "values"


def test_a_small_step_is_kept_whole() -> None:
    (s,) = step_flow([_one({"a": 1}, {"b": "two"})])
    assert s["inputs"] == {"a": 1} and s["outputs"] == {"b": "two"}
    assert s["clipped"] is None


def test_a_step_too_big_keeps_only_names() -> None:
    big = {f"k{i}": "y" * FLOW_VALUE_CHARS for i in range(FLOW_VALUE_ITEMS)}
    nested = {f"n{i}": big for i in range(FLOW_VALUE_ITEMS)}
    (s,) = step_flow([_one(nested, nested)])
    assert s["clipped"] == "names"
    assert set(s["inputs"]) == set(nested) and set(s["inputs"].values()) == {"…"}
    assert len(json.dumps(s)) <= FLOW_STEP_BYTES


def test_the_mask_runs_before_the_cut_on_values_keys_and_errors() -> None:
    secret = "hunter2"
    (s,) = step_flow(
        [
            _one(
                {"k": "pw=" + secret, secret: "v"},
                {"o": [secret]},
                error=f"failed with {secret}",
            )
        ],
        mask=lambda t: t.replace(secret, "***"),
    )
    assert secret not in json.dumps(s)
    assert s["inputs"]["k"] == "pw=***" and s["error"] == "failed with ***"


def test_a_file_name_is_masked_too() -> None:
    secret = "hunter2"
    f = {"sha256": "a" * 64, "filename": f"{secret}.csv", "size": 3}
    (s,) = step_flow([_one({"f": f})], mask=lambda t: t.replace(secret, "***"))
    assert s["inputs"]["f"] == {"file": "***.csv", "size": 3, "type": "text/csv"}


def test_a_secret_that_is_a_number_is_masked_as_its_text_is() -> None:
    # A JSON number is masked as the text it is in the step's JSON, so a
    # numeric secret (a PIN, an account number) never passes as a number.
    pin, rate = 48151623, 0.4242

    def mask(t: str) -> str:
        return t.replace(str(pin), "***").replace(str(rate), "***")

    (s,) = step_flow(
        [_one({"pin": pin, "nested": [rate, 7], str(pin): True}, {"n": pin})],
        mask=mask,
    )
    text = json.dumps(s)
    assert str(pin) not in text and str(rate) not in text
    assert s["inputs"]["pin"] == "***" and s["outputs"]["n"] == "***"
    assert s["inputs"]["nested"] == ["***", 7]
    # Numbers the mask leaves alone stay numbers; so do true, false and null.
    (plain,) = step_flow([_one({"a": 1, "b": 2.5, "c": False, "d": None})], mask=mask)
    assert plain["inputs"] == {"a": 1, "b": 2.5, "c": False, "d": None}
