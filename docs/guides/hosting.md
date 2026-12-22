---
audience: desktop
---

# Hosting civex

A host that serves many projects serves the same built frontend at
a path of its own and hands it a boot object. `render_app_page(dist, base=...,
boot=...)` (`civex.server.app_page`) writes the base path into `<base href>`
and the boot object into `window.__CIVEX__`, before the app starts.

## The boot object

| Field | Meaning |
|---|---|
| `login_url` | Where to send a person whose session ended (a 401); `?next=` carries where to return. |
| `extensions` | ES modules to load. Each registers components into named slots. |
| `chrome` | `"embedded"`: the host draws the chrome. civex hides its top bar, footer, left navigation rail and the Settings item, and draws only the page. Anything else is civex's own chrome. |
| `theme` | A map of CSS custom properties set on `:root` before the first paint, for example `{"--color-accent": "#0a5"}`. Only names starting `--` with string values apply. They are inline styles, so they hold in light and dark mode alike: pick tokens that work in both. |
| `brand` | `{name, logo_url}`: shown in civex's own top bar in place of "civex". Not shown when `chrome` is `"embedded"`. |
| `release_writes` | Where changes to a release go, for a host that makes them itself: the app sends `PATCH <release_writes>/<name>` (its details, formats, descriptions) and `POST <release_writes>/<name>/code-review`, `/withdraw` and `/yank` (with `?confirm=<name>`) with the same bodies as `/api/releases/<name>`; the answer is not read (the app reads the release again from civex). Left out, civex's own routes. |

With `chrome: "embedded"` the top bar's controls (Jump to, sync, Ask AI) go with it; Ctrl+K still opens the palette, and the host provides the rest.

Without `chrome`, `theme` and `brand` the app looks as it does on a desktop.

## A host header: the `app.header` slot

An extension registers a component in `app.header` and it is drawn at the top
of every page, above civex's own top bar (or alone, when embedded). It is given
`{ path }`, the app's current path and query, without the base path.

```js
const { register, shared } = window.__CIVEX__
const { createElement: h } = shared.react
register('app.header', ({ path }) => h('nav', null, `Project tabs at ${path}`), {
  id: 'host-header',
})
```

Extensions use the app's React and router through `window.__CIVEX__.shared`.

## Following navigation

On every route change (and once at start) the app dispatches a
`civex:navigate` CustomEvent on `window`, whose `detail.path` is the path and
query within the app. A host page script listens for the event directly, or, if it loads later,
reads `window.__CIVEX__.navigate.current()` first.
Extensions can use `window.__CIVEX__.navigate.on(fn)`, which calls `fn(path)`
now and on each change, and returns a function that stops listening;
`navigate.current()` returns the path.

## Database time limits

civex sets PostgreSQL time limits only on engines it makes itself, never on
`Project.engine`: set `statement_timeout`, `idle_in_transaction_session_timeout`
and `client_connection_check_interval` on your own engine. Long work (imports,
retention, releases, permanent deletes, file clean-up) lifts the first two with
`SET LOCAL` for as long as it runs. Migrations and partition conversion don't, so
keep the limits off the engine you migrate with.

## Features a host should switch off

A host owns identity, access, settings and where data lives, so it narrows
`project.features` (`civex.domain.features`) and the app hides, and the server
refuses, what it turned off. `GET /api/status/features` returns what is on and
every feature that exists, so a host sees the whole list. A route of a feature
that is off answers 501; the app shows "Not available here" at its address as
well as hiding its navigation item.

**The rule for `settings_*` features.** A settings feature hides that section of
civex's app and refuses only the routes that *edit that section's stored
settings*. It never refuses an operational route a host's own UI drives (the
device invites, approvals and revokes under `/remote/authority*`, the retention
clean-up under `/retention/*`): those stay governed by the host's own gate and
by permissions. Reading a setting is never refused either: the app reads
some of them everywhere. `/settings/shortcut` stays under `desktop`. `settings` is the umbrella: with it off, every `settings_*`
section counts as off, in the server and the app (`features.enabled`), and
`PATCH /settings/identity` is refused too.

