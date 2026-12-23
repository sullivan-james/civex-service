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
format: 2
name: clean-up
description: Tidy the cores.
needs:
  resources: {{cpu: 2}}
environment:
  image: {IMAGE}
  layers: ["pip install internal-tool"]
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
                z.writestr("workflows/a.yaml", b"format: 2\nname: a")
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
    assert out.read("workflows/a.yaml") == b"format: 2\nname: a"
    assert "mallory" not in out.read("release.json").decode()
    assert b"a@x" not in out.read("release.json")
    assert b"secret" not in out.read("release.json")
    assert "records.jsonl" in out.namelist() and "audit.jsonl" not in out.namelist()


def _bundle_with_code(extra: dict[str, bytes]) -> zipfile.ZipFile:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("workflows/a.yaml", b"format: 2\nname: a")
        z.writestr("steps/a/run.sh", b"line one\nPGPASSWORD=hunter2 psql\n")
        for name, data in extra.items():
            z.writestr(name, data)
    return zipfile.ZipFile(io.BytesIO(buf.getvalue()))


def test_a_flagged_file_goes_only_when_its_maker_says_it_holds_no_secret():
    big = b"x" * (rules.SCAN_BYTES + 1)
    src = _bundle_with_code({"steps/a/big.txt": big, "steps/a/tool.bin": b"\0\x01"})
    code = rules.code_listing(src)
    assert code is not None
    by = {f["name"]: f for f in code["files"]}
    # Why, and where: the line, never the text found.
    assert by["steps/a/run.sh"]["line"] == 2 and "hunter2" not in str(code)
    # Too big or not text: not read, not flagged, listed as not checked.
    for name in ("steps/a/big.txt", "steps/a/tool.bin"):
        assert by[name]["checked"] is False and by[name]["flag"] is None
    assert rules.left_out_code(code, None) == ["steps/a/run.sh"]
    yes = {"hash": code["hash"], "include": ["steps/a/run.sh"]}
    assert rules.left_out_code(code, yes) == []
    # A choice made on another listing counts for nothing.
    assert rules.left_out_code(code, {**yes, "hash": "other"}) == ["steps/a/run.sh"]
    for confirmed, kept in ((None, False), (yes, True)):
        dst = io.BytesIO()
        with zipfile.ZipFile(dst, "w") as z:
            rules.public_copy(src, z, True, code, confirmed)
        assert ("steps/a/run.sh" in zipfile.ZipFile(dst).namelist()) is kept


def test_what_leaves_comes_in_chunks_of_at_most_64_kib():
    records = b"".join(
        b'{"id": "%d", "data": {"v": "%s"}}\n' % (i, b"y" * 200) for i in range(20_000)
    )
    src = _bundle_with_code(
        {
            "records.jsonl": records,
            "records.hashes": b"z" * (3 << 20),
            "steps/a/data.csv": b"1,2\n" * (1 << 19),
        }
    )
    sizes = [len(c) for _, chunks in rules.public_members(src) for c in chunks]
    assert sum(sizes) > 6 << 20 and max(sizes) <= 64 * 1024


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
        "PGPASSWORD=hunter psql -h db",
        "export DB_PW=s3cretpw",
        "MAPBOX_KEY: " + "pk.eyJ1IjoiYWJjIn0" + ".xyz",
        'api_key = "' + "9f86d081884c7d65" + "9a2feaa0c55ad015" + '"',
        "token_value=" + '"123e4567-e89b-12d3-' + 'a456-426614174000"',
        'password = "' + "hunter22" + '"',
        "client_secret: " + "abcdefgh",
        'apiKey: "' + "abc123xyz" + '"',
        "AWS = " + "AKIA" + "ABCDEFGHIJKLMNOP",
        "sk-" + "abcdefghijklmnopqrstuvwx",
        '{"Authorization": "Bearer ' + 'abcdefg123"}',
        # Quoted and longer than a secret's word: written out.
        'password="' + 'supersecret"',
        'password="' + 'MySecret"',
        'os.environ["TOKEN"]="' + 'abcdef123456"',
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
        # Ordinary code: a word inside a longer name, a call, an index, a
        # type, an environment read, a key that is no secret's.
        "sorted(d, key=lambda r: r[0])",
        "def run(rows, key: Callable)",
        "primary_key: site_id",
        "keyword: temperature",
        "bypass_cache: always",
        "monkey=banana",
        'key = os.environ["KEY"]',
        "password = get_password()",
        "token_file: tokens.txt",
        "secret_name: lab_db",
        # A hash on its own (MD5, a UUID without dashes) is no key.
        'digest = "d41d8cd98f00b204e9800998ecf8427e"',
        "run_id: 123e4567e89b12d3a456426614174000",
        # A name given another name, and a sentence.
        "connect(user=user, password=password)",
        "self.token = token",
        "token = args.token",
        "api_key = config_key or env_key",
        "raise Refused('Not a session token: sign in again')",
        'COUNTS_KEY = "civex:counts"',
        "_PASS_ROWS = 20_000",
        'headers = {"Authorization": f"Bearer {self._token}"}',
        "Example: postgresql://user:pass@host:5432/db",
    ],
)
def test_names_references_and_hashes_are_not_secrets(text):
    assert rules.secret_finding(text) is None, text


@pytest.mark.parametrize(
    "line", ["x" * (1 << 20), "a=b " * (1 << 18), "password: abcd1 x " * (1 << 16)]
)
def test_a_long_line_takes_no_longer_than_its_length(line):
    """A pattern that backtracks takes minutes on these. (Time on the
    processor, and well over what it takes: a busy machine is no failure.)"""
    import time

    started = time.process_time()
    rules.secret_finding(line)
    assert time.process_time() - started < 5.0


def test_a_finding_names_its_line():
    found = rules.secret_finding(
        "steps:\n  - run: tidy\n" + "    PGPASSWORD=hunter2 psql\n"
    )
    assert found == rules.Finding(3, "a password, key or token written out")
