"""The 12 mutating 'act' tools. These NEVER execute on their own -- each
validates via validate_via() (a rolled-back SAVEPOINT against the real
service, CIVEX-49) and returns a "proposed" REST request. The frontend
executes that request verbatim only after the user clicks Approve, so the
model can never mutate data on its own and can never control an arbitrary
URL. Existence/duplicate pre-checks that give the model actionable retry
guidance (e.g. "already exists -- use add_schema_field instead") are kept as
fast-fail checks ahead of the real call, not replaced by it.
"""

from __future__ import annotations

from civex.services.ai.tools._shared import (
    ActTool,
    Refused,
    collection_names,
    filled,
    given,
    need_collection,
    need_record,
    need_schema,
    propose,
    q,
    schema_names,
    validate_via,
)
from civex.services.ai.tools.base import AiToolContext
from civex.services.schema_service import VALID_DTYPES

_SLUG = {
    "type": "string",
    "description": "Machine key: lowercase letters, digits and underscores, not starting with a digit (e.g. soil_sample). Workflows and CSV headers reference this.",
}
_LABEL = {
    "type": "string",
    "description": "Human-facing display name; free text with spaces and capitals (e.g. 'Soil Sample'). Set this whenever the natural name is not already a slug.",
}
_FIELD_TYPE = {
    "type": "string",
    "enum": sorted(VALID_DTYPES),
    "description": (
        "Exactly one of these values, verbatim — no brackets, no generics, no "
        "combining two types into one string. For a link to another schema use "
        "'reference' or 'reference_list', not 'string'."
    ),
}
# What the services call it, where that isn't what the request does.
_ARGUMENT = {"rename": "new_name", "default": "default_value"}


class CreateRecordTool(ActTool):
    name = "create_record"
    description = "Propose creating a new record in a collection. Requires user approval in the UI before it is saved."
    input_schema = {
        "type": "object",
        "properties": {
            "collection": {
                "type": "string",
                "description": "Target collection (must exist)",
            },
            "schema": {
                "type": "string",
                "description": "Schema the record conforms to (must exist)",
            },
            "data": {
                "type": "object",
                "description": "Field name → value map for the new record",
            },
        },
        "required": ["collection", "schema", "data"],
    }

    def propose_from(self, tool_input: dict, ctx: AiToolContext) -> str:
        collection, schema = tool_input["collection"], tool_input["schema"]
        data = tool_input.get("data") or {}
        need_collection(ctx, collection)
        need_schema(ctx, schema)
        validate_via(ctx, ctx.record_svc.add, collection, schema, data)
        return propose(
            self.name,
            f"Create a new '{schema}' record in collection '{collection}'.",
            "POST",
            f"/api/collections/{q(collection)}/records",
            body={"schema_name": schema, "data": data},
            preview={"collection": collection, "schema": schema, "data": data},
        )


class UpdateRecordTool(ActTool):
    name = "update_record"
    description = "Propose updating fields on an existing record. Requires user approval in the UI."
    input_schema = {
        "type": "object",
        "properties": {
            "record_id": {
                "type": "string",
                "description": "UUID (or unique prefix) of the record",
            },
            "data": {
                "type": "object",
                "description": "Field name → new value map (only the fields to change)",
            },
        },
        "required": ["record_id", "data"],
    }

    def propose_from(self, tool_input: dict, ctx: AiToolContext) -> str:
        data = tool_input.get("data") or {}
        rec = need_record(ctx, tool_input["record_id"])
        if not data:
            raise Refused("No fields provided to update.")
        # Only the fields named change, merged when the change is approved
        # (`merge`): PATCH alone replaces the whole data, which would clear
        # every field left out, and a snapshot taken now would undo whatever
        # changed the record before approval (another proposal included).
        validate_via(ctx, ctx.record_svc.patch, str(rec.id), data)
        return propose(
            self.name,
            f"Update record {str(rec.id)[:8]} ({rec.schema_name}) — set {', '.join(data.keys())}.",
            "PATCH",
            f"/api/records/{q(rec.id)}",
            body={"data": data, "merge": True},
            preview={"record_id": str(rec.id), "schema": rec.schema_name, "data": data},
        )


