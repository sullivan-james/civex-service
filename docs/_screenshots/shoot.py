"""Screenshots for the user guides.

Starts a civex server on a free port in 8130-8139 with a throwaway project,
drives the app in headless Chromium and writes PNGs to
``docs/assets/screens/<guide>/NN-name.png`` (1280x800, light theme).

Guides: see ``GUIDES`` at the bottom (first-project, find-and-edit, connect, around, import, undo, settings, automate). Run them with ``make docs-screens``
(or ``make docs-screens GUIDES=first-project``).
It needs ``frontend/dist`` (``make frontend-build``) and Playwright's Chromium
(``uv run --with playwright==1.63.0 playwright install chromium``). Where
Chromium is missing system libraries, point ``CIVEX_SHOTS_LIBS`` at a folder
that holds them (it is added to ``LD_LIBRARY_PATH``).

Each run wipes and re-creates the project under ``~/.cache/civex-docs-shots``,
so it can be run again at any time. Record ids and dates differ from run to
run, so PNGs change a little each time; the steps do not.

The example is a small library: books, authors and loans.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zlib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from playwright.sync_api import Locator, Page, sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeout

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "docs" / "assets" / "screens"
WORK = Path.home() / ".cache" / "civex-docs-shots"
PORTS = range(8130, 8140)
VIEWPORT = {"width": 1280, "height": 800}


# --- server ------------------------------------------------------------------


def free_port() -> int:
    for port in PORTS:
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise SystemExit("No free port in 8130-8139.")


def civex_bin() -> str:
    exe = Path(sys.executable).with_name("civex")
    return str(exe) if exe.exists() else "civex"


@contextlib.contextmanager
def project_server(name: str) -> Iterator[str]:
    """A new project in WORK/<name>, served on a free port; stopped on exit."""
    root = WORK / name
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    # History shows who made each change: a made-up name, not the real login.
    env = {**os.environ, "LOGNAME": "sam", "USER": "sam", "USERNAME": "sam"}
    subprocess.run(
        [civex_bin(), "init", "--sqlite"],
        cwd=root,
        env=env,
        check=True,
        capture_output=True,
    )
    port = free_port()
    log = (WORK / f"{name}.log").open("w")
    proc = subprocess.Popen(
        [civex_bin(), "serve", "--port", str(port), "--log-level", "WARNING"],
        cwd=root,
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(120):
            if proc.poll() is not None:
                raise SystemExit(f"civex serve exited; see {log.name}")
            with contextlib.suppress(OSError):
                urllib.request.urlopen(f"{url}/health", timeout=1)
                break
            time.sleep(0.5)
        else:
            raise SystemExit(f"civex serve did not start; see {log.name}")
        yield url
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()


# --- API seeding ---------------------------------------------------------------


class Api:
    def __init__(self, base: str) -> None:
        self.base = base + "/api"

    def call(self, method: str, path: str, body: Any = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            raise SystemExit(f"{method} {path}: {e.code} {e.read().decode()}") from e
        return json.loads(raw) if raw else None

    def upload(self, filename: str, content: bytes) -> Any:
        boundary = "civexdocsshots"
        body = (
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
                f'filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n'
            ).encode()
            + content
            + f"\r\n--{boundary}--\r\n".encode()
        )
        req = urllib.request.Request(
            self.base + "/files",
            data=body,
            method="POST",
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())


def png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """A plain one-colour PNG (a stand-in book cover), made without Pillow."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            len(data).to_bytes(4, "big")
            + kind
            + data
            + zlib.crc32(kind + data).to_bytes(4, "big")
        )

    row = b"\x00" + bytes(rgb) * width
    raw = zlib.compress(row * height)
    head = (
        width.to_bytes(4, "big") + height.to_bytes(4, "big") + b"\x08\x02\x00\x00\x00"
    )
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", head)
        + chunk(b"IDAT", raw)
        + chunk(b"IEND", b"")
    )


