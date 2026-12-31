"""The library: workflows and plugins shared through the authority.

Nothing arrives anywhere by itself: a publish lands as text in the authority's
database, and a file is written into a project only when a person there
installs it. The authority checks what it is sent without running it, and
takes it only from devices its admin allowed, plugins only if it takes code.

Every version is kept. A workflow is pinned to the plugin versions it was
published with, and nothing that would break a workflow here is installed
unless the person says so.
"""

from __future__ import annotations

import pytest

from civex.db.models import LibraryItem
from civex.domain.exceptions import NotAllowedError, ValidationError
from civex.domain.library import (
    ABSENT,
    DIFFERENT,
    OLDER,
    SAME,
    WORKFLOW,
    LibraryItemDTO,
)
from civex.workflows.definition import (
    parse_workflow,
    set_enabled_text,
    strip_enabled_text,
)

from civex.testing.peers import connect, device

_BUILTIN_ONLY = """\
format: 2
name: tidy-sites
description: Reads the site
triggers:
  record_created:
    schema: encounter
steps:
  - id: read
    run: echo
"""


@pytest.fixture()
def pair(project, authority):
    laptop = device(project, authority, "laptop")
    connect(laptop)
    phone = device(project, authority, "phone")
    connect(phone)
    return laptop, phone


def _allow(authority, name: str, mode: str | None = None) -> None:
    authority.device_keys.allow_publish(name, True)
    if mode:
        authority.sync_svc.set_library(mode)
    authority.commit()


def _project_files(ctx, folder: str) -> list[str]:
    root = ctx.sync_svc._config.civex_dir / folder
    return sorted(p.name for p in root.iterdir()) if root.exists() else []


def test_a_device_publishes_only_once_the_admin_allows_it(authority, pair):
    laptop, _ = pair
    laptop.workflow_svc.save("tidy-sites", _BUILTIN_ONLY)

    with pytest.raises(NotAllowedError, match="may not publish"):
        laptop.library_svc.publish(WORKFLOW, "tidy-sites")
    assert authority.library_svc.listing() == []

    _allow(authority, "laptop")
    [item] = laptop.library_svc.publish(WORKFLOW, "tidy-sites").items
    assert (item.kind, item.name, item.published_by) == (
        WORKFLOW,
        "tidy-sites",
        "laptop",
    )
    assert item.triggers == ["record_created on encounter"]

    authority.device_keys.allow_publish("laptop", False)
    authority.commit()
    with pytest.raises(NotAllowedError):
        laptop.library_svc.unpublish(WORKFLOW, "tidy-sites")


def test_a_published_workflow_is_installed_by_a_person_on_another_device(
    authority, pair
):
    laptop, phone = pair
    _allow(authority, "laptop")
    laptop.workflow_svc.save("tidy-sites", _BUILTIN_ONLY)
    laptop.library_svc.publish(WORKFLOW, "tidy-sites")

    # Nothing arrived anywhere by itself.
    assert _project_files(authority, "workflows") == []
    assert _project_files(phone, "workflows") == []
    [listed] = phone.library_svc.browse()
    assert listed.here == ABSENT and listed.content is None

    plan = phone.library_svc.plan_install(WORKFLOW, "tidy-sites")
    assert not plan.blocked
    assert plan.warnings[0] == (
        "tidy-sites runs by itself: record_created on encounter."
    )
    assert "only if you trust" in plan.warnings[1] and len(plan.warnings) == 2

    phone.library_svc.install(WORKFLOW, "tidy-sites")
    assert _project_files(phone, "workflows") == ["tidy-sites.yaml"]
    assert phone.workflow_svc.find_by_name("tidy-sites") is not None
    [listed] = phone.library_svc.browse()
    assert (listed.here, listed.local_version) == (SAME, 1)


def test_the_authority_installs_from_its_own_library_like_a_device(authority, pair):
    laptop, _ = pair
    authority.sync_svc.set_serving(True)
    _allow(authority, "laptop")
    laptop.workflow_svc.save("tidy-sites", _BUILTIN_ONLY)
    laptop.library_svc.publish(WORKFLOW, "tidy-sites")

    assert [i.here for i in authority.library_svc.browse()] == [ABSENT]
    authority.library_svc.install(WORKFLOW, "tidy-sites")
    assert _project_files(authority, "workflows") == ["tidy-sites.yaml"]

    # And it publishes as itself, whatever devices may send.
    authority.sync_svc.set_library("off")
    authority.workflow_svc.save(
        "its-own", _BUILTIN_ONLY.replace("tidy-sites", "its-own")
    )
    [own] = authority.library_svc.publish(WORKFLOW, "its-own").items
    assert own.version == 1