class DeleteRecordTool(ActTool):
    name = "delete_record"
    description = (
        "Propose deleting a record. Destructive — requires user approval in the UI."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "record_id": {
                "type": "string",
                "description": "UUID of the record to delete",
            }
        },
        "required": ["record_id"],
    }

    def propose_from(self, tool_input: dict, ctx: AiToolContext) -> str:
        rec = need_record(ctx, tool_input["record_id"])
        return propose(
            self.name,
            f"Delete record {str(rec.id)[:8]} ({rec.schema_name}). This cannot be undone.",
            "DELETE",
            f"/api/records/{q(rec.id)}",
            destructive=True,
            preview={
                "record_id": str(rec.id),
                "schema": rec.schema_name,
                "data": rec.data,
            },
        )


class CreateSchemaTool(ActTool):
    name = "create_schema"
    description = (
        "Propose creating a new schema, optionally with all of its fields, in a single proposal. "
        "Requires one user approval in the UI. "
        "ALWAYS pass 'fields' here when the schema needs more than one field — this creates the schema "
        "and every field as one approval instead of forcing the user to click Approve once per field via "
        "add_schema_field. Only use add_schema_field afterward for fields added to an already-existing schema."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "name": _SLUG,
            "label": _LABEL,
            "description": {"type": "string"},
            "parent": {
                "type": "string",
                "description": "Optional parent schema to inherit fields from",
            },
            "fields": {
                "type": "array",
                "description": "Optional: fields to create along with the schema, in one proposal.",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": _SLUG,
                        "label": _LABEL,
                        "type": _FIELD_TYPE,
                        "required": {"type": "boolean", "default": False},
                        "restrictions": {
                            "type": "object",
                            "description": "See the restrictions reference in the system prompt for valid keys per type.",
                        },
                        "default": {"description": "Optional default value"},
                    },
                    "required": ["name", "type"],
                },
            },
        },
        "required": ["name"],
    }

    def propose_from(self, tool_input: dict, ctx: AiToolContext) -> str:
        name = tool_input["name"]
        parent = tool_input.get("parent")
        fields = tool_input.get("fields") or []
        known = schema_names(ctx)
        if name in known:
            raise Refused(
                f"Schema '{name}' already exists — do not retry create_schema for it. "
                "If it's missing fields, call add_schema_field for each one instead; "
                "to change an existing field, use update_schema_field."
            )
        if parent and parent not in known:
            raise Refused(f"Parent schema '{parent}' does not exist.")
        for f in fields:
            if not f.get("name") or not f.get("type"):
                raise Refused("Each field needs a 'name' and 'type'.")
        validate_via(
            ctx,
            ctx.schema_svc.create_with_fields,
            name,
            tool_input.get("description"),
            parent,
            fields,
            tool_input.get("label"),
        )
        body = {
            "name": name,
            **filled(tool_input, "label", "description", "parent", "fields"),
        }
        extra = f" inheriting from '{parent}'" if parent else ""
        field_note = (
            f" with {len(fields)} field{'s' if len(fields) != 1 else ''}"
            if fields
            else ""
        )
        return propose(
            self.name,
            f"Create schema '{name}'{extra}{field_note}.",
            "POST",
            "/api/schemas",
            body=body,
            preview=body,
        )


class UpdateSchemaTool(ActTool):
    name = "update_schema"
    description = "Propose renaming a schema, changing its label or description, or setting its display fields. Requires user approval."
    input_schema = {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "Current schema name (must exist)",
            },
            "rename": {"type": "string"},
            "label": {
                "type": "string",
                "description": "Human-facing display name; free text with spaces and capitals.",
            },
            "description": {"type": "string"},
            "display_template": {
                "type": "string",
                "description": (
                    "Template naming the schema's records, e.g. '{site}-{taken_on:YYYY-MM}'. "
                    "Variables are field names in braces; formats follow a colon "
                    "(upper, lower, slug, trunc(N), 03, .2f, a date pattern)."
                ),
            },
        },
        "required": ["name"],
    }

    def propose_from(self, tool_input: dict, ctx: AiToolContext) -> str:
        name = tool_input["name"]
        need_schema(ctx, name)
        body = given(tool_input, "rename", "label", "description", "display_template")
        if not body:
            raise Refused(
                "Nothing to change (provide rename, label, description, or display_template)."
            )
        kwargs = {_ARGUMENT.get(k, k): v for k, v in body.items()}
        validate_via(ctx, ctx.schema_svc.update, name, **kwargs)
        summary = (
            f"Rename schema '{name}' to '{body['rename']}'."
            if "rename" in body
            else f"Update schema '{name}'."
        )
        return propose(
            self.name,
            summary,
            "PATCH",
            f"/api/schemas/{q(name)}",
            body=body,
            preview={"name": name, **body},
        )


