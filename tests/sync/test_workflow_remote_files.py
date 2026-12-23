"""A workflow on a device whose record's file is only on the server: a run
downloads it first and says so; a test stops before running and names it, so
the person chooses to download it (a test changes nothing without asking)."""

from __future__ import annotations

import pytest

from civex.domain.file_access import FileSelection
from civex.domain.query import RecordQuery
from civex.workflows import remote_files
from civex.workflows.trial import try_workflow
from civex.workflows.workflow_context import WorkflowContext


READS_SCAN = """
format: 2
name: read-scan
steps:
  - id: records
    uses: civex/records
    gives: {held: {slot: files}}
  - id: table
    uses: civex/table
    gets: {files: held}
"""

LEAVES_IT = """
format: 2
name: no-files
steps:
  - id: records
    uses: civex/records
  - id: title
    uses: civex/save
    config: {fields: {site: y}}
"""


def _with_file(laptop, record):
    laptop.schema_svc.add_field("encounter", "scan", "file")
    laptop.commit()
    ref = laptop.file_svc.store_bytes(b"a,b\n1,2\n", "scan.csv")
    laptop.record_svc.update(
        str(record.id), {"site": "x", "depth": 1.0, "scan": ref.to_dict()}
    )
    laptop.commit()
    laptop.sync_svc.sync()
    laptop.sync_svc.send_files()
    return ref


@pytest.fixture()
def phone_without_the_file(pair):
    laptop, phone, record = pair
    ref = _with_file(laptop, record)
    phone.sync_svc.sync()
    folder = phone.workflow_svc._dir
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "read-scan.yaml").write_text(READS_SCAN)
    (folder / "no-files.yaml").write_text(LEAVES_IT)
    phone.commit()
    assert not phone.file_svc.exists(ref.sha256)
    return phone, record, ref


class _Unclosable:
    def __init__(self, ctx) -> None:
        self._ctx = ctx

    def __getattr__(self, name):
        if name == "close":
            return lambda: None
        return getattr(self._ctx, name)


def test_a_run_downloads_the_file_it_needs_and_says_so(phone_without_the_file):
    from civex.server.background import run_pending_jobs

    phone, record, ref = phone_without_the_file
    asked: list[list[str]] = []
    real = phone.sync_svc.fetch_files

    def fetch_files(**kw):
        asked.append(list(kw.get("shas") or []))
        return real(**kw)

    phone.sync_svc.fetch_files = fetch_files
    job = phone.job_svc.enqueue_manual("read-scan", record)
    phone.commit()

    run_pending_jobs(lambda: _Unclosable(phone))

    done = phone.job_svc.get_job(job.id)
    assert done.status == "completed", (done.error, done.log)
    assert asked == [[ref.sha256]]
    assert phone.file_svc.retrieve(ref.sha256) == b"a,b\n1,2\n"
    assert "Downloading scan.csv from the server" in (done.log or "")


def test_a_run_whose_steps_take_no_file_downloads_nothing(phone_without_the_file):
    """Reading records names their files; only a step that gets them needs them."""
    phone, record, ref = phone_without_the_file

    def refuse(**kw):
        raise AssertionError("nothing needs a file")

    phone.sync_svc.fetch_files = refuse
    result = try_workflow(
        phone, phone.job_svc.find_workflow("no-files"), str(record.id)
    )
    assert result.ok, result.error


def test_a_test_stops_and_names_the_file_instead_of_downloading(
    phone_without_the_file,
):
    phone, record, ref = phone_without_the_file

    def refuse(**kw):
        raise AssertionError("a test must not download")

    phone.sync_svc.fetch_files = refuse
    wf = phone.job_svc.find_workflow("read-scan")

    result = try_workflow(phone, wf, str(record.id))

    assert not result.ok
    assert result.steps[-1]["step_id"] == "table"
    assert result.error["kind"] == "files_not_here"
    assert result.error["message"] == "scan.csv isn't on this computer."
    assert [(f["sha256"], f["filename"]) for f in result.files_not_here] == [
        (ref.sha256, "scan.csv")
    ]
    assert not phone.file_svc.exists(ref.sha256)


def test_once_the_person_downloads_it_the_test_runs(phone_without_the_file):
    phone, record, ref = phone_without_the_file
    selection = FileSelection(query=RecordQuery(ids=[str(record.id)]))
    items = phone.file_access_svc.chosen(selection, "server", None, [ref.sha256], None)
    got = phone.file_access_svc.download(items)
    phone.commit()
    assert got["fetched"] == 1

    result = try_workflow(
        phone, phone.job_svc.find_workflow("read-scan"), str(record.id)
    )

    assert result.ok, result.error
    assert result.files_not_here == []


def test_a_host_has_nothing_to_download_from(authority):
    wf_ctx = WorkflowContext(record=None, dataset=None, _app_ctx=authority)
    away = {"sha256": "0" * 64, "path": "files/x", "size": 1}
    remote_files.bring(wf_ctx, [away])  # nothing asked, nothing raised
    assert wf_ctx.files_not_here == []