def test_a_file_changed_here_is_never_overwritten_unless_asked(authority, pair):
    laptop, phone = pair
    _allow(authority, "laptop")
    laptop.workflow_svc.save("tidy-sites", _BUILTIN_ONLY)
    laptop.library_svc.publish(WORKFLOW, "tidy-sites")
    mine = _BUILTIN_ONLY.replace("Reads the site", "My own")
    phone.workflow_svc.save("tidy-sites", mine)

    [listed] = phone.library_svc.browse()
    assert (listed.here, listed.local_version) == (DIFFERENT, None)
    with pytest.raises(ValidationError, match="changed here"):
        phone.library_svc.install(WORKFLOW, "tidy-sites")
    assert phone.workflow_svc.get("tidy-sites")[2] == mine

    phone.library_svc.install(WORKFLOW, "tidy-sites", replace=True)
    assert strip_enabled_text(phone.workflow_svc.get("tidy-sites")[2]) == _BUILTIN_ONLY


def test_every_version_is_kept_and_an_older_one_installs(authority, pair):
    laptop, phone = pair
    _allow(authority, "laptop")
    laptop.workflow_svc.save("tidy-sites", _BUILTIN_ONLY)
    laptop.library_svc.publish(WORKFLOW, "tidy-sites")
    [again] = laptop.library_svc.publish(WORKFLOW, "tidy-sites").items
    assert again.version == 1  # the same text is the same version

    newer_text = _BUILTIN_ONLY.replace("Reads the site", "Reads it better")
    laptop.workflow_svc.save("tidy-sites", newer_text)
    [newer] = laptop.library_svc.publish(WORKFLOW, "tidy-sites").items
    assert newer.version == 2
    assert [h["version"] for h in newer.history] == [2, 1]

    phone.library_svc.install(WORKFLOW, "tidy-sites", version=1)
    [listed] = phone.library_svc.browse()
    assert (listed.version, listed.here, listed.local_version) == (2, OLDER, 1)
    phone.library_svc.install(WORKFLOW, "tidy-sites")  # the update: no replace needed
    assert strip_enabled_text(phone.workflow_svc.get("tidy-sites")[2]) == newer_text

    # Republishing an old text is that old version, not a new one.
    laptop.workflow_svc.save("tidy-sites", _BUILTIN_ONLY)
    assert laptop.library_svc.publish(WORKFLOW, "tidy-sites").items[0].version == 1

    laptop.library_svc.unpublish(WORKFLOW, "tidy-sites", version=1)
    assert [h["version"] for h in authority.library_svc.listing()[0].history] == [2]


def test_text_damaged_on_the_way_is_not_installed(authority, pair):
    laptop, phone = pair
    _allow(authority, "laptop")
    laptop.workflow_svc.save("tidy-sites", _BUILTIN_ONLY)
    laptop.library_svc.publish(WORKFLOW, "tidy-sites")
    row = authority._session.query(LibraryItem).one()
    row.content = row.content.replace("run: echo", "run: ls")
    authority.commit()

    with pytest.raises(ValidationError, match="damaged"):
        phone.library_svc.install(WORKFLOW, "tidy-sites")
    assert _project_files(phone, "workflows") == []


@pytest.mark.parametrize(
    "kind,name,content,problem",
    [
        ("plugin", "a_plugin", "x = 1\n", "is not something the library holds"),
        (WORKFLOW, "not-yaml", "steps: [", "not a workflow"),
        (
            WORKFLOW,
            "alias-bomb",
            "a: &a [x, x]\nb: &b [*a, *a]\nname: n\nsteps: []\n",
            "aliases",
        ),
        (WORKFLOW, "too-big", "#" * (256 * 1024 + 1), "the most is"),
    ],
)
def test_the_authority_checks_what_it_is_sent_without_running_it(
    authority, kind, name, content, problem
):
    from civex.domain.library import LibraryItemDTO
    from civex.domain.sync import Principal

    sender = authority.sync_repo.add_device("laptop", "0" * 36, "k" * 43)
    authority.device_keys.allow_publish("laptop", True)
    authority.sync_svc.set_library("all")
    who = Principal(sender.name, sender.id, sender.device_id)
    item = LibraryItemDTO.of(kind, name, content)

    with pytest.raises(ValidationError, match=problem):
        authority.library_svc.accept(who, [item])
    assert authority.library_svc.listing() == []


def test_a_project_that_shares_with_nobody_has_no_library(project):
    alone = project("alone")
    assert not alone.library_svc.sharing()
    with pytest.raises(ValidationError, match="no library"):
        alone.library_svc.browse()