class DeleteSchemaTool(ActTool):
    name = "delete_schema"
    description = (
        "Propose deleting a schema. Destructive — requires user approval in the UI."
    )
    input_schema = {
        "type": "object",
        "properties": {"name": {"type": "string"}},
        "required": ["name"],
    }

    def propose_from(self, tool_input: dict, ctx: AiToolContext) -> str:
        name = tool_input["name"]
        need_schema(ctx, name)
        validate_via(ctx, ctx.schema_svc.delete, name)
        return propose(
            self.name,
            f"Delete schema '{name}'. This cannot be undone.",
            "DELETE",
            f"/api/schemas/{q(name)}",
            destructive=True,
            preview={"name": name},
        )


class AddSchemaFieldTool(ActTool):
    name = "add_schema_field"
    description = (
        "Propose adding a field to an existing schema. Requires user approval."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "schema": {
                "type": "string",
                "description": "Schema to add the field to (must exist)",
            },
            "name": _SLUG,
            "label": _LABEL,
            "type": _FIELD_TYPE,
            "required": {"type": "boolean", "default": False},
            "restrictions": {
                "type": "object",
                "description": "Optional restriction map (min/max, choices, accept, schema, ...)",
            },
            "default": {"description": "Optional default value"},
        },
        "required": ["schema", "name", "type"],
    }

    def propose_from(self, tool_input: dict, ctx: AiToolContext) -> str:
        schema, fname, ftype = (
            tool_input["schema"],
            tool_input["name"],
            tool_input["type"],
        )
        need_schema(ctx, schema)
        validate_via(
            ctx,
            ctx.schema_svc.add_field,
            schema,
            fname,
            ftype,
            required=bool(tool_input.get("required", False)),
            restrictions=tool_input.get("restrictions"),
            default_value=tool_input.get("default"),
            label=tool_input.get("label"),
        )
        body = {
            "name": fname,
            "type": ftype,
            "required": bool(tool_input.get("required", False)),
            **filled(tool_input, "label", "restrictions"),
            **given(tool_input, "default"),
        }
        return propose(
            self.name,
            f"Add field '{fname}' ({ftype}) to schema '{schema}'.",
            "POST",
            f"/api/schemas/{q(schema)}/fields",
            body=body,
            preview={"schema": schema, **body},
        )


class UpdateSchemaFieldTool(ActTool):
    name = "update_schema_field"
    description = "Propose changing a field on a schema (rename, required, restrictions, default). Requires user approval."
    input_schema = {
        "type": "object",
        "properties": {
            "schema": {"type": "string"},
            "field": {
                "type": "string",
                "description": "Current field name (must exist on the schema)",
            },
            "rename": _SLUG,
            "label": _LABEL,
            "required": {"type": "boolean"},
            "restrictions": {"type": "object"},
            "default": {"description": "New default value"},
        },
        "required": ["schema", "field"],
    }

    def propose_from(self, tool_input: dict, ctx: AiToolContext) -> str:
        schema, field = tool_input["schema"], tool_input["field"]
        need_schema(ctx, schema)
        body = given(
            tool_input, "rename", "label", "required", "restrictions", "default"
        )
        if not body:
            raise Refused("Nothing to change on the field.")
        kwargs = {_ARGUMENT.get(k, k): v for k, v in body.items()}
        validate_via(ctx, ctx.schema_svc.update_field, schema, field, **kwargs)
        summary = (
            f"Rename field '{field}' to '{body['rename']}' on schema '{schema}'."
            if "rename" in body
            else f"Update field '{field}' on schema '{schema}'."
        )
        return propose(
            self.name,
            summary,
            "PATCH",
            f"/api/schemas/{q(schema)}/fields/{q(field)}",
            body=body,
            preview={"schema": schema, "field": field, **body},
        )


