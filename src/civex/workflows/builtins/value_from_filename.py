from __future__ import annotations

import re
from typing import Any

from civex.workflows.builtins.base import BuiltinStep, IOSpec
from civex.workflows.workflow_context import WorkflowContext
from pydantic import BaseModel, ConfigDict, Field

from civex.domain import filename_extract
from civex.workflows.builtins.hints import choices, hint, says


class Step(BuiltinStep):
    id = "civex.value_from_filename@1"
    name = "Value from the file name"
    description = (
        "Take a piece of the name of a file on this record, such as a date or "
        "a number written in it, to use in later steps."
    )
    category = "work-out"
    capabilities: list[str] = ["read"]
    inputs: list[IOSpec] = []
    outputs = [
        IOSpec(
            name="value",
            type="any",
            description="The value it took from the name: text, a number or a date.",
        ),
        IOSpec(
            name="filename",
            type="string",
            description="The file name it read.",
        ),
        IOSpec(
            name="extracted",
            type="string",
            description="The text it took, before it was read as a date or number.",
        ),
    ]

    class Config(BaseModel):
        model_config = ConfigDict(
            json_schema_extra=says(
                "Takes {pattern} from the name of the file in {field}, read as {output_type}."
            )
        )
        field: str = Field(
            title="File field",
            json_schema_extra=hint("field", dtypes=["file", "file_list", "string"]),
            description="The file field whose file name it reads.",
        )
        pattern: str = Field(
            title="The part of the name to take",
            json_schema_extra=hint(
                "pattern", on="field", date_format="date_format", read_as="output_type"
            ),
            default=r"(.+)",
            description="Regex applied to the filename. The first capture group "
            "(or the whole match if there is none) is extracted.",
        )
        output_type: str = Field(
            title="Read it as",
            json_schema_extra=choices(
                ("string", "Text"),
                ("integer", "Whole number"),
                ("float", "Number"),
                ("date", "Date"),
                ("datetime", "Date and time"),
            ),
            default="string",
            description="Type to convert the captured text to: "
            "string | integer | float | date | datetime.",
        )
        date_format: str | None = Field(
            title="Date format",
            json_schema_extra=hint("date_format", pattern="pattern"),
            default=None,
            description="How the date is written in the name, when it is read "
            "as a date, e.g. 'YYYYMMDD-HHmmSS'. Tokens are YYYY MM DD HH mm SS; "
            "anything else is a regular expression, so 'YYYYMMDD[-_]HHmmSS' "
            "takes a dash or an underscore. Needed for a date or a date and "
            "time (output_type date or datetime).",
        )

    def invoke(
        self, inputs: dict[str, Any], config: Config, ctx: WorkflowContext
    ) -> dict[str, Any]:
        raw_value = ctx.get_context_record().data.get(config.field)
        if raw_value is None:
            raise ValueError(f"Field '{config.field}' not found on record")

        if isinstance(raw_value, dict) and "filename" in raw_value:
            filename = raw_value["filename"]
        elif (
            isinstance(raw_value, list) and raw_value and isinstance(raw_value[0], dict)
        ):
            filename = raw_value[0]["filename"]
        elif isinstance(raw_value, str):
            filename = raw_value
        else:
            raise ValueError(
                f"Field '{config.field}' is not a file reference or string"
            )

        m = re.search(config.pattern, filename)
        if m is None:
            raise ValueError(
                f"Pattern '{config.pattern}' did not match filename '{filename}'"
            )
        extracted = m.group(1) if m.lastindex and m.lastindex >= 1 else m.group(0)

        value: Any
        if config.output_type == "integer":
            value = int(extracted)
        elif config.output_type == "float":
            value = float(extracted)
        elif config.output_type in ("date", "datetime"):
            if not config.date_format:
                raise ValueError(
                    "date_format is required when output_type is 'date' or 'datetime'"
                )
            # The parsing is the domain's (`civex.domain.filename_extract`), the
            # same the `from_filename` field rule uses; this plugin only adds
            # the step around it.
            value = filename_extract.parse_by_format(
                extracted, config.date_format, config.output_type
            )
        else:
            value = extracted

        return {"value": value, "filename": filename, "extracted": extracted}
