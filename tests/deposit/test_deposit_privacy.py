"""A deposit carries schemas and data only: no history, no people but the
authors the person typed, nothing secret; the files go loose when they fit and
how the data was processed is opt in, reviewed and scanned."""

from __future__ import annotations

import getpass
import io
import zipfile

import pytest

from civex.domain import deposit as rules
from civex.domain.exceptions import ValidationError
from civex.services.deposit_zenodo import ZenodoTarget

from .fake_zenodo import TOKEN, FakeZenodo

ACTOR = "carol-the-actor-9137"
NOTE = "NOTE-BODY-never-leaves-4471"
SECRET_NAME = "LAB_PASSWORD_NAME"
IMAGE = "registry.internal.example/lab-image:7"
CRED = "hunter2-LITERAL-secret"

WORKFLOW = f"""
name: clean-up
description: Tidy the cores.
needs:
  resources: {{cpu: 2}}
setup:
  hub:
    image: {IMAGE}
    commands: ["pip install internal-tool"]
permissions:
  secrets: [{SECRET_NAME}]
steps:
  - id: tidy
    name: Tidy
    run: python tidy.py --records "$CIVEX_RECORDS"
"""


@pytest.fixture()
def named(monkeypatch):
    monkeypatch.setattr(getpass, "getuser", lambda: ACTOR)


@pytest.fixture()
def study(named, ctx):
    ctx.schema_svc.create("site")
    ctx.schema_svc.add_field("site", "name", "string")
    ctx.schema_svc.add_field("site", "photo", "file")
    ctx.collection_svc.create("north")
    first = None
    for i, data in enumerate((b"photo one", b"photo two")):
        f = ctx.file_svc.store_bytes(data, f"p{i}.jpg")
        r = ctx.record_svc.add("north", "site", {"name": f"S{i}", "photo": f.to_dict()})
        first = first or r
    ctx.commit()
    # History: edits, a note.
    ctx.record_svc.update(str(first.id), {"name": "S0-edited"})
    ctx.note_svc.add(str(first.id), NOTE)
    ctx.commit()
    ctx.release_svc.update_project_citation(
        {
            "creators": [
                {"given": "Ada", "family": "Lovelace", "orcid": "0000-0002-1825-0097"}
            ],
            "licence": {"spdx_id": "CC-BY-4.0"},
        }
    )
    ctx.release_svc.create("v1", "Lake cores", description="Cores.")
    ctx.commit()
    return ctx


@pytest.fixture()
def fake():
    with FakeZenodo() as f:
        yield f


def _target(fake):
    return ZenodoTarget(TOKEN, fake.url, sleep=lambda s: None)


def _everything(fake) -> dict[str, bytes]:
    """Every file of the package, and every member of every zip in it."""
    out: dict[str, bytes] = {}

    def put(key: str, data: bytes) -> None:
        out[key] = data
        if key.endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for n in z.namelist():
                    put(f"{key}!{n}", z.read(n))

    (rec,) = fake.records.values()
    for key, f in rec["files"].items():
        put(key, f["data"])
    return out


def _forbidden(ctx) -> list[str]:
    seen = {ACTOR, NOTE, SECRET_NAME, IMAGE, CRED, str(ctx.release_svc.get("v1").id)}
    for e in ctx.history_svc.page(limit=100):
        seen.add(e.actor)
        if getattr(e, "device_id", None):
            seen.add(str(e.device_id))
    return [s for s in seen if s]


def test_nothing_of_the_history_people_or_secrets_is_in_the_package(study, fake):
    study.deposit_svc.workflow_texts = lambda: {"clean.yaml": WORKFLOW}
    study.deposit_svc.deposit("v1", _target(fake), processing=True)
    parts = _everything(fake)
    assert ACTOR in {
        e.actor for e in study.history_svc.page(limit=100)
    }  # it was recorded
    assert "processing.md" in parts
    assert any(k.endswith("bundle.civex.zip!records.jsonl") for k in parts)
    for needle in _forbidden(study):
        for name, data in parts.items():
            assert needle.encode() not in data, (needle, name)
    # ... and not the keys that carry them.
    named = [k for k in parts if k.endswith("release.json")]
    assert len(named) == 3  # the release's (and its preview copy), its Civex copy's
    for name in named:
        for key in ("created_by", "withdrawn_by", "yanked_by", "feed_seq", "bundle_"):
            assert key.encode() not in parts[name], (key, name)