AUTHORS = [
    ("Ursula K. Le Guin", "United States"),
    ("Chinua Achebe", "Nigeria"),
    ("Tove Jansson", "Finland"),
    ("Kazuo Ishiguro", "United Kingdom"),
]

# title, author index, category, acquired, status, note
BOOKS = [
    ("A Wizard of Earthsea", 0, "Fiction", "2024-03-02", "On shelf", ""),
    ("The Left Hand of Darkness", 0, "Fiction", "2024-03-02", "On loan", ""),
    (
        "The Dispossessed",
        0,
        "Fiction",
        "2025-01-15",
        "On shelf",
        "Second copy on order",
    ),
    ("Things Fall Apart", 1, "Fiction", "2023-11-20", "On shelf", ""),
    ("There Was a Country", 1, "History", "2025-06-08", "On loan", ""),
    ("The Summer Book", 2, "Fiction", "2024-07-30", "Repair", "Spine is loose"),
    ("Moominsummer Madness", 2, "Children", "2022-05-14", "On shelf", ""),
    ("The Remains of the Day", 3, "Fiction", "2023-02-01", "On shelf", ""),
    ("Never Let Me Go", 3, "Fiction", "2025-09-12", "On loan", ""),
    ("Klara and the Sun", 3, "Fiction", "2025-10-03", "On shelf", "Donated"),
]

CATEGORIES = ["Fiction", "History", "Children", "Reference"]
STATUSES = ["On shelf", "On loan", "Repair", "Lost"]


def seed_library(api: Api) -> dict[str, str]:
    """Authors and books, through the API. Returns book title -> record id."""
    api.call(
        "POST",
        "/collections",
        {"name": "authors", "description": "Writers", "scope": "global"},
    )
    api.call(
        "POST",
        "/collections",
        {"name": "books", "description": "Books in the library"},
    )
    api.call(
        "POST",
        "/schemas",
        {
            "name": "author",
            "label": "Author",
            "fields": [
                {"name": "name", "label": "Name", "type": "string", "required": True},
                {"name": "country", "label": "Country", "type": "string"},
            ],
        },
    )
    api.call(
        "POST",
        "/schemas",
        {
            "name": "book",
            "label": "Book",
            "fields": [
                {"name": "title", "label": "Title", "type": "string", "required": True},
                {
                    "name": "author",
                    "label": "Author",
                    "type": "reference",
                    "restrictions": {"schema": "author"},
                },
                {
                    "name": "category",
                    "label": "Category",
                    "type": "string",
                    "restrictions": {"choices": CATEGORIES},
                },
                {"name": "acquired", "label": "Date acquired", "type": "date"},
                {
                    "name": "status",
                    "label": "Status",
                    "type": "string",
                    "restrictions": {"choices": STATUSES},
                },
                {"name": "note", "label": "Note", "type": "longtext"},
                {"name": "cover", "label": "Cover", "type": "file"},
            ],
        },
    )
    author_ids = [
        api.call(
            "POST",
            "/collections/authors/records",
            {"schema_name": "author", "data": {"name": n, "country": c}},
        )["id"]
        for n, c in AUTHORS
    ]
    colours = [(196, 84, 60), (60, 110, 160), (90, 140, 90), (200, 160, 60)]
    ids = {}
    for i, (title, a, cat, acq, status, note) in enumerate(BOOKS):
        data: dict[str, Any] = {
            "title": title,
            "author": author_ids[a],
            "category": cat,
            "acquired": acq,
            "status": status,
        }
        if note:
            data["note"] = note
        if i % 3 == 0:
            name = title.lower().replace(" ", "-") + ".png"
            data["cover"] = api.upload(name, png(300, 450, colours[i % len(colours)]))
        rec = api.call(
            "POST", "/collections/books/records", {"schema_name": "book", "data": data}
        )
        ids[title] = rec["id"]
    return ids


# --- browser helpers -------------------------------------------------------------


