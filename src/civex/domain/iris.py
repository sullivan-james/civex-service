"""Global names: a vocabulary term's IRI, and a record's.

A field or a kind of record may name the concept it stands for in a shared
vocabulary (`term`): an absolute IRI such as
``http://vocab.nerc.ac.uk/collection/P01/current/ADEPZZ01/``. civex checks
only its form (`validate_term`); what it means is the vocabulary's.

A record is named globally by its id: ``urn:uuid:<id>`` inside a bundle or
anywhere a project's address is not known, or, where a host serves the
project, ``<base>/records/<id>`` under the base address the host gives
(`record_iri`). civex never makes up a host's address.
"""

from __future__ import annotations

import re
import uuid

from civex.domain.exceptions import ValidationError

MAX_TERM_LENGTH = 2048

# RFC 3987: a scheme, then anything but spaces, controls and the characters
# an IRI may not hold unescaped.
_IRI = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:[^\s<>\"{}|\\^`\x00-\x1f\x7f]+$")


def validate_term(value: object) -> str | None:
    """A `term` as stored: an absolute IRI, or None for none (None or blank).
    Raises ValidationError for anything else."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValidationError("term must be text: an IRI such as https://…")
    text = value.strip()
    if not text:
        return None
    if len(text) > MAX_TERM_LENGTH:
        raise ValidationError(f"term is longer than {MAX_TERM_LENGTH} characters")
    if not _IRI.match(text):
        raise ValidationError(
            f"term '{value}' is not an absolute IRI: it starts with a scheme "
            "(such as https:) and has no spaces"
        )
    return text


def record_iri(record_id: uuid.UUID | str, base: str | None = None) -> str:
    """A record's global name: ``urn:uuid:<id>``, or ``<base>/records/<id>``
    when a host gives the project's base address
    (``https://<host>/<owner>/<repo>``)."""
    rid = str(uuid.UUID(str(record_id)))
    if not base:
        return f"urn:uuid:{rid}"
    return f"{base.strip().rstrip('/')}/records/{rid}"
