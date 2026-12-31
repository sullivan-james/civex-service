"""`civex/value_from_filename`: a piece of a file's name, read the way the
`from_filename` field rule reads one (`domain.filename_extract`)."""

from __future__ import annotations

from datetime import date
from pathlib import PurePosixPath

from civex.domain import filename_extract
from civex.domain.crosswalk.frictionless import Port
from civex.domain.exceptions import ValidationError
from civex.workflows import ports
from civex.workflows.builtins import Call


def step(call: Call) -> dict[str, Port]:
    files, c = call.files("files"), call.config
    if not files:
        raise ValidationError("There is no file to read the name of.")
    if len(call.ctx.records) > 1:
        # It gives one value: saved, every record of the run would get it.
        raise ValidationError(
            f"This run is about {len(call.ctx.records):,} records, and this step reads "
            "one file's name. Run it on one record at a time, or read the names in a "
            "script."
        )
    name = PurePosixPath(min(files)).name
    value, _ = filename_extract.read(name, c["pattern"], c["read_as"], c["date_format"])
    text = value.isoformat() if isinstance(value, date) else str(value)
    call.said.append(f"Took {text} from {name}")
    ports.write_value(call.out / "value.txt", text)
    return {}