class Shots:
    """Numbered screenshots for one guide."""

    def __init__(self, page: Page, guide: str) -> None:
        self.page = page
        self.dir = OUT / guide
        shutil.rmtree(self.dir, ignore_errors=True)
        self.dir.mkdir(parents=True)
        self.n = 0

    def settle(self) -> None:
        page = self.page
        # The page keeps one connection open for live updates, so it may never be idle.
        with contextlib.suppress(PlaywrightTimeout):
            page.wait_for_load_state("networkidle", timeout=1500)
        # Toasts cover the bottom right; tooltips open on focus.
        # A click outside an open dialog would start closing it.
        modal_open = page.locator("[role=dialog][aria-modal=true]").count() > 0
        dismiss = page.get_by_role("button", name="Dismiss notification")
        for _ in range(5):  # a late toast can arrive after the first pass
            if modal_open or dismiss.count() == 0:
                break
            for btn in dismiss.all():
                with contextlib.suppress(Exception):
                    btn.click(timeout=500)
            page.wait_for_timeout(300)
        page.evaluate("document.activeElement && document.activeElement.blur()")
        page.mouse.move(0, VIEWPORT["height"] - 1)
        # Dialogs fade and zoom in; wait until nothing is still moving.
        page.wait_for_function(
            "document.getAnimations().every(a => a.playState !== 'running')"
        )
        page.wait_for_timeout(300)

    def __call__(
        self,
        name: str,
        target: Locator | list[Locator] | None = None,
        pad: int = 16,
        full: bool = False,
        settle: bool = True,
    ) -> None:
        if settle:
            self.settle()
        self.n += 1
        path = self.dir / f"{self.n:02d}-{name}.png"
        if target is None:
            self.page.screenshot(path=path, full_page=full)
            return
        boxes = [
            t.bounding_box() for t in (target if isinstance(target, list) else [target])
        ]
        assert all(boxes), f"{name}: target not visible"
        left = min(b["x"] for b in boxes)
        top = min(b["y"] for b in boxes)
        right = max(b["x"] + b["width"] for b in boxes)
        bottom = max(b["y"] + b["height"] for b in boxes)
        box = {"x": left, "y": top, "width": right - left, "height": bottom - top}
        x = max(box["x"] - pad, 0)
        y = max(box["y"] - pad, 0)
        clip = {
            "x": x,
            "y": y,
            "width": min(box["width"] + 2 * pad, VIEWPORT["width"] - x),
            "height": min(box["height"] + 2 * pad, VIEWPORT["height"] - y),
        }
        self.page.screenshot(path=path, clip=clip)


def main_area(page: Page) -> Locator:
    return page.locator("main")


def dialog(page: Page) -> Locator:
    return page.locator("dialog[open]").last


# --- guides ------------------------------------------------------------------------


def start_screen(page: Page, shot: Shots) -> None:
    """The desktop app's start screen, with its window API stubbed out."""
    sys.path.insert(0, str(REPO / "src"))
    from civex.desktop.tray import _WELCOME_HTML

    stub = """
      window.pywebview = { api: {
        get_recent: async () => [{name: 'old-reading-list', path: 'Documents/old-reading-list'}],
        open_project: async () => null, create_project: async () => null,
        open_recent: async () => null, remove_recent: async () => null } };
      window.addEventListener('DOMContentLoaded',
        () => window.dispatchEvent(new Event('pywebviewready')));
    """
    page.add_init_script(stub)
    page.set_content(_WELCOME_HTML)
    page.wait_for_timeout(300)
    shot("start-screen", settle=False)


