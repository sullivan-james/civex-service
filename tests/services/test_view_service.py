"""ViewService: create/get/list/update/delete for saved column/filter/sort
definitions against a base schema's own fields."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from civex.context import AppContext
from civex.domain.dtos import ViewDTO
from civex.domain.exceptions import AlreadyExistsError, NotFoundError, ValidationError


def export_view(ctx: AppContext, schema: str, view: str) -> SimpleNamespace:
    """The rows a view's table export holds, and the file plan when it takes
    files: what `civex view export` writes, before it is put in a file."""
    selection = ctx.view_svc.table_selection(schema, view)
    plan = ctx.file_access_svc.plan(selection)
    rows: list[dict] = []
    for table in plan.tables:
        for page in ctx.file_access_svc.table_rows(selection, plan, table):
            rows.extend(page)
    return SimpleNamespace(rows=rows, files=plan if selection.files else None)


def test_create_view_returns_defaults_for_omitted_fields(ctx: AppContext, make_schema):
    make_schema("trial", fields=[("subject", "string"), ("status", "string")])
    ctx.commit()

    view = ctx.view_svc.create("trial", "all_records")
    ctx.commit()

    assert view.name == "all_records"
    assert view.schema_name == "trial"
    assert view.columns == []
    assert view.filter_tree is None
    assert view.sort == []


def test_create_view_with_columns_filter_and_sort(ctx: AppContext, make_schema):
    make_schema("trial", fields=[("subject", "string"), ("status", "string")])
    ctx.commit()

    view = ctx.view_svc.create(
        "trial",
        "active",
        columns=["subject", "status"],
        filter_tree={"field": "status", "op": "eq", "value": "active"},
        sort=[{"field": "subject", "direction": "desc"}],
    )
    ctx.commit()

    assert view.columns == ["subject", "status"]
    assert view.filter_tree == {"field": "status", "op": "eq", "value": "active"}
    assert view.sort == [{"field": "subject", "direction": "desc"}]


def test_create_view_includes_inherited_fields(ctx: AppContext, make_schema):
    make_schema("base", fields=[("site", "string")])
    ctx.schema_svc.create("child", parent="base")
    ctx.schema_svc.add_field("child", "subject", "string")
    ctx.commit()

    view = ctx.view_svc.create("child", "with_inherited", columns=["subject", "site"])
    ctx.commit()

    assert view.columns == ["subject", "site"]


def test_create_view_rejects_unknown_column(ctx: AppContext, make_schema):
    make_schema("trial", fields=[("subject", "string")])
    ctx.commit()

    with pytest.raises(ValidationError):
        ctx.view_svc.create("trial", "bad", columns=["nonexistent"])


def test_create_view_rejects_unknown_filter_field(ctx: AppContext, make_schema):
    make_schema("trial", fields=[("subject", "string")])
    ctx.commit()

    with pytest.raises(ValidationError):
        ctx.view_svc.create(
            "trial", "bad", filter_tree={"field": "nonexistent", "op": "eq", "value": 1}
        )


def test_create_view_rejects_malformed_filter_tree(ctx: AppContext, make_schema):
    make_schema("trial", fields=[("subject", "string")])
    ctx.commit()

    with pytest.raises(ValidationError):
        ctx.view_svc.create("trial", "bad", filter_tree={"op": "eq"})


def test_create_view_rejects_unknown_sort_field(ctx: AppContext, make_schema):
    make_schema("trial", fields=[("subject", "string")])
    ctx.commit()

    with pytest.raises(ValidationError):
        ctx.view_svc.create("trial", "bad", sort=[{"field": "nonexistent"}])


def test_create_view_rejects_invalid_sort_direction(ctx: AppContext, make_schema):
    make_schema("trial", fields=[("subject", "string")])
    ctx.commit()

    with pytest.raises(ValidationError):
        ctx.view_svc.create(
            "trial", "bad", sort=[{"field": "subject", "direction": "sideways"}]
        )


def test_view_names_are_free_text(ctx: AppContext, make_schema):
    make_schema("trial")
    ctx.commit()

    view = ctx.view_svc.create("trial", "  Missing table (QC) – Étude 2  ")
    ctx.commit()

    assert view.name == "Missing table (QC) – Étude 2"
    assert ctx.view_svc.get("trial", "Missing table (QC) – Étude 2").id == view.id
    renamed = ctx.view_svc.update("trial", view.name, new_name="Needs  review ")
    assert renamed.name == "Needs  review"


@pytest.mark.parametrize("bad", ["", "   ", "a/b", "a\\b", "..", "x" * 300])
def test_view_names_still_have_to_fit_in_a_url(ctx: AppContext, make_schema, bad):
    make_schema("trial")
    ctx.commit()

    with pytest.raises(ValidationError):
        ctx.view_svc.create("trial", bad)


def test_create_view_on_missing_schema_raises_not_found(ctx: AppContext):
    with pytest.raises(NotFoundError):
        ctx.view_svc.create("missing", "view1")


def test_create_duplicate_view_name_on_same_schema_raises_already_exists(
    ctx: AppContext, make_schema
):
    make_schema("trial")
    ctx.commit()
    ctx.view_svc.create("trial", "view1")
    ctx.commit()

    with pytest.raises(AlreadyExistsError):
        ctx.view_svc.create("trial", "view1")


def test_same_view_name_allowed_on_different_schemas(ctx: AppContext, make_schema):
    make_schema("trial_a")
    make_schema("trial_b")
    ctx.commit()

    ctx.view_svc.create("trial_a", "active")
    ctx.view_svc.create("trial_b", "active")
    ctx.commit()

    assert ctx.view_svc.get("trial_a", "active").schema_name == "trial_a"
    assert ctx.view_svc.get("trial_b", "active").schema_name == "trial_b"


def test_get_missing_view_raises_not_found(ctx: AppContext, make_schema):
    make_schema("trial")
    ctx.commit()

    with pytest.raises(NotFoundError):
        ctx.view_svc.get("trial", "missing")


def test_list_all_returns_views_for_schema_only(ctx: AppContext, make_schema):
    make_schema("trial_a")
    make_schema("trial_b")
    ctx.commit()
    ctx.view_svc.create("trial_a", "view1")
    ctx.view_svc.create("trial_a", "view2")
    ctx.view_svc.create("trial_b", "view3")
    ctx.commit()

    names = {v.name for v in ctx.view_svc.list_all("trial_a")}
    assert names == {"view1", "view2"}


def test_list_across_schemas_returns_views_from_every_schema(
    ctx: AppContext, make_schema
):
    make_schema("trial_a")
    make_schema("trial_b")
    ctx.commit()
    ctx.view_svc.create("trial_a", "view1")
    ctx.view_svc.create("trial_b", "view2")
    ctx.commit()

    views = ctx.view_svc.list_across_schemas()
    assert {(v.schema_name, v.name) for v in views} == {
        ("trial_a", "view1"),
        ("trial_b", "view2"),
    }


def test_update_view_renames_and_replaces_columns_filter_sort(
    ctx: AppContext, make_schema
):
    make_schema("trial", fields=[("subject", "string"), ("status", "string")])
    ctx.commit()
    ctx.view_svc.create("trial", "view1", columns=["subject"])
    ctx.commit()

    updated = ctx.view_svc.update(
        "trial",
        "view1",
        new_name="view1_renamed",
        columns=["status"],
        filter_tree={"field": "status", "op": "eq", "value": "x"},
        sort=[{"field": "status", "direction": "asc"}],
    )
    ctx.commit()

    assert updated.name == "view1_renamed"
    assert updated.columns == ["status"]
    assert updated.filter_tree == {"field": "status", "op": "eq", "value": "x"}
    assert updated.sort == [{"field": "status", "direction": "asc"}]

    fetched = ctx.view_svc.get("trial", "view1_renamed")
    assert fetched.columns == ["status"]


def test_update_view_omitting_a_field_leaves_it_unchanged(ctx: AppContext, make_schema):
    make_schema("trial", fields=[("subject", "string")])
    ctx.commit()
    ctx.view_svc.create("trial", "view1", columns=["subject"])
    ctx.commit()

    updated = ctx.view_svc.update("trial", "view1")
    ctx.commit()

    assert updated.columns == ["subject"]


def test_update_view_clearing_filter_tree(ctx: AppContext, make_schema):
    make_schema("trial", fields=[("status", "string")])
    ctx.commit()
    ctx.view_svc.create(
        "trial", "view1", filter_tree={"field": "status", "op": "eq", "value": "a"}
    )
    ctx.commit()

    updated = ctx.view_svc.update("trial", "view1", filter_tree=None)
    ctx.commit()

    assert updated.filter_tree is None


def test_update_view_rename_conflict_raises_already_exists(
    ctx: AppContext, make_schema
):
    make_schema("trial")
    ctx.commit()
    ctx.view_svc.create("trial", "view1")
    ctx.view_svc.create("trial", "view2")
    ctx.commit()

    with pytest.raises(AlreadyExistsError):
        ctx.view_svc.update("trial", "view1", new_name="view2")


def test_update_missing_view_raises_not_found(ctx: AppContext, make_schema):
    make_schema("trial")
    ctx.commit()

    with pytest.raises(NotFoundError):
        ctx.view_svc.update("trial", "missing", new_name="new")


def test_delete_view(ctx: AppContext, make_schema):
    make_schema("trial")
    ctx.commit()
    ctx.view_svc.create("trial", "view1")
    ctx.commit()

    ctx.view_svc.delete("trial", "view1")
    ctx.commit()

    with pytest.raises(NotFoundError):
        ctx.view_svc.get("trial", "view1")
    assert ctx.view_svc.list_all("trial") == []


def test_delete_missing_view_raises_not_found(ctx: AppContext, make_schema):
    make_schema("trial")
    ctx.commit()

    with pytest.raises(NotFoundError):
        ctx.view_svc.delete("trial", "missing")


def test_purging_schema_deletes_its_views(ctx: AppContext, make_schema):
    make_schema("trial")
    ctx.commit()
    ctx.view_svc.create("trial", "view1")
    ctx.commit()

    ctx.schema_svc.delete("trial")
    ctx.commit()
    ctx.schema_svc.purge("trial")
    ctx.commit()

    ctx.schema_svc.create("trial")
    ctx.commit()
    assert ctx.view_svc.list_all("trial") == []


# --- Single-hop reference-field joins ---


def _make_invoice_customer_schemas(ctx: AppContext, make_schema):
    make_schema("customer", fields=[("email", "string"), ("region", "string")])
    make_schema("invoice", fields=[("amount", "integer")])
    ctx.schema_svc.add_field(
        "invoice", "customer", "reference", restrictions={"schema": "customer"}
    )
    ctx.commit()


def test_create_view_accepts_single_hop_reference_join_column(
    ctx: AppContext, make_schema
):
    _make_invoice_customer_schemas(ctx, make_schema)

    view = ctx.view_svc.create(
        "invoice", "with_customer", columns=["amount", "customer.email"]
    )
    ctx.commit()

    assert view.columns == ["amount", "customer.email"]


def test_create_view_rejects_join_through_reference_list_field(
    ctx: AppContext, make_schema
):
    make_schema("customer", fields=[("email", "string")])
    make_schema("invoice")
    ctx.schema_svc.add_field(
        "invoice",
        "customers",
        "reference_list",
        restrictions={"schema": "customer"},
    )
    ctx.commit()

    with pytest.raises(ValidationError):
        ctx.view_svc.create("invoice", "bad", columns=["customers.email"])


def test_create_view_rejects_multi_hop_join_column(ctx: AppContext, make_schema):
    _make_invoice_customer_schemas(ctx, make_schema)
    ctx.schema_svc.add_field(
        "customer", "region_ref", "reference", restrictions={"schema": "customer"}
    )
    ctx.commit()

    with pytest.raises(ValidationError):
        ctx.view_svc.create("invoice", "bad", columns=["customer.region_ref.email"])


def test_create_view_rejects_join_through_non_reference_field(
    ctx: AppContext, make_schema
):
    make_schema("invoice", fields=[("amount", "integer")])
    ctx.commit()

    with pytest.raises(ValidationError):
        ctx.view_svc.create("invoice", "bad", columns=["amount.email"])


def test_create_view_rejects_join_through_reference_without_schema_restriction(
    ctx: AppContext, make_schema
):
    make_schema("customer", fields=[("email", "string")])
    make_schema("invoice")
    ctx.schema_svc.add_field("invoice", "customer", "reference")
    ctx.commit()

    with pytest.raises(ValidationError):
        ctx.view_svc.create("invoice", "bad", columns=["customer.email"])


def test_create_view_rejects_unknown_join_target_field(ctx: AppContext, make_schema):
    _make_invoice_customer_schemas(ctx, make_schema)

    with pytest.raises(ValidationError):
        ctx.view_svc.create("invoice", "bad", columns=["customer.nonexistent"])


def test_update_view_accepts_join_column(ctx: AppContext, make_schema):
    _make_invoice_customer_schemas(ctx, make_schema)
    ctx.view_svc.create("invoice", "view1", columns=["amount"])
    ctx.commit()

    updated = ctx.view_svc.update(
        "invoice", "view1", columns=["amount", "customer.email"]
    )
    ctx.commit()

    assert updated.columns == ["amount", "customer.email"]


# --- joining reference columns at query time ---


def test_preview_rows_joins_reference_field(
    ctx: AppContext, make_schema, make_collection
):
    _make_invoice_customer_schemas(ctx, make_schema)
    make_collection("study")
    ctx.commit()
    customer = ctx.record_svc.add(
        "study", "customer", {"email": "a@example.com", "region": "west"}
    )
    invoice = ctx.record_svc.add(
        "study", "invoice", {"amount": 100, "customer": str(customer.id)}
    )
    ctx.commit()
    ctx.view_svc.create(
        "invoice", "with_customer", columns=["amount", "customer.email"]
    )
    ctx.commit()

    rows, _ = ctx.view_svc.preview(
        "invoice", columns=ctx.view_svc.get("invoice", "with_customer").columns
    )

    assert rows == [{"amount": 100, "customer.email": "a@example.com"}]


def test_preview_rows_returns_none_for_unset_reference(
    ctx: AppContext, make_schema, make_collection
):
    _make_invoice_customer_schemas(ctx, make_schema)
    make_collection("study")
    ctx.commit()
    invoice = ctx.record_svc.add("study", "invoice", {"amount": 50})
    ctx.commit()
    ctx.view_svc.create(
        "invoice", "with_customer", columns=["amount", "customer.email"]
    )
    ctx.commit()

    rows, _ = ctx.view_svc.preview(
        "invoice", columns=ctx.view_svc.get("invoice", "with_customer").columns
    )

    assert rows == [{"amount": 50, "customer.email": None}]


# --- preview: live rows for an unsaved column/filter/sort selection ---


def test_preview_joins_and_filters_across_collections(
    ctx: AppContext, make_schema, make_collection
):
    _make_invoice_customer_schemas(ctx, make_schema)
    make_collection("study_a", scope="global")
    make_collection("study_b")
    ctx.commit()
    customer = ctx.record_svc.add(
        "study_a", "customer", {"email": "a@example.com", "region": "west"}
    )
    ctx.record_svc.add(
        "study_a", "invoice", {"amount": 100, "customer": str(customer.id)}
    )
    ctx.record_svc.add(
        "study_b", "invoice", {"amount": 5, "customer": str(customer.id)}
    )
    ctx.commit()

    rows, total = ctx.view_svc.preview(
        "invoice",
        columns=["amount", "customer.email"],
        filter_tree={"field": "amount", "op": "gte", "value": 10},
    )

    assert total == 1
    assert rows == [{"amount": 100, "customer.email": "a@example.com"}]


def test_preview_sorts_by_joined_column(ctx: AppContext, make_schema, make_collection):
    _make_invoice_customer_schemas(ctx, make_schema)
    make_collection("study")
    ctx.commit()
    alice = ctx.record_svc.add(
        "study", "customer", {"email": "alice@example.com", "region": "west"}
    )
    bob = ctx.record_svc.add(
        "study", "customer", {"email": "bob@example.com", "region": "east"}
    )
    ctx.record_svc.add("study", "invoice", {"amount": 1, "customer": str(bob.id)})
    ctx.record_svc.add("study", "invoice", {"amount": 2, "customer": str(alice.id)})
    ctx.commit()

    rows, total = ctx.view_svc.preview(
        "invoice",
        columns=["amount", "customer.email"],
        sort=[{"field": "amount", "direction": "asc"}],
    )

    assert total == 2
    assert [r["customer.email"] for r in rows] == [
        "bob@example.com",
        "alice@example.com",
    ]


def test_preview_paginates_while_total_reflects_full_match(
    ctx: AppContext, make_schema, make_collection
):
    make_schema("trial", fields=[("subject", "integer")])
    make_collection("study")
    ctx.commit()
    for i in range(5):
        ctx.record_svc.add("study", "trial", {"subject": i})
    ctx.commit()

    rows, total = ctx.view_svc.preview(
        "trial",
        columns=["subject"],
        sort=[{"field": "subject", "direction": "asc"}],
        limit=2,
        offset=1,
    )

    assert total == 5
    assert [r["subject"] for r in rows] == [1, 2]


def test_preview_rejects_unknown_column(ctx: AppContext, make_schema):
    make_schema("trial", fields=[("subject", "string")])
    ctx.commit()

    with pytest.raises(ValidationError):
        ctx.view_svc.preview("trial", columns=["nope"])


def test_preview_rejects_unknown_filter_field(ctx: AppContext, make_schema):
    make_schema("trial", fields=[("subject", "string")])
    ctx.commit()

    with pytest.raises(ValidationError):
        ctx.view_svc.preview(
            "trial", filter_tree={"field": "nope", "op": "eq", "value": "x"}
        )


def test_preview_rows_returns_none_for_dangling_reference(
    ctx: AppContext, make_schema, make_collection
):
    import uuid

    _make_invoice_customer_schemas(ctx, make_schema)
    make_collection("study")
    ctx.commit()
    invoice = ctx.record_svc.add("study", "invoice", {"amount": 50})
    # Writes reject a reference to a missing record, so dangle it underneath
    # the service, the way a since-purged target would leave it.
    ctx.record_svc._records.lock_for_edit([invoice.id])
    ctx.record_svc._records.update(
        id=invoice.id,
        data=ctx.record_svc._names_to_ids(
            {"amount": 50, "customer": str(uuid.uuid4())},
            ctx.schema_svc.resolver()(invoice.schema_id),
        ),
    )
    ctx.commit()
    ctx.view_svc.create(
        "invoice", "with_customer", columns=["amount", "customer.email"]
    )
    ctx.commit()

    rows, _ = ctx.view_svc.preview(
        "invoice", columns=ctx.view_svc.get("invoice", "with_customer").columns
    )

    assert rows == [{"amount": 50, "customer.email": None}]


# --- export: querying, filtering, sorting, and file bundling ---


def _file_ref(sha256: str, filename: str, size: int = 10) -> dict:
    return {"sha256": sha256, "filename": filename, "size": size}


def test_export_joins_filters_and_sorts(ctx: AppContext, make_schema, make_collection):
    _make_invoice_customer_schemas(ctx, make_schema)
    make_collection("study")
    ctx.commit()
    customer = ctx.record_svc.add(
        "study", "customer", {"email": "a@example.com", "region": "west"}
    )
    ctx.record_svc.add(
        "study", "invoice", {"amount": 300, "customer": str(customer.id)}
    )
    ctx.record_svc.add(
        "study", "invoice", {"amount": 100, "customer": str(customer.id)}
    )
    ctx.record_svc.add("study", "invoice", {"amount": 50})  # filtered out below
    ctx.commit()
    ctx.view_svc.create(
        "invoice",
        "big_orders",
        columns=["amount", "customer.email"],
        filter_tree={"field": "amount", "op": "gte", "value": 100},
        sort=[{"field": "amount", "direction": "asc"}],
    )
    ctx.commit()

    export = export_view(ctx, "invoice", "big_orders")

    assert export.rows == [
        {"amount": 100, "customer.email": "a@example.com"},
        {"amount": 300, "customer.email": "a@example.com"},
    ]
    assert export.files is None


def test_export_spans_every_dataset_for_the_schema(
    ctx: AppContext, make_schema, make_collection
):
    make_schema("trial", fields=[("subject", "string")])
    make_collection("study1")
    make_collection("study2")
    ctx.commit()
    ctx.record_svc.add("study1", "trial", {"subject": "S01"})
    ctx.record_svc.add("study2", "trial", {"subject": "S02"})
    ctx.commit()
    ctx.view_svc.create("trial", "all", columns=["subject"])
    ctx.commit()

    export = export_view(ctx, "trial", "all")

    assert {row["subject"] for row in export.rows} == {"S01", "S02"}


def test_export_bundles_file_columns_and_uses_resolved_filename(
    ctx: AppContext, make_schema, make_collection
):
    make_schema(
        "invoice",
        fields=[("invoice_number", "string"), ("scan", "file")],
    )
    ctx.schema_svc.update_field(
        "invoice", "scan", restrictions={"filename_template": "{invoice_number}.{ext}"}
    )
    make_collection("study")
    ctx.commit()
    record = ctx.record_svc.add(
        "study",
        "invoice",
        {"invoice_number": "INV-1", "scan": _file_ref("a" * 64, "upload.pdf")},
    )
    ctx.commit()
    ctx.view_svc.create("invoice", "with_scan", columns=["invoice_number", "scan"])
    ctx.commit()

    export = export_view(ctx, "invoice", "with_scan")

    # The cell says where the file is in the folder or zip: the record's name,
    # then the file's resolved name -- the same path the Files menu gives it.
    assert export.rows == [{"invoice_number": "INV-1", "scan": "INV-1/INV-1.pdf"}]
    assert export.files is not None and len(export.files.items) == 1
    item = export.files.items[0]
    assert (item.path, item.sha256, item.record_id) == (
        "INV-1/INV-1.pdf",
        "a" * 64,
        str(record.id),
    )


def test_export_ignores_joined_file_columns_for_zip_bundling(
    ctx: AppContext, make_schema, make_collection
):
    make_schema("customer", fields=[("avatar", "file")])
    make_schema("invoice", fields=[("amount", "integer")])
    ctx.schema_svc.add_field(
        "invoice", "customer", "reference", restrictions={"schema": "customer"}
    )
    make_collection("study")
    ctx.commit()
    customer = ctx.record_svc.add(
        "study", "customer", {"avatar": _file_ref("b" * 64, "pic.png")}
    )
    ctx.record_svc.add("study", "invoice", {"amount": 10, "customer": str(customer.id)})
    ctx.commit()
    ctx.view_svc.create("invoice", "with_avatar", columns=["amount", "customer.avatar"])
    ctx.commit()

    export = export_view(ctx, "invoice", "with_avatar")

    assert export.files is None


# --- views over the record hierarchy ---


def test_view_filter_may_test_a_descendants_field(
    ctx: AppContext, make_schema, make_collection, make_record
):
    make_schema("encounter", fields=[("site", "string")])
    make_schema("selection", fields=[("selection_table", "string")], parent="encounter")
    make_collection("hb")
    e1 = make_record("hb", "encounter", {"site": "A"})
    e2 = make_record("hb", "encounter", {"site": "B"})
    make_record(
        "hb", "selection", {"selection_table": "t.txt"}, parent_record_id=str(e1.id)
    )
    make_record("hb", "selection", {}, parent_record_id=str(e2.id))

    view = ctx.view_svc.create(
        "encounter",
        "missing_table",
        columns=["site"],
        filter_tree={
            "schema": "selection",
            "field": "selection_table",
            "op": "is_null",
        },
    )
    ctx.commit()

    rows, total = ctx.view_svc.preview(
        "encounter", columns=view.columns, filter_tree=view.filter_tree
    )
    assert (rows, total) == ([{"site": "B"}], 1)
    exported = export_view(ctx, "encounter", "missing_table")
    assert exported.rows == [{"site": "B"}]


def test_view_columns_and_sort_may_use_inherited_fields(
    ctx: AppContext, make_schema, make_collection, make_record
):
    make_schema("encounter", fields=[("site", "string")])
    make_schema("recording", fields=[("rate", "integer")], parent="encounter")
    make_collection("hb")
    e1 = make_record("hb", "encounter", {"site": "B"})
    e2 = make_record("hb", "encounter", {"site": "A"})
    make_record("hb", "recording", {"rate": 1}, parent_record_id=str(e1.id))
    make_record("hb", "recording", {"rate": 2}, parent_record_id=str(e2.id))

    rows, _ = ctx.view_svc.preview(
        "recording",
        columns=["rate", "site"],
        sort=[{"field": "site", "direction": "asc"}],
    )
    assert rows == [{"rate": 2, "site": "A"}, {"rate": 1, "site": "B"}]


def test_view_rejects_a_condition_on_an_unrelated_schema(ctx: AppContext, make_schema):
    make_schema("a", fields=[("x", "string")])
    make_schema("b", fields=[("y", "string")])
    with pytest.raises(ValidationError, match="neither 'a' nor one of"):
        ctx.view_svc.create(
            "a", "v", filter_tree={"schema": "b", "field": "y", "op": "eq", "value": 1}
        )


# --- a view's saved files layout: the preset for how its files are exported ---


def _invoices_with_scans(ctx: AppContext, make_schema, make_collection, names):
    make_schema("invoice", fields=[("invoice_number", "string"), ("scan", "file")])
    make_collection("study")
    ctx.commit()
    for i, name in enumerate(names):
        ctx.record_svc.add(
            "study",
            "invoice",
            {"invoice_number": f"INV-{i}", "scan": _file_ref(f"{i}" * 64, name)},
        )
    ctx.commit()


def test_a_view_has_a_tree_layout_unless_told_otherwise(
    ctx: AppContext, make_schema, make_collection
) -> None:
    make_schema("trial", fields=[("subject", "string")])

    made = ctx.view_svc.create("trial", "all", columns=["subject"])
    flat = ctx.view_svc.create("trial", "flat_one", files_layout="flat")

    assert made.files_layout == "tree" and flat.files_layout == "flat"
    assert ctx.view_svc.get("trial", "flat_one").files_layout == "flat"


def test_a_layout_can_be_changed_and_is_checked(ctx: AppContext, make_schema) -> None:
    make_schema("trial", fields=[("subject", "string")])
    ctx.view_svc.create("trial", "all", columns=["subject"])

    updated = ctx.view_svc.update("trial", "all", files_layout="flat")
    untouched = ctx.view_svc.update("trial", "all", new_name="everything")

    assert updated.files_layout == "flat"
    assert untouched.files_layout == "flat"  # renaming leaves it alone
    with pytest.raises(ValidationError, match="layout"):
        ctx.view_svc.create("trial", "bad", files_layout="spiral")
    with pytest.raises(ValidationError, match="layout"):
        ctx.view_svc.update("trial", "everything", files_layout="spiral")


def test_the_layout_is_part_of_a_views_audit_entry(
    ctx: AppContext, make_schema
) -> None:
    make_schema("trial", fields=[("subject", "string")])
    view = ctx.view_svc.create("trial", "all", files_layout="flat")

    assert view.to_dict()["files_layout"] == "flat"
    assert ViewDTO.from_dict(view.to_dict()).files_layout == "flat"
    old = {k: v for k, v in view.to_dict().items() if k != "files_layout"}
    assert ViewDTO.from_dict(old).files_layout == "tree"  # an entry from before


def test_a_views_file_selection_is_its_query_its_file_columns_and_its_layout(
    ctx: AppContext, make_schema, make_collection
) -> None:
    _invoices_with_scans(ctx, make_schema, make_collection, ["a.pdf"])
    ctx.view_svc.create(
        "invoice",
        "tables",
        columns=["invoice_number", "scan"],
        filter_tree={"field": "invoice_number", "op": "eq", "value": "INV-0"},
        files_layout="flat",
    )
    ctx.view_svc.create("invoice", "no_files", columns=["invoice_number"])

    selection = ctx.view_svc.file_selection("invoice", "tables")

    assert selection is not None
    assert selection.fields == ["scan"] and selection.layout == "flat"
    assert selection.query.schema == "invoice" and selection.query.filter_tree
    assert ctx.view_svc.file_selection("invoice", "no_files") is None


def test_a_flat_view_puts_every_file_in_one_folder_and_the_cells_say_so(
    ctx: AppContext, make_schema, make_collection
) -> None:
    _invoices_with_scans(ctx, make_schema, make_collection, ["a.pdf", "b.pdf"])
    ctx.view_svc.create(
        "invoice", "flat", columns=["invoice_number", "scan"], files_layout="flat"
    )
    ctx.view_svc.create("invoice", "tree", columns=["invoice_number", "scan"])

    flat = export_view(ctx, "invoice", "flat")
    tree = export_view(ctx, "invoice", "tree")

    assert sorted(r["scan"] for r in flat.rows) == ["a.pdf", "b.pdf"]
    assert sorted(i.path for i in flat.files.items) == ["a.pdf", "b.pdf"]
    assert sorted(r["scan"] for r in tree.rows) == ["INV-0/a.pdf", "INV-1/b.pdf"]


def test_flat_names_that_clash_are_told_apart_in_the_cells_too(
    ctx: AppContext, make_schema, make_collection
) -> None:
    _invoices_with_scans(ctx, make_schema, make_collection, ["same.pdf", "same.pdf"])
    ctx.view_svc.create(
        "invoice", "flat", columns=["invoice_number", "scan"], files_layout="flat"
    )

    export = export_view(ctx, "invoice", "flat")

    # Two different files called same.pdf in one folder: each is named for the
    # record that owns it.
    cells = sorted(r["scan"] for r in export.rows)
    assert cells == ["INV-0 - same.pdf", "INV-1 - same.pdf"]
    assert sorted(i.path for i in export.files.items) == cells


def test_the_same_file_on_two_records_is_one_file_but_both_cells_point_at_it(
    ctx: AppContext, make_schema, make_collection
) -> None:
    make_schema("invoice", fields=[("invoice_number", "string"), ("scan", "file")])
    make_collection("study")
    ctx.commit()
    for n in ("INV-1", "INV-2"):
        ctx.record_svc.add(
            "study",
            "invoice",
            {"invoice_number": n, "scan": _file_ref("c" * 64, "shared.pdf")},
        )
    ctx.commit()
    ctx.view_svc.create(
        "invoice", "flat", columns=["invoice_number", "scan"], files_layout="flat"
    )

    export = export_view(ctx, "invoice", "flat")

    assert [r["scan"] for r in export.rows] == ["shared.pdf", "shared.pdf"]
    assert len(export.files.items) == 1 and export.files.duplicates_dropped == 1


def test_a_file_list_cell_holds_every_path(
    ctx: AppContext, make_schema, make_collection
) -> None:
    make_schema("batch", fields=[("label", "string"), ("scans", "file_list")])
    make_collection("study")
    ctx.commit()
    ctx.record_svc.add(
        "study",
        "batch",
        {
            "label": "B1",
            "scans": [_file_ref("1" * 64, "x.pdf"), _file_ref("2" * 64, "y.pdf")],
        },
    )
    ctx.commit()
    ctx.view_svc.create("batch", "all", columns=["label", "scans"])

    (row,) = export_view(ctx, "batch", "all").rows

    assert row["scans"] == ["B1/x.pdf", "B1/y.pdf"]


def test_a_view_export_does_not_look_files_up_record_by_record(
    ctx: AppContext, make_schema, make_collection
) -> None:
    import hashlib

    from sqlalchemy import event

    make_schema("invoice", fields=[("invoice_number", "string"), ("scan", "file")])
    make_collection("study")
    ctx.view_svc.create("invoice", "all", columns=["invoice_number", "scan"])
    ctx.commit()

    def add(start: int, count: int) -> None:
        for i in range(start, start + count):
            sha = hashlib.sha256(str(i).encode()).hexdigest()
            ctx.record_svc.add(
                "study",
                "invoice",
                {"invoice_number": f"INV-{i}", "scan": _file_ref(sha, f"{i}.pdf")},
            )
        ctx.commit()

    def statements() -> int:
        seen: list[str] = []
        engine = ctx._session.get_bind()

        def count(conn, cursor, statement, *a):
            seen.append(statement)

        event.listen(engine, "before_cursor_execute", count)
        try:
            export_view(ctx, "invoice", "all")
        finally:
            event.remove(engine, "before_cursor_execute", count)
        return len(seen)

    add(0, 3)
    few = statements()
    add(3, 27)
    many = statements()

    assert many == few  # not a lookup per record, per file or per ancestor


# --- layouts on views ---


def _hierarchy(ctx: AppContext, make_schema) -> None:
    make_schema("encounter", fields=[("site", "string")])
    make_schema("recording", fields=[("rate", "integer")], parent="encounter")
    make_schema(
        "selection",
        fields=[("sname", "string"), ("contour", "file"), ("extras", "file_list")],
        parent="recording",
    )


def test_a_view_can_have_the_grouped_layout(ctx: AppContext, make_schema) -> None:
    _hierarchy(ctx, make_schema)

    made = ctx.view_svc.create(
        "selection", "g", columns=["contour"], files_layout="grouped"
    )

    assert ctx.view_svc.get("selection", "g").files_layout == "grouped"
    assert made.files_layout == "grouped"
