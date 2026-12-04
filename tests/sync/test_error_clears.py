"""A sync error is the latest word only until the next success (or leaving the
server it came from): a stale one is never shown as current."""

from __future__ import annotations


def test_a_later_sync_clears_the_error(pair):
    laptop, _, _ = pair
    laptop.sync_repo.record_outcome("The server dropped the connection")
    laptop.commit()
    assert laptop.sync_svc.status().last_error

    laptop.sync_svc.sync()

    status = laptop.sync_svc.status()
    assert status.last_error is None and status.last_error_at is None
    assert laptop.sync_svc.identity(ask=False).last_error is None


def test_an_error_older_than_the_last_success_is_not_shown(pair):
    laptop, _, _ = pair
    laptop.sync_repo.record_outcome("old trouble")
    laptop.commit()
    # A success that no path recorded cleanly: the stored error is older.
    row = laptop.sync_repo._meta_row()
    row.last_synced_at = row.last_error_at.replace(year=row.last_error_at.year + 1)
    laptop.commit()

    assert laptop.sync_svc.status().last_error is None


def test_leaving_a_server_leaves_its_error_behind(pair):
    laptop, _, _ = pair
    laptop.sync_repo.record_outcome("Could not reach the server")
    laptop.commit()
    assert laptop.sync_svc.status().last_error

    laptop.sync_svc.disconnect()

    assert laptop.sync_svc.status().last_error is None
    assert laptop.sync_repo.meta().last_error is None