def guide_first_project(page: Page, base: str) -> None:
    shot = Shots(page, "first-project")
    start_screen(page, shot)

    page.goto(base + "/")
    # Heading and the three cards; the line below them mentions connecting elsewhere.
    main = page.locator("main")
    cards = main.locator("ol").filter(has_text="Start a collection").first
    shot("home", [main.get_by_text("Get started", exact=True), cards], pad=24)

    # A collection
    page.goto(base + "/collections")
    page.get_by_role("button", name="New collection").first.click()
    page.get_by_label("Name").fill("books")
    page.get_by_label("Description").fill("Books in the library")
    shot("new-collection", dialog(page).locator("> div").first, pad=0)
    dialog(page).get_by_role("button", name="Create collection").click()
    page.get_by_text('Collection "books" created').wait_for()
    # The list does not show a project's first collection until it is
    # loaded again (a known app bug), so load it again.
    page.reload()
    page.get_by_role("cell", name="books", exact=True).first.wait_for()
    page.get_by_role("cell", name="books", exact=True).first.click()
    page.get_by_text("Nothing here yet").wait_for()
    shot("empty-collection")

    # A schema: the form every book fills in
    page.get_by_text("New schema").first.click()
    page.get_by_label("Name").first.fill("Book")
    page.get_by_label("Description").fill("One book on the shelves")
    shot("new-schema")
    dialog(page).get_by_role("button", name="Create schema").click()
    row = page.get_by_role("row").filter(has_text="Book")
    row.wait_for()
    row.get_by_role("link").first.click()
    page.get_by_text("What kind of field?").wait_for()
    shot("field-types")

    def add_field(
        kind: str, label: str, fill: Callable[[], None] | None = None
    ) -> None:
        if page.get_by_text("What kind of field?").count() == 0:
            page.get_by_role("button", name="Add field").first.click()
        page.get_by_role("button", name=kind).first.click()
        page.get_by_label("Name").first.fill(label)
        if fill:
            fill()

    add_field("Text Free text.", "Title", lambda: page.get_by_label("Required").check())
    shot("title-field")
    page.get_by_role("button", name="Add field").last.click()
    page.get_by_text("1 field", exact=True).wait_for()

    add_field("Date A day", "Date acquired")
    page.get_by_role("button", name="Add field").last.click()
    page.get_by_text("2 fields", exact=True).wait_for()
    add_field("File An image", "Cover")
    page.get_by_role("button", name="Add field").last.click()
    page.get_by_text("3 fields", exact=True).wait_for()
    shot("fields")

    # A record
    page.goto(base + "/collections")
    page.get_by_role("cell", name="books", exact=True).first.click()
    page.get_by_text("Add them from the New menu").wait_for()
    shot("collection-ready")
    page.get_by_role("button", name="New").first.click()
    page.get_by_role("menuitem").first.wait_for()
    shot("new-menu", settle=False)
    page.get_by_role("menuitem").filter(has_text="Book").first.click()
    page.get_by_role("button", name="Add book").wait_for()
    shot("new-record-empty")

    def fill(nth: int, value: str) -> None:
        # Values are edited in place: click the dash, type, press Enter.
        page.locator('main [title="Click to edit"]').nth(nth).click()
        page.locator("main :focus").fill(value)
        page.keyboard.press("Enter")

    fill(0, "A Wizard of Earthsea")
    fill(1, "2024-03-02")
    cover = WORK / "a-wizard-of-earthsea.png"
    cover.write_bytes(png(300, 450, (196, 84, 60)))
    # "Add file" opens the computer's file picker, which is its own window.
    page.locator("main input[type=file]").first.set_input_files(str(cover))
    page.get_by_text("a-wizard-of-earthsea.png").first.wait_for()
    shot("new-record-filled")
    page.get_by_role("button", name="Add book").click()
    page.wait_for_url("**/records/**")
    shot("record")


