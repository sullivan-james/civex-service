# Docs audit: UI first, command line second

Status: plan, 2026-12-01. Not published (excluded in `mkdocs.yml`).

The goal is docs that someone who has never used a terminal can follow. The app
comes first, with a screenshot for every step that changes the screen. The
command line is the backup, in a collapsed box at the end of a page, and in
the reference. The same site is bundled into a host and served there at
`/help` (see [Serving the docs on a host](#serving-the-docs-on-a-host)).

The pilot on this branch rewrites two pages this way and adds the screenshot
tool:

- [Your first project](../getting-started/first-project.md): a project, a
  collection, a schema with three fields, a book with a cover photo. 13
  screenshots.
- [Find and edit records](../guides/find-and-edit-records.md): search, filter,
  open, edit in place, History. 7 screenshots.
- `docs/_screenshots/shoot.py` (`make docs-screens`): see
  [Screenshots](#screenshots).

## Top findings

1. **The start of the docs is command-line only.** Install leads with
   `uv tool install` "(recommended)" and puts the desktop app second; Your
   first project was `civex demo` / `civex init` / `civex serve`. A new user
   meets a terminal before they see the app. (Fixed for Your first project in
   this pilot; Install still to do.)
2. **Most task pages are command-line first.** Of the 25 hand-written pages
   for users, 12 lead with commands, YAML or code, 9 are mixed, and only 4 are
   UI first (table below; the operator pages and generated reference aside). The how-tos
   that matter most to a newcomer (import, sync, undo, back up, get files out)
   are commands with the UI as an aside.
3. **Connecting a computer to a server is documented the old way.** The app's
   Connect page takes the address, opens the server's approval page and carries
   on by itself; you approve your own computer. The docs lead with invites,
   Tailscale and an admin running `civex sync device approve`
   (`how-to/set-up-sync.md`, `guides/sync.md`), and no page mentions the
   Connect page. The CLI's own messages also say an admin approves
   (`cli/sync.py`).
4. **Names out of step with the app.** A schema is called "schema", "record
   type" and "kind of record". "Plugins" in the nav are "Step types" in the app.
   Volume / store / "Drives" name one thing. "Apply changes" is still the step's
   name on main (`reference/plugins/apply.md`, `workflows.md`, `steps.md`);
   its rename to "Save to record" is not merged yet, so the docs should change
   with that merge, not before. Bundle vs the app's "Copy to another
   project…". `file_list`, `reference`, YAML keys appear in prose meant for
   users.
5. **Pages describe screens that no longer exist.** `guides/automation.md`
   names run page tabs (Summary, Steps, Records touched) where the page has
   Steps and Problems sections. `guides/server-and-web-ui.md`'s sidebar table
   lacks Releases, Analytics, Health, Terminal and several Settings pages.
   Trash is now Settings → Retention.
6. **Whole areas of the app have no page:** Home / Get started, the desktop
   start screen, Connect, the Import page, Activity, Health, Terminal, Ask AI,
   the visual workflow builder, Sync review, the record page tabs, Settings
   (Database, Members & access, Map, Advanced, Devices).
7. **Hosted users have no guide at all.** civex-hub's `docs/` is operator and
   developer material; its README's "Connecting" section is curl. Signing up,
   repositories, people and access, organisations, releases, connecting a
   computer: none are written for the person using them.
8. **"Hub" leaks into civex's text.** In docs (`how-to/cite-data.md`,
   `guides/releases.md`, `guides/hosting.md`, `_prose/plugins/files.md`), in CLI
   help (`civex release --help`: "Releases are published on a civex hub"; this
   reaches the generated CLI reference), and in the app (Home "connect to a
   hub", Connect "Hub address", "Not on the hub yet" in the file views,
   CommandPalette, SyncSection). civex should say "a server" / "a host"
   throughout; the host can name itself.

## Every page, classified

UI first = the steps are clicks; mixed = both, commands usually leading;
CLI first = commands, the UI absent or a footnote.

| Page | Now | Main problems | Plan |
|---|---|---|---|
| `index.md` | mixed | Opens on features, not "what do I do first". | Start here landing: three cards (Install, Your first project, Join a project on a server). |
| `getting-started/install.md` | CLI first | `uv tool install` recommended, desktop second. | Desktop installer first with screenshots per OS; CLI install in the box. |
| `getting-started/first-project.md` | CLI only | — | **Done in pilot.** |
| `getting-started/concepts.md` | UI first | Good. "record type" and "kind" beside "schema". | Keep; one word: schema. |
| `getting-started/tour.md` | mixed | Uses the scientific demo data; CLI start. | Replace with a tour of the library sample, all screenshots. |
| `how-to/import-data.md` | mixed | Starts with the CLI; the Import page is barely shown. | Rewrite around Import spreadsheet (see workflow example 5). |
| `how-to/fill-fields-from-filenames.md` | mixed, CLI heavy | Patterns in prose. | Rewrite UI first (the "Fill from filename" button on the new record form). |
| `how-to/storage-drives.md` | CLI first | "volume", "store". Desktop only. | UI first (Settings → Drives); not in the host build. |
| `how-to/export-files.md` | CLI first | | UI first (Export menu on a collection/record, Exports page). |
| `how-to/set-up-sync.md` | CLI first | Old approval flow, Tailscale first. | Rewrite: Connect page → approve in the browser → done; invites second. |
| `how-to/undo-mistakes.md` | CLI first | | History tab → Undo; Settings → Retention for deleted items. |
| `how-to/back-up.md` | CLI only | | Desktop: copy the folder / export a copy; CLI box. Not in the host build. |
| `how-to/cite-data.md` | UI first | Says "civex hub". | Keep; say "the server". |
| `guides/schemas-and-fields.md` | CLI first | Every field kind shown as `add-field`. | UI first per field kind (the "What kind of field?" picker); CLI in the box; types table stays as reference. |
| `guides/collections-and-records.md` | mixed, CLI led | | Split: Collections (UI), Records (UI), the hierarchy (UI). |
| `guides/views.md` | UI first | Good. | Keep; link from Find and edit. |
| `guides/deleting-and-restoring.md` | CLI first | Trash renamed. | UI first (Settings → Retention). |
| `guides/releases.md` | UI first | "civex hub" throughout; host centred. | Move to Working together; "the server". |
| `guides/files.md` | mixed | "Not on the hub yet" wording. | UI first (Add file, Replace, Files view). |
| `guides/storage.md` | CLI / internals | | Administrators section. |
| `guides/exports.md` | mixed | | Merge with export-files how-to. |
| `guides/workflows.md` | YAML first, 775 lines | A reference written as a guide. | Split: Automating (UI, examples below) + Workflow file reference. |
| `guides/steps.md` | code only | "Apply changes". | Automating → "Write your own step" (stays code, with the terminal). |
| `guides/automation.md` | mixed | Run page tabs that don't exist. | Automating → "Read a run page", from screenshots. |
| `guides/server-and-web-ui.md` | mixed | Stale sidebar table. | Replace with "Find your way around" (one annotated screenshot); serving goes to Administrators. |
| `guides/hosting.md` | operator | Says "hub". | Administrators; "a host". |
| `guides/python.md`, `sync.md`, `postgresql.md`, `logging-and-telemetry.md` | operator / developer | `sync.md`: "enter the code" flow, admin approves. | Administrators / Developers. |
| `reference/http-api.md` | generated | 10 MB page. | Developers; left out of the host build. |
| `reference/cli/*` (21) | generated | Inherits "civex hub" from CLI help. | Command line section; fix the help text at source. |
| `reference/plugins/*` (6) | YAML first | Titled "Plugins"; "Apply changes". | "Step types"; each opens with what it does in the app. |

## Missing pages

In civex (each UI first, with screenshots):

- Find your way around (the sidebar, Jump to, the Project menu, Ask AI).
- The desktop start screen: create, open, recent projects.
- Import a spreadsheet (the Import page).
- Activity: what changed across the project.
- The record page: Fields, Notes, Linked from, Runs, History.
- Settings: Database, Members & access, Map, Advanced, Devices, Retention.
- Health, Terminal (for those who use them).
- Join a project on a server (Connect page, approve, what syncs).
- Review what sync brought in (Sync review).
- The visual workflow builder, Try, and the run page (see below).

For hosted users (see [where they live](#where-hosted-user-guides-live)):
sign up and sign in (verify, reset, two-factor), your profile and settings,
tokens; create, import or copy a repository; the repository page and its tabs;
people and access (add people, roles, "can see / edit / delete"); organisations
and teams; connect a computer; releases (publish, download, copy, cite); deleted
repositories; plans and limits as a user sees them.

## Proposed structure

1. **Start here**: Install (desktop first) · Your first project · Find your
   way around · Schemas, collections and records (concepts).
2. **Everyday tasks** (UI, screenshots): Find and edit records · Add and
   replace files · Import a spreadsheet · Saved filters · Export · Undo a
   mistake · Delete and restore · Activity and history · Charts and analytics.
3. **Working together** (a server): Join a project on a server · Review what
   sync brought in · People and access · Releases and citing · plus the host's
   own pages (below).
4. **Automating** (workflows): the examples below, Try a step, Read a run page,
   Write your own step.
5. **Command line** (the backup): an introduction that maps each everyday task
   to its command, then the generated CLI reference.
6. **For administrators**: Storage and drives, PostgreSQL, Back up, Serving
   civex, Logging, Python, the HTTP API.

Each page in 1–4: plain words, numbered steps, one screenshot per step that
changes the screen, a collapsed "From the command line" box at the end. No
internal terms (no workers, jobs, queues, schemas-of-the-database); a hosted
user never sees "drives".

## Workflow examples (Automating)

All on the library sample: **books** (title, author, category, ISBN, date
acquired, status, note, cover), **authors** (name, country; global, so books
link to them) and a third collection, **Loans** (book, borrower, due date,
returned). No domain science; every example is something a small library
wants.

| Example | What it shows |
|---|---|
| **Check on save**: title, author and a valid ISBN required. | A trigger on change; built-in steps only; problems per record, grouped by reason. |
| **Make a thumbnail from the cover photo** | A script step; a file in and a file out; saving the result back to the record ("Save to record" once merged, "Apply changes" until then). |
| **Fill details from the ISBN** (a web lookup) | A script step that calls out; some ISBNs fail, so the run finishes with problems; retrying only the failed ones. |
| **Weekly overdue loans report** | A schedule; a summary across many records; a CSV saved as a file. |
| **Import a spreadsheet of books** | The import: matching columns to fields, what happens to bad rows. |
| **Try a step on a few records before saving** | Try: see what would change, nothing saved. |
| **Read a run page** | Steps, problems, run again on the failed, run fresh. |

The screenshot tool seeds these through the API (as `seed_library` does for
books and authors today), so each page's pictures can be re-shot after a UI
change.

## Where hosted user guides live

**Recommendation: in the same site, written in civex-hub (`docs/user/`), merged
in when the host builds the site.**

- civex's pages stay generic and say "a server" / "the host": they describe
  what civex does with any host (connect, sync, releases, people and access as
  civex shows them). These are the Working together pages.
- Pages about the host's own screens (accounts, organisations, teams,
  repositories, plans, the repository page's tabs) are the host's, live in
  civex-hub `docs/user/`, and join the Working together section and the Start
  here section ("Sign up") of the same site. civex's docs never name the hub.
- civex-hub's existing `docs/` stays operator and developer material, under a
  separate heading, not in the user site.

Rejected: putting hosted guides in civex's docs behind "on a host" wording.
They would describe screens civex does not have and would drift from the
hub's UI; and civex must not describe the hub.

## Serving the docs on a host

Requirements: the host serves the docs at its own link, `https://<host>/help`
(`/docs` is already the host's API docs, and `help` is already a reserved name
in the hub's name space); the site works under that sub-path; screenshots ship
with it; nothing is fetched from another site at runtime; civex's pages read
correctly there.

What the site already does:

- `use_directory_urls: false` and Material's relative links: every page is
  `name.html` linked relatively, so it works under any prefix (and from
  `file://`).
- The `privacy` plugin downloads Google Fonts and the mermaid script at build
  time into `assets/external/`; no page refers to `fonts.googleapis`, a CDN or
  `unpkg` (but see `site_url` below).
- Screenshots are under `docs/assets/screens/` and copied into the site.
- **`site_url` must be blank in a host build.** With civex's `site_url` the
  privacy plugin writes an absolute
  `https://civexdata.github.io/civex-docs/assets/external/.../mermaid.min.js`
  into Material's script, so every page with a diagram fetches it from the
  public site; each page's canonical link points there too. Built with an
  `INHERIT`ing config that sets `site_url: ""`, the script path is relative.
- **`404.html` uses root paths** (`/civex-docs/assets/...` with civex's
  `site_url`, `/assets/...` without), so it breaks under `/help`. The host
  should answer a missing help page with its own 404, not serve this file.

Checked on this branch: built with `site_url: ""`, served under `/help/` and
loaded in Chromium (pages, search, a page with diagrams, a guide's screenshots):
no failed request, nothing fetched from another site.

Size: the whole site is 25 MB (5 MB gzipped); the HTTP API reference page is
10 MB of that, search 2 MB, screenshots 1.3 MB. A host flavour leaves out the
HTTP API page (the host has its own `/docs`) and the administrator section,
which is about running civex on one's own computer.

**Recommendation: the hub builds the site in its Docker image from the pinned
civex.** A build stage takes civex's `docs/` and `mkdocs.yml` at the pinned
version (the same pin as `CIVEX_VERSION`), adds the hub's `docs/user/` pages,
and builds with a small hub-owned config that `INHERIT`s civex's and changes
the nav (adds the hub pages, drops administrators and the HTTP API, sets
`site_url`). The result is copied into the image and served at `/help`.

Why not ship the built site inside the civex wheel, like the embed build?

- The hub's own guides could not join the nav or the search without
  rebuilding, so it would be two sites, which the user asked to avoid.
- It would add about 5 MB (compressed) to every civex wheel, for every
  desktop user, to serve a page they do not use. (Offline help in the desktop
  app is a separate decision; if wanted, it can be its own build.)

What the hub build needs from civex: the docs source at the pinned version.
Today the wheel does not carry `docs/`, so the stage clones the pinned tag (the
hub already pins civex by version or URL), or civex adds `docs/` to its sdist.
The CLI reference generator imports civex, which the stage has installed.

For the hub (not changed in this PR): serve the built directory at `/help`
(static files, `index.html` for `/help`), before the SPA catch-all; decide
whether private mode lets signed-out visitors read it (the pages hold no
data, like the SPA shell); link it from the SPA's menu.

## Screenshots

`make docs-screens` (or `GUIDES="first-project find-and-edit" make
docs-screens`) runs `docs/_screenshots/shoot.py`:

- starts `civex serve` on a free port in 8130–8139 for a throwaway project
  under `~/.cache/civex-docs-shots/<guide>/`, and stops it after;
- Your first project is done entirely through the UI; Find and edit is seeded
  through the HTTP API (10 books, 4 authors, a few cover images made in code);
- saves `docs/assets/screens/<guide>/NN-name.png` at 1280×800, light theme,
  reduced motion, UTC, en-GB; crops dialogs and the home cards;
- records changes as the made-up user "sam", not the computer's login;
- uses Playwright 1.63 through `uv run --with`, so it is not in the lockfile.
  First time: `uv run --with playwright==1.63.0 playwright install chromium`.
  Where Chromium's libraries are missing, `CIVEX_SHOTS_LIBS=<dir>` adds a
  directory to the library path.
- needs a built frontend (`cd frontend && npm run build`).

Cropping to the New schema dialog renders it faded (a full-screen capture at
the same moment is fine; a Chromium quirk, not the app), so that shot is full
screen. The guide tells readers to reload if their first collection is not
listed (UI problem 1); the tool reloads too.

The start screen's folder icon draws as an empty box: headless Chromium here has
no emoji font. Install one (e.g. Noto Color Emoji) before shooting that page.

Re-running replaces a guide's pictures; they come out the same unless the UI
changed (times shown as "just now" and record ids in History differ between
runs). Hosted screenshots need a hub with its own database; left for the
Working together pages.

## UI problems seen while shooting

1. A project's first collection, made from the empty Collections page, does
   not appear in the list or the sidebar until the page is reloaded. Later
   collections appear at once.
2. "New schema…" on an empty collection goes to the Schemas page and stays
   there after the schema is made; the user has to find their way back to the
   collection (the vocabulary notes say this detour was meant to go).
3. The records table shows an "ID" column holding the title beside a "Title"
   column, and no other fields until Columns is used; the Charts panel takes
   about a third of the width even when empty.
4. The record History tab overflows at 1280 px: the last column is cut off.
5. Adding a field to a schema with no records says "Added Date acquired to
   every book."
6. The app says "hub" (Home, Connect, file views, command palette, sync
   settings); see finding 8.

## What the full rewrite takes

- civex: about 30 pages to rewrite or write UI first (4 Start here, ~10
  Everyday tasks, 4 Working together, ~9 Automating, plus Install), about 120
  screenshots; 6 step-type pages retitled and opened with the app; the
  administrator pages moved, lightly edited.
- civex-hub `docs/user/`: about 12 pages and 60 screenshots, with the tool
  extended to start a hub on its own database.
- Wording fixes at source: "hub" in civex's UI and CLI help; the sync approval
  text in `cli/sync.py`.
- The host build: a hub config and Docker stage (hub side).