For a host that owns all settings, leave out of `features`:

| Feature | What goes |
|---|---|
| `settings` | The whole Settings area and its navigation item, and every section below. Also refuses editing `/settings/identity`. |
| `settings_appearance` | Appearance; refuses edits to `/settings/ui`. |
| `settings_retention` | Retention; refuses editing `/settings/retention` (the clean-up routes stay). |
| `settings_map` | Map tiles; refuses editing `/settings/map`. |
| `settings_advanced` | Advanced; refuses changing `/settings/command-line`. |
| `settings_devices` | The Devices section of the app (what a hosted project shows in place of Sync); no route is refused. |
| `settings_members` | Members & access, which the host manages on its own pages. App only. |

Also leave out the features that need a machine: `volumes`, `store_admin`,
`db_admin`, `local_workflows`, `terminal`, `updates`, `logs`,
`ai`, `open_folder`, `desktop`, `server_path_export` and
`remote_dial`.

**`releases` is the one feature a host turns *on*.** It is off by default and
not part of a project on a machine: a release (a permanent, citable, frozen copy)
is published by a host, never made on a personal device, and never synced. With it
on, `/releases/*` (making, correcting, withdrawing, yanking, listing, reading,
comparing, the files, and `/releases/{name}/bundle`, one bundle with its files that
`civex clone <repo-url> --release NAME` reads into a new project) and the app's
Releases pages exist; with it off they answer 404 and the app hides them. Pair it
with the `release` permission below.

A host that makes releases in the background takes a capture when a release is
asked for (`ReleaseService.capture`, or `POST /releases/captures`) and makes the
release from it later (`create(..., capture=id)`), so the release is the data as
it was when asked for (see [Releases](releases.md)). A host that makes releases
itself and refuses the mounted ones refuses `POST /releases/captures` and
`DELETE /releases/captures/{id}` too, and gives up abandoned captures on its own
schedule (`discard_captures(before)`): an open one keeps its files from clean-up
and holds its records' size in the database. civex does not limit how many
captures are open at once: a host that mounts the capture routes gates them.

The top-bar sync button and `/sync/review` need no feature: they appear only
for a project that follows a remote, never for a hosted authority.

## Permissions: the host decides, civex enforces

civex keeps no roles, members or grants. The host works out what each request's
caller may do and hands civex a `Permissions` in `Project.permissions` (from your
`project_resolver`); civex enforces exactly that, in the services (so the HTTP API
and the CLI agree) and in the sync authority (so a device is held to what its
person is). A project in a folder on a machine has `Permissions.everything()` and
is held to nothing.

### The actions

| Action | What it lets the caller do |
|---|---|
| `read` | see the project's records, history and files |
| `write_records` | add, change and restore records |
| `change_structure` | change kinds of record, fields and collections; available only to a caller who can read every collection (`Permissions` drops it when `read` is limited). Deleting a field also needs `delete` |
| `add_files` | cite or upload a file a record did not hold |
| `delete_files` | let go of a file a record held |
| `delete` | delete records, collections and kinds of record |
| `notes` | write, change and delete notes on records |
| `views` | save and change filters, exports and the Analytics page |
| `manage_members` | the host's own; civex has no member endpoints to guard |
| `manage_devices` | every `/remote/authority*` route: invite, approve, revoke devices |
| `release` | make, correct, withdraw and yank a release (with the `releases` feature on). A host that says nothing about it gives it wherever it gives `change_structure`, so existing roles behave as before; say it (or `lacking` it) to separate the two |

`manage_files` still works as a name for `add_files` plus `delete_files`: grant it,
deny it or ask it, and it means both. It is never reported on its own.

Every action can be limited to collections, `read` included:

```python
Permissions.of("read", "write_records", "notes",
               collections=[a, b],          # the actions, only in a and b
               read_collections=[a, b, c])  # may see a, b and c; others do not exist
Permissions.of("read", "write_records").without(["write_records"], [x])  # all but x
```