def guide_find_and_edit(page: Page, base: str) -> None:
    shot = Shots(page, "find-and-edit")
    seed_library(Api(base))
    page.goto(base + "/collections/books")
    page.get_by_text("The Left Hand of Darkness").first.wait_for()
    shot("books")
    search = page.get_by_placeholder("Search book…")
    search.fill("dark")
    page.get_by_text("The Dispossessed").first.wait_for(state="hidden")
    shot("search")
    search.fill("")
    page.get_by_text("The Dispossessed").first.wait_for()
    page.get_by_role("button", name="Filter").click()
    main = page.locator("main")
    main.locator("select").filter(has_text="Select field").select_option(label="Status")
    value = main.get_by_placeholder("Value")
    if value.count():
        value.fill("On loan")
    else:  # a field with set choices offers them in a list
        main.locator("select").nth(2).select_option(label="On loan")
    page.get_by_text("The Dispossessed").first.wait_for(state="hidden")
    page.get_by_role("button", name="Done").click()
    shot("filter")

    page.get_by_role("link", name="The Left Hand of Darkness").first.click()
    page.wait_for_url("**/records/**")
    shot("record")
    status = main.locator('[title="Click to edit"]').filter(has_text="On loan")
    status.click()
    page.wait_for_timeout(300)
    shot("edit-status", settle=False)
    focused = page.locator("main :focus")
    if focused.evaluate("e => e.tagName") == "SELECT":
        focused.select_option(label="On shelf")
    else:
        focused.fill("On shelf")
    page.keyboard.press("Enter")
    main.get_by_text("On shelf").first.wait_for()
    shot("saved")
    main.get_by_role("tab", name="History").click()
    page.wait_for_timeout(500)
    shot("history")


def guide_connect(page: Page, base: str) -> None:
    """Connecting an empty project to one on a server (up to the approval)."""
    shot = Shots(page, "connect")
    page.goto(base + "/")
    link = page.get_by_role("link", name="connect to a server")
    link.wait_for()
    shot("home-link", link.locator("xpath=ancestor::p[1]"), pad=24)
    link.click()
    address = page.get_by_label("Server address")
    address.wait_for()
    shot("connect-empty")
    address.fill("https://data.example.org/library/books")
    page.get_by_test_id("plan").wait_for()
    shot("connect-plan")
    page.goto(base + "/settings/sync")
    page.get_by_text("Authority").first.wait_for()
    shot("settings-sync")


def guide_around(page: Page, base: str) -> None:
    """Find your way around: home, a collection, Jump to, the Project menu."""
    shot = Shots(page, "around")
    seed_library(Api(base))
    page.goto(base + "/")
    page.locator("main").get_by_text("Recent activity").wait_for()
    shot("home")
    page.goto(base + "/collections/books")
    page.get_by_text("The Left Hand of Darkness").first.wait_for()
    shot("collection")
    page.get_by_role("button", name="Jump to").click()
    page.get_by_placeholder("Jump to a collection", exact=False).fill("earth")
    page.get_by_role("dialog").get_by_text("A Wizard of Earthsea").first.wait_for()
    shot("jump-to", settle=False)
    page.keyboard.press("Escape")


NEW_BOOKS_CSV = """Title,Category,Date acquired,Status
Kindred,Fiction,2023-02-11,On shelf
The Overstory,Fiction,2023-05-02,On loan
Braiding Sweetgrass,Reference,2023-06-19,On shelf
Piranesi,Fiction,autumn 2023,On shelf
"""


def guide_import(page: Page, base: str) -> None:
    """Import a spreadsheet of new books into the books collection."""
    shot = Shots(page, "import")
    seed_library(Api(base))
    csv = WORK / "new-books.csv"
    csv.write_text(NEW_BOOKS_CSV)
    page.goto(base + "/collections/books/import")
    page.get_by_text("Drop a spreadsheet here").wait_for()
    shot("choose-file")
    page.get_by_label("Spreadsheet file").set_input_files(str(csv))
    page.get_by_role("button", name="Check").wait_for()
    page.get_by_label("Put the rows in").select_option(label="Book")
    page.wait_for_timeout(500)
    shot("columns")
    page.get_by_role("button", name="Check").click()
    page.get_by_role("button", name="Import 3 rows").wait_for()
    shot("check")
    page.get_by_role("button", name="Import 3 rows").click()
    page.get_by_role("heading", name="Done").wait_for(timeout=30_000)
    shot("done")


