# Undo a mistake

**Goal:** put back a value someone overwrote, or bring back something deleted.
Every change is recorded, and deletes are reversible until you choose to purge.

## Put back an edit

1. Open the record and go to its **History** tab.

    ![A book's History: Status changed from On loan to Lost](../assets/screens/undo/01-history.png)

2. Click the change, then **Revert…**.
3. civex shows each field as it is and as it would become. Click **Revert**.

![Revert: Status goes back from Lost to On loan](../assets/screens/undo/02-revert.png)

A field that was edited again since that change is left alone unless you say
otherwise. The revert is itself a change, so it can be reverted too.

??? note "From the command line"

    ```bash
    civex history record 2d69dc46
    ```

    ```text
    Entry     When              Action  Changes
    077ba5fe  2026-10-09 12:09  update  Status: On loan → Lost
    6d774cad  2026-10-09 12:07  create  Title: (none) → The Left Hand of Darkness
    ```

    ```bash
    civex history revert 077ba5fe
    civex history revert 077ba5fe --field status      # only some fields
    civex history revert 077ba5fe --force             # even fields edited since
    ```

## Undo a bulk edit

An edit made to many records at once (**Edit…** on a list of records) is one
line in **Activity**. Click **Undo** on that line and every record it changed
gets its old values back, as one new change that can itself be undone. It says
first how many records go back, which were edited again since (left as they
are unless you tick the box to overwrite them), and which can't go back and
why, such as a record deleted since.

??? note "From the command line"

    ```bash
    civex history undo-edit --last          # the most recent bulk edit
    civex history undo-edit --last --force  # even fields edited since
    ```

## Bring back something deleted

1. Click **Activity** in the menu on the left.
2. Click **Deleted**: the list shows only what is deleted now.
3. Click **Restore** on the row, or **Restore all N…** for everything listed.
   civex says what comes back before it does it.

![Activity, showing what is deleted, with Restore](../assets/screens/undo/03-activity-deleted.png)

A record comes back with everything that was deleted with it. A bulk delete is
one row ("Deleted 71 records"): **Restore** brings all of it back, or open it
and tick only the records you want.

??? note "From the command line"

    ```bash
    civex trash list
    civex record restore bfcdc007
    civex record restore bfcdc007 --only-this      # leave its children deleted
    civex record restore bfcdc007 --with-parents   # also bring back deleted records above it
    ```

## Bring back a field, schema or collection

These are in **Activity → Deleted** too, restored the same way.

??? note "From the command line"

    ```bash
    civex schema restore book
    civex collection restore books
    civex trash list --kind field                  # find the field's id
    civex schema restore-field book <field-id>     # values come back too
    ```

Restoring a schema or collection brings back the records deleted *with* it, not
ones you had deleted separately before.

## When a restore is refused

| Message says | Why | Do |
|---|---|---|
| its collection / schema / parent is deleted | It would come back somewhere it can't be seen | Restore that first (the app offers it) |
| another record has these values | A [uniqueness rule](../guides/schemas-and-fields.md#keeping-records-unique) would break | Change or delete the other record |
| a field with this name exists | A new field took the deleted one's name | Rename or delete the new field |

## How long you have

Deleted items stay restorable until they are purged. Nothing is purged by
itself. A clean-up you run purges what was deleted more than
30 days ago (you can change that), and only if that is switched on in
**Settings → Retention** (`civex retention show` on the command line).

Purging (**Delete permanently…** on a deleted thing, or `civex record purge <id>`) can't be undone and
removes the record's history too, leaving only a note that it existed.

## See also

- [Deleting & restoring data](../guides/deleting-and-restoring.md): cascades,
  partial restores and retention in detail.