`read` stays project-wide unless you pass `read_collections` (or put a `read`
scope or denial in `Permissions` yourself). A collection created later is seen
exactly when the rule says: always under "all but these", never under a list.

**Notes and views used to be part of writing records.** A host that says nothing
about `notes` or `views` (neither grants nor denies them) keeps that: they go where
`write_records` goes, denials included. Say anything about one, or call
`.lacking("notes", "views")`, and it is yours to decide.

### A collection without `read` is not there

For a caller who cannot read a collection, civex behaves as if it did not exist:

- it is absent from lists, counts, search, summaries, charts, dashboards, saved
  views, exports and downloads, history and audit (a record's entries too), notes,
  referrers and file lists;
- asking for it, or for anything in it, directly is a **404**, never a 403, so its
  existence is not given away;
- writes that would touch it (creating a record in it, moving a record into it,
  referencing a record of it) are refused the same way, and a record's file
  downloaded by hash is a 404 unless a record the caller can read holds it too;
- a dashboard card over it stays in the layout and says "not available to you".

This is one rule at the one layer every query goes through (`civex.db.read_scope`),
not a check each route remembers. What it does *not* hide, by design:

- **Kinds of record and their fields are project-wide.** civex has no per-schema
  scope: a collection holds records of every kind. A hidden collection's records
  are hidden; the names of kinds and fields remain visible to everyone who can read
  anything, so do not put secrets in kind or field names.
- **A reference** from a record the caller can read to a record in a hidden *global*
  collection shows the raw id, with no label, and cannot be followed (404).
- Routers and actions about the project as a whole answer 403 to a caller who
  cannot read every collection: storage, transfers, buckets, retention, releases,
  the database pages and index builds, the history-storage pages, workflow runs
  and the job list and its analytics, importing a bundle, and deleting, restoring
  or purging a kind of record or setting its uniqueness rules (these reach the
  records of every collection, and skipping the hidden ones would then fail on
  them and show that they exist). A push that deletes or restores a kind, or sets uniqueness rules, is
  refused the same way.
- History lists an entry only when its subject is visible: entries of a release
  (its bundle and counts cover the whole project) and of any entry type civex does
  not know are not shown to such a caller; kinds, fields, filters and dashboards
  are.
- A collection's name is unique across all collections, hidden and deleted ones
  included. Creating or renaming onto a name one of them holds is refused with the
  same 409 as any taken name.
- Counting records for a caller limited to some collections is exact up to 100,000
  and then reports 100,000, flagged as an estimate (`estimated: true`): the
  planner's figure covers the hidden collections, and an exact count of a huge
  project is a scan.
- A record moved out of a hidden collection carries its earlier history with it.
- Deleting a record that records in a hidden collection still refer to is refused
  ("referenced by records you cannot see"), forced or not, so nothing is left
  dangling and nothing hidden is touched. Deleting a global collection, or making
  it local, is refused the same way while records the caller cannot see point into it
  (a push that deletes it too).
- Content with no use by any record (just uploaded, or left behind until clean-up)
  is not tied to a collection, so anyone who knows its hash can fetch it.
- **Citing a file you cannot download.** A save through the API that cites a file
  the record did not hold must cite one that is here and that the caller could
  download. A hash used only by records the caller cannot read, and a hash that is
  not here at all, are refused in the same words ("That file is not available.",
  422), so citing is neither a way to read a file nor a way to learn whether the
  project holds it. Upload first, then cite.
  **Residual, for pushes:** a device sends its changes before its files, so a
  pushed record may cite a hash not here yet; that is accepted, while a hash only
  hidden records hold is rejected. Someone who already knows a hash (it is the hash
  of the content) can therefore tell, from a device, whether the project holds that
  content; and a hash cited before its bytes arrive becomes readable by the citer
  once a hidden record's bytes land under it, which gives the BYTES to someone who
  knew only the hash. Closing it needs the push path to refuse unknown hashes, which
  devices (files go after their changes) cannot do yet.
  For a device (once sync serves such callers), a file it may not read is also
  answered as "missing" and offered an upload target, never "already here".
- **A record's id.** Changing or deleting a record held in a collection the device
  cannot read is answered as the same change to an id that is not here. A *create*
  that names an id which exists in such a collection is refused, while a new id is
  taken: ids are random, so this tells only someone who already has the id.
- A record is settled in its parent's collection, so a pushed child's placement is
  judged where it ends up (read and write), and a parent the device cannot see is
  refused like one that does not exist.

### Scope strings are normalised

A collection scope (`collection:<uuid>`) may arrive in any spelling of the id
(upper case, no hyphens): `Permissions` rewrites each to the one canonical form when
it is built, so a rule never depends on how it was written. A grant that cannot be
read grants nothing; a denial that cannot be read denies the action everywhere.

### Devices and pushes

`Project.permissions` is used for a device's sync requests too: your resolver sees
the device's request and should return the permissions of the person the device
belongs to. A push is judged with the same object: a change in a collection the
device may not read or write, a file it may not add or let go of, or a record
that is held here in such a collection (whatever the push says) is refused through the
ordinary rejected-change path with `code: "permission"`.

`Project.push_accepted` is called once after a push has been committed and took at
least one change, with a `civex.domain.sync.PushAccepted` (device, actor, the
ids of the changes taken, counts by status and by kind, and their feed numbers).
A change a device sends again (answered as before, nothing done) is not counted.
It replaces reading push responses in middleware; an exception in it is logged and
never fails the push.

### Devices that may not read everything (sync)

For a device whose person may not read some collections, the authority (your
app's `/sync/v1`, with the permissions your resolver gave that request) sends only
what the person may read: the feed, a joining device's copy, `hello.counts` and the
files used only by hidden collections. A change to a hidden collection is never
sent; a record moved across the line is sent as its removal or its full creation.
Releases are not synced at all (protocol 6). The device's own pushes are refused through the ordinary not-taken
path when they would write into, or point at, what it may not read.

- **Widening** is automatic: the next sync's `hello` lists the readable collections
  (protocol 5), and the device reads the ones it did not have. Nothing for the host to
  do. **Narrowing** stops delivery at once, but **data already on a device cannot
  be clawed back**; say so wherever your product promises revocation.
- A device whose person may not read the whole project must be on sync protocol 5 or
  later: on an older one it is answered 426 with "update civex on this device" (it
  could not be told how far the authority looked, nor of a collection it is given). A
  device whose person reads everything is served on any version, as before.
- The feed's numbers are shared by everyone, so a device can see gaps (that
  something happened it may not see), never what.

## A project that follows another's design

A host that copies one project into another (a fork) can keep the copy's design
in step with the original's through `ctx.design_svc` (`civex.domain.design`),
or over HTTP (`GET /design`, `POST /design/changes`, `POST /design/apply`, for
someone who can see every collection):

- `design_svc.current()` is the project's design as a document (schemas, fields
  and collections, with their ids). Store the original's at the moment of the
  copy: it is the `base` the copy is at.
- `design_svc.changes(base, wanted)`, called on the copy with the original's
  design now as `wanted`, lists what the original changed since. Items are
  matched by id, so a rename is a rename. Each change is **safe** (a new field,
  schema or collection, a rule loosened, a label or display setting) or
  **harmful** (a field removed or its type changed, a rule tightened, a field
  newly required, a new uniqueness rule, a schema or collection removed), and a
  harmful one says how many of the copy's records it could affect. Anything not
  recognised is harmful.
- `design_svc.apply(base, wanted, keys)` makes the chosen changes, each on its
  own (one refused is reported, the rest still go in), with the permissions of
  the context it runs in. It returns the new `base`
  (`civex.domain.design.advance`): store it for next time.

Nothing held is deleted: a removed field is hidden (restorable, values kept), a
type change hides the old field and adds an empty one of the new type, and a
schema or collection is removed only while it holds no records. A host that
locks the copy's design withholds `change_structure` from the people using it;
its own context, which applies the changes, keeps it.