def guide_undo(page: Page, base: str) -> None:
    """Put back an overwritten value; bring back a deleted book."""
    shot = Shots(page, "undo")
    api = Api(base)
    ids = seed_library(api)
    book = ids["The Left Hand of Darkness"]
    data = api.call("GET", f"/records/{book}")["data"]
    api.call("PATCH", f"/records/{book}", {"data": {**data, "status": "Lost"}})
    api.call("DELETE", f"/records/{ids['Things Fall Apart']}")

    page.goto(base + f"/records/{book}")
    main = page.locator("main")
    main.get_by_role("tab", name="History").click()
    page.wait_for_timeout(500)
    shot("history")
    main.get_by_text("Record updated").first.click()
    page.get_by_role("button", name="Revert…").click()
    page.wait_for_timeout(500)
    shot("revert", settle=False)
    page.keyboard.press("Escape")

    page.goto(base + "/activity")
    page.get_by_role("button", name="Deleted").click()
    page.get_by_text("Things Fall Apart").first.wait_for()
    shot("activity-deleted")


SETTINGS_SECTIONS = ["appearance", "storage", "retention", "updates"]


def guide_settings(page: Page, base: str) -> None:
    """One picture per settings section that people use most."""
    shot = Shots(page, "settings")
    seed_library(Api(base))
    for section in SETTINGS_SECTIONS:
        page.goto(base + f"/settings/{section}")
        page.locator("main h1, main h2").first.wait_for()
        page.wait_for_timeout(800)
        shot(section)


LOANS = Path(__file__).parent / "loans"


def guide_automate(page: Page, base: str) -> None:
    """The library's loan workflows: saved, run, and their run pages."""
    shot = Shots(page, "automate")
    api = Api(base)
    ids = seed_library(api)
    for name, label, kind in [
        ("isbn", "ISBN", "string"),
        ("publisher", "Publisher", "string"),
        ("year", "Year", "string"),
        ("thumbnail", "Thumbnail", "file"),
    ]:
        api.call(
            "POST", "/schemas/book/fields", {"name": name, "label": label, "type": kind}
        )
    api.call(
        "POST",
        "/schemas",
        {
            "name": "loan",
            "label": "Loan",
            "fields": [
                {
                    "name": "book",
                    "label": "Book",
                    "type": "reference",
                    "required": True,
                    "restrictions": {"schema": "book"},
                },
                {"name": "borrower", "label": "Borrower", "type": "string"},
                {"name": "due", "label": "Due", "type": "date"},
                {"name": "returned", "label": "Returned", "type": "date"},
            ],
        },
    )
    weekly = LOANS / "overdue-report-weekly.yaml"
    for wf in sorted(LOANS.glob("*.yaml")):
        if wf != weekly:
            # Each step's script goes in its workflow's folder before the workflow.
            for script in re.findall(r"run: python3 (\S+)", wf.read_text()):
                api.call(
                    "PUT",
                    f"/workflows/scripts/steps/{wf.stem}/{script}",
                    {"content": (LOANS / "scripts" / script).read_text()},
                )
            api.call("PUT", f"/workflows/{wf.stem}", {"content": wf.read_text()})

    today = datetime.date.today()
    loans = []
    for title, borrower, due, returned in [
        (
            "The Left Hand of Darkness",
            "Ana Ruiz",
            today - datetime.timedelta(days=12),
            None,
        ),
        ("Things Fall Apart", "Tom Becker", today + datetime.timedelta(days=9), None),
        ("Never Let Me Go", "Mei Lin", None, today - datetime.timedelta(days=2)),
    ]:
        data = {"book": ids[title], "borrower": borrower}
        if due:
            data["due"] = due.isoformat()
        if returned:
            data["returned"] = returned.isoformat()
        rec = api.call(
            "POST", "/collections/books/records", {"schema_name": "loan", "data": data}
        )
        loans.append(rec["id"])
    api.call("POST", "/workflows/overdue-report/run-many", {"record_ids": loans})
    book = ids["Things Fall Apart"]
    data = api.call("GET", f"/records/{book}")["data"]
    cover = api.upload("things-fall-apart.png", png(300, 450, (150, 90, 40)))
    api.call(
        "PATCH",
        f"/records/{book}",
        {"data": {**data, "isbn": "9780385474542", "cover": cover}},
    )

    page.goto(base + "/runs")
    page.get_by_text("overdue-report").first.wait_for()
    page.get_by_text("Workflows are running").wait_for(state="hidden", timeout=180000)
    page.reload()
    page.get_by_text("overdue-report").first.wait_for()
    shot("runs")
    runs = page.locator("main a[href^='/runs/']")

    page.goto(base + "/runs?q=overdue-report")
    runs.first.click()
    page.get_by_text("Steps").first.wait_for()
    page.wait_for_timeout(1000)
    shot("report-run")

    page.goto(base + "/runs")
    page.locator("tr", has_text="overdue since").locator(
        "a[href^='/runs/']"
    ).first.click()
    page.get_by_text("Steps").first.wait_for()
    page.wait_for_timeout(1000)
    shot("check-run")

    page.goto(base + "/workflows")
    page.get_by_text("overdue-report").first.wait_for()
    shot("workflows")

    page.goto(base + "/workflows/check-loan")
    page.wait_for_timeout(2000)
    shot("editor")

    # Try it on a loan: the Test pane shows what a run would do, nothing saved.
    page.get_by_role("button", name="Sample record").click()
    page.get_by_role("menuitem", name="Choose…").click()
    page.get_by_placeholder("Search loan…").fill("Mei")
    page.locator("main").get_by_text("Mei Lin").first.click()
    page.get_by_role("button", name="Test", exact=True).wait_for()
    page.get_by_role("button", name="Test", exact=True).click()
    page.get_by_text("returned it, but it has no due date").last.wait_for(timeout=60000)
    page.wait_for_timeout(1000)
    shot("test")
    # Saved last, only to show it is a valid workflow; a device leaves it alone.
    api.call("PUT", f"/workflows/{weekly.stem}", {"content": weekly.read_text()})