class DeleteSchemaFieldTool(ActTool):
    name = "delete_schema_field"
    description = "Propose removing a field from a schema. Destructive — requires user approval in the UI."
    input_schema = {
        "type": "object",
        "properties": {"schema": {"type": "string"}, "field": {"type": "string"}},
        "required": ["schema", "field"],
    }

    def propose_from(self, tool_input: dict, ctx: AiToolContext) -> str:
        schema, field = tool_input["schema"], tool_input["field"]
        need_schema(ctx, schema)
        validate_via(ctx, ctx.schema_svc.delete_field, schema, field)
        return propose(
            self.name,
            f"Remove field '{field}' from schema '{schema}'. This cannot be undone.",
            "DELETE",
            f"/api/schemas/{q(schema)}/fields/{q(field)}",
            destructive=True,
            preview={"schema": schema, "field": field},
        )


class CreateCollectionTool(ActTool):
    name = "create_collection"
    description = "Propose creating a new collection. Requires user approval in the UI."
    input_schema = {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "description": {"type": "string"},
            "scope": {
                "type": "string",
                "enum": ["local", "global"],
                "description": "'global' collections hold shared reference data "
                "any collection's records may reference; default 'local'.",
            },
        },
        "required": ["name"],
    }

    def propose_from(self, tool_input: dict, ctx: AiToolContext) -> str:
        name = tool_input["name"]
        if name in collection_names(ctx):
            raise Refused(
                f"Collection '{name}' already exists — do not retry create_collection for it. "
                "To change it, use update_collection instead."
            )
        validate_via(
            ctx,
            ctx.collection_svc.create,
            name,
            tool_input.get("description"),
            scope=tool_input.get("scope") or "local",
        )
        body = {"name": name, **filled(tool_input, "description", "scope")}
        return propose(
            self.name,
            f"Create collection '{name}'.",
            "POST",
            "/api/collections",
            body=body,
            preview=body,
        )


class UpdateCollectionTool(ActTool):
    name = "update_collection"
    description = (
        "Propose renaming a collection or changing its description or scope. "
        "Requires user approval."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "Current collection name (must exist)",
            },
            "rename": {"type": "string"},
            "description": {"type": "string"},
            "scope": {"type": "string", "enum": ["local", "global"]},
        },
        "required": ["name"],
    }

    def propose_from(self, tool_input: dict, ctx: AiToolContext) -> str:
        name = tool_input["name"]
        need_collection(ctx, name)
        body = given(tool_input, "rename", "description", "scope")
        if not body:
            raise Refused("Nothing to change (provide rename, description or scope).")
        validate_via(
            ctx,
            ctx.collection_svc.update,
            name,
            new_name=body.get("rename"),
            description=body.get("description"),
            scope=body.get("scope"),
        )
        summary = (
            f"Rename collection '{name}' to '{body['rename']}'."
            if "rename" in body
            else f"Update collection '{name}'."
        )
        return propose(
            self.name,
            summary,
            "PATCH",
            f"/api/collections/{q(name)}",
            body=body,
            preview={"name": name, **body},
        )


class DeleteCollectionTool(ActTool):
    name = "delete_collection"
    description = (
        "Propose deleting a collection. Destructive — requires user approval in the UI."
    )
    input_schema = {
        "type": "object",
        "properties": {"name": {"type": "string"}},
        "required": ["name"],
    }

    def propose_from(self, tool_input: dict, ctx: AiToolContext) -> str:
        name = tool_input["name"]
        need_collection(ctx, name)
        validate_via(ctx, ctx.collection_svc.delete, name)
        return propose(
            self.name,
            f"Delete collection '{name}' and its records. This cannot be undone.",
            "DELETE",
            f"/api/collections/{q(name)}",
            destructive=True,
            preview={"name": name},
        )