def test_the_copy_of_the_records_is_an_allowlist_of_a_bundle(study):
    with study.release_svc.open_bundle("v1") as (_, f):
        src = zipfile.ZipFile(f)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as dst:
            # A bundle from elsewhere with things that must not travel.
            src2 = io.BytesIO()
            with zipfile.ZipFile(src2, "w") as z:
                for n in src.namelist():
                    z.writestr(n, src.read(n))
                z.writestr("audit.jsonl", b'{"actor": "x"}')
                z.writestr("workflows/a.yaml", b"name: a")
                z.writestr("steps/a/run.sh", b"curl https://lab:hunter2@db.example/x")
                z.writestr(
                    "release.json",
                    b'{"name": "v1", "title": "t", "created_by": "mallory", "citation": {"creators": [{"type": "person", "family": "A", "email": "a@x"}], "secret": 1}}',
                )
            left = rules.public_copy(zipfile.ZipFile(src2), dst)
    # What describes the data travels, its workflows too; history and a
    # script that holds a password do not.
    assert {"audit.jsonl", "steps/a/run.sh"} <= set(left)
    assert "workflows/a.yaml" not in left
    out = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
    assert out.read("workflows/a.yaml") == b"name: a"
    assert "mallory" not in out.read("release.json").decode()
    assert b"a@x" not in out.read("release.json")
    assert b"secret" not in out.read("release.json")
    assert "records.jsonl" in out.namelist() and "audit.jsonl" not in out.namelist()


def test_a_release_json_names_no_one(study):
    with study.release_svc.open_bundle("v1") as (_, f):
        text = zipfile.ZipFile(f).read("release.json").decode()
    assert ACTOR not in text and "created_by" not in text


def test_files_go_loose_when_the_package_fits_and_zipped_when_it_does_not(study, fake):
    # Loose only when no format needs the files' folders (a bag, a Data
    # Package): the Civex copy and DataCite alone.
    study.release_svc.correct("v1", views=["civex", "datacite"])
    study.commit()
    plan = study.deposit_svc.plan("v1", _target(fake))
    assert plan.loose_files and not any(
        f.key.startswith("files") and f.key.endswith(".zip") for f in plan.files
    )
    assert "files-index.csv" in {f.key for f in plan.files}
    t = _target(fake)
    import dataclasses

    t.limits = dataclasses.replace(t.limits, max_files=7)
    plan = study.deposit_svc.plan("v1", t)
    assert not plan.loose_files and "files.zip" in {f.key for f in plan.files}


def test_processing_is_off_unless_asked_and_holds_the_steps_only(study, fake):
    study.deposit_svc.workflow_texts = lambda: {"clean.yaml": WORKFLOW}
    assert study.deposit_svc.plan("v1", _target(fake)).processing is None
    plan = study.deposit_svc.plan("v1", _target(fake), processing=True)
    assert plan.problems == [] and "python tidy.py" in plan.processing
    for left_out in (SECRET_NAME, IMAGE, "pip install", "cpu"):
        assert left_out not in plan.processing


@pytest.mark.parametrize(
    "command",
    [
        "curl -u " + "admin" + ":" + CRED + " https://x.example",
        f"curl https://admin:{CRED}@db.example/x",
        f"export API_KEY={CRED}",
        f"tool --password {CRED}",
        "tool --token ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3",
        "echo Zk9sQ2xhcmtTZWNyZXQ4ZjJhMWM5ZDdiNA7x3Kq",
    ],
)
def test_a_step_that_looks_like_it_holds_a_secret_refuses_the_deposit(
    study, fake, command
):
    wf = WORKFLOW.replace('python tidy.py --records "$CIVEX_RECORDS"', command)
    study.deposit_svc.workflow_texts = lambda: {"clean.yaml": wf}
    plan = study.deposit_svc.plan("v1", _target(fake), processing=True)
    assert any("Step 'Tidy' of 'clean-up'" in p for p in plan.problems)
    with pytest.raises(ValidationError):
        study.deposit_svc.deposit("v1", _target(fake), processing=True)
    assert not fake.records


def test_an_ordinary_command_passes_the_scan():
    for ok in (
        'python tidy.py --records "$CIVEX_RECORDS" --out results/clean_summary.csv',
        "Rscript analysis.R --max-tokens 1000 --token-file $TOKEN_FILE",
        "echo password=$PASSWORD",
    ):
        assert rules.secret_finding(ok) is None, ok


@pytest.mark.parametrize(
    "text",
    [
        "PGPASSWORD=hunter2 psql -h db",
        "export DB_PW=s3cretpw",
        "MAPBOX_KEY: " + "pk.eyJ1IjoiYWJjIn0" + ".xyz",
        'api = "' + "9f86d081884c7d65" + "9a2feaa0c55ad015" + '"',
        "token_value=" + '"123e4567-e89b-12d3-' + 'a456-426614174000"',
    ],
)
def test_a_value_beside_a_secret_name_is_found(text):
    assert rules.secret_finding(text), text


@pytest.mark.parametrize(
    "text",
    [
        "image: python@sha256:" + "ab12" * 16,
        'PGPASSWORD="${PGPASSWORD}"',
        "secrets: [LAB_PASSWORD_NAME]",
        "cache_key: true",
        "passes: 3",
        "git checkout 9fceb02d0ae598e95dc970b74767f19372d61af8",
    ],
)
def test_names_references_and_hashes_are_not_secrets(text):
    assert rules.secret_finding(text) is None, text