_LOOKS_UP = """\
format: 2
name: looks-up
triggers:
  record_created: {schema: encounter}
steps:
  - id: s
    run: "true"
"""


def test_an_installed_workflow_is_off_and_still_compares_as_the_same(authority, pair):
    laptop, phone = pair
    _allow(authority, "laptop")
    laptop.workflow_svc.save("tidy-sites", _BUILTIN_ONLY)
    laptop.library_svc.publish(WORKFLOW, "tidy-sites")

    phone.library_svc.install(WORKFLOW, "tidy-sites")

    assert phone.workflow_svc.find_by_name("tidy-sites").enabled is False
    [listed] = phone.library_svc.browse()
    assert listed.here == SAME
    # Turning it on is the person's choice here, and isn't a change to the text.
    phone.workflow_svc.set_enabled("tidy-sites", True)
    [listed] = phone.library_svc.browse()
    assert listed.here == SAME


@pytest.mark.parametrize("version", [None, 1])
def test_a_workflow_is_installed_off_however_its_text_says_on(authority, pair, version):
    _, phone = pair
    text = _BUILTIN_ONLY + '"enabled": true\n'
    authority.library_svc.accept(
        None, [LibraryItemDTO.of(WORKFLOW, "tidy-sites", text)]
    )
    authority.commit()
    phone.library_svc.install(WORKFLOW, "tidy-sites", version, force=version == 1)
    assert phone.workflow_svc.find_by_name("tidy-sites").enabled is False


def test_a_host_reads_a_workflow_as_on_or_off_as_it_was_switched(authority):
    """Its own row says which, however the text says it."""
    text = _BUILTIN_ONLY + '"enabled": true\n'
    library = authority.library_svc
    library.accept(None, [LibraryItemDTO.of(WORKFLOW, "tidy-sites", text)])
    for on in (False, True, False):
        library.set_on("tidy-sites", on, None)
        read = parse_workflow(library.running_text("tidy-sites")[0])
        assert read.enabled is on


def test_an_install_never_takes_the_name_of_another_workflow_here(authority, pair):
    """Runs find a workflow by its `name:` too."""
    _, phone = pair
    phone.workflow_svc.save("mine", _BUILTIN_ONLY)
    authority.library_svc.accept(
        None, [LibraryItemDTO.of(WORKFLOW, "a-first", _BUILTIN_ONLY)]
    )
    authority.commit()
    with pytest.raises(ValidationError, match="'mine' already has that name"):
        phone.library_svc.install(WORKFLOW, "a-first", replace=True, force=True)
    assert [p.stem for p, _ in phone.workflow_svc.list_defs()] == ["mine"]


def test_a_workflow_kept_with_its_enabled_line_is_the_same_once_installed(
    authority, pair
):
    """A host keeps each version with its own `enabled:` line (switched on there,
    or stored off as a device published it). Whether it is on is each place's own:
    a fresh install matches the version it came from, not "changed here"."""
    _, phone = pair
    on = set_enabled_text(_BUILTIN_ONLY, True)
    authority.library_svc.accept(None, [LibraryItemDTO.of(WORKFLOW, "tidy-sites", on)])
    # Switched off there: a new version that differs only in that line.
    off = set_enabled_text(_BUILTIN_ONLY, False)
    authority.library_svc.accept(
        None, [LibraryItemDTO.of(WORKFLOW, "tidy-sites", off)], latest=True
    )
    authority.commit()

    phone.library_svc.install(WORKFLOW, "tidy-sites")
    [listed] = phone.library_svc.browse()
    assert (listed.version, listed.here, listed.local_version) == (2, SAME, 2)
    assert phone.library_svc.show(WORKFLOW, "tidy-sites", 1).here == SAME
    assert phone.library_svc.show(WORKFLOW, "tidy-sites", 2).here == SAME

    # On here or not, it is still the shared one, and installing again is not
    # blocked as if it had been changed here.
    phone.workflow_svc.set_enabled("tidy-sites", True)
    [listed] = phone.library_svc.browse()
    assert listed.here == SAME
    plan = phone.library_svc.plan_install(WORKFLOW, "tidy-sites", 1)
    assert not plan.blocked and not any("goes back" in w for w in plan.warnings)

    # A real edit here still shows.
    phone.workflow_svc.save(
        "tidy-sites", _BUILTIN_ONLY.replace("Reads the site", "Reads it")
    )
    [listed] = phone.library_svc.browse()
    assert listed.here == DIFFERENT