GUIDES: dict[str, Callable[[Page, str], None]] = {
    "first-project": guide_first_project,
    "find-and-edit": guide_find_and_edit,
    "connect": guide_connect,
    "around": guide_around,
    "import": guide_import,
    "undo": guide_undo,
    "settings": guide_settings,
    "automate": guide_automate,
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("guides", nargs="*", help=", ".join(GUIDES))
    parser.add_argument("--headed", action="store_true")
    args = parser.parse_args()
    unknown = set(args.guides) - set(GUIDES)
    if unknown:
        parser.error(f"unknown guide: {', '.join(sorted(unknown))}")
    args.guides = args.guides or list(GUIDES)
    if not (REPO / "frontend" / "dist" / "index.html").exists():
        raise SystemExit("frontend/dist is missing: run `make frontend-build` first.")
    libs = os.environ.get("CIVEX_SHOTS_LIBS")
    if libs:
        os.environ["LD_LIBRARY_PATH"] = (
            libs + ":" + os.environ.get("LD_LIBRARY_PATH", "")
        )
    WORK.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("TMPDIR", str(WORK / "tmp"))
    Path(os.environ["TMPDIR"]).mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=not args.headed)
        except Exception as e:  # noqa: BLE001 - explain the usual cause
            raise SystemExit(
                f"Chromium did not start ({str(e).splitlines()[0]}).\n"
                "Install it with `uv run --with playwright==1.63.0 playwright install "
                "chromium`; if a system library is missing, set CIVEX_SHOTS_LIBS to "
                "a folder that has it."
            ) from e
        try:
            for name in args.guides:
                with project_server(name) as base:
                    ctx = browser.new_context(
                        viewport=VIEWPORT,  # type: ignore[arg-type]
                        device_scale_factor=1,
                        color_scheme="light",
                        reduced_motion="reduce",
                        timezone_id="UTC",
                        locale="en-GB",
                    )
                    page = ctx.new_page()
                    page.set_default_timeout(10_000)
                    try:
                        GUIDES[name](page, base)
                    except Exception:
                        page.screenshot(path=WORK / f"{name}-failed.png")
                        print(
                            f"{name}: failed at {page.url}; see {WORK}/{name}-failed.png"
                        )
                        raise
                    finally:
                        ctx.close()
                print(f"{name}: {len(list((OUT / name).glob('*.png')))} screenshots")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
