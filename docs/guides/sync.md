# Syncing between machines

One civex, the **authority**, holds a project's shared copy. Every other copy, a
**device**, sends its changes there and receives everyone else's. Devices never
talk to each other, and everything works offline: changes are recorded locally
and go when the authority can be reached.

To set it up, follow [Sync a project between computers](../how-to/set-up-sync.md).
This page is how it behaves.

## Connecting

```bash
# on the authority
civex sync authority enable
civex sync device invite laptop
civex serve --sync-only            # behind HTTPS

# on a device
civex clone https://lab-pc.tail1234.ts.net my-project --invite civex_inv_…
civex sync connect https://… --invite civex_inv_…   # an existing project
```

| This project | The authority | Connecting… |
|---|---|---|
| Empty | Has data | makes this a copy of it |
| Has data | Empty | fills the authority |
| Has data | Has data | is refused: two projects can't be merged |
| The same project | | picks up where it left off |

- **Invites** work once, for 24 hours (`--hours`), and are shown once. They start
  with `civex_inv_`, so secret scanners catch one pasted by mistake.
- **Or ask to join.** Connect without an invite and the device shows a code
  (`ABCD-2345`) and waits. On the authority, `civex sync device approve
  ABCD-2345 laptop` (or Settings → Sync → *Asking to join*) lets it in by name,
  `civex sync device deny` turns it away, and a code nobody approves in 15
  minutes lapses. The device is then a device like any invited one. When the
  server has a page for it (a host does), the device opens that page in the
  browser and prints it with the code (`--no-browser` only prints; nothing
  opens off a terminal, under CI or with no display): enter the code there. If
  the host later asks this device to sign in again (it answers
  `sign_in_required`), `civex sync now` does the same and retries once. `civex clone <address>` does
  the same without `--invite`, and `civex auth status` shows this device's
  name, id, whether it has joined, and the last sync error.
- **Keys:** joining makes the device a key pair. It then signs in with its key for
  short sessions, and checks the authority's key, so a different server at the
  same address gets nothing. `civex sync device revoke <name>` stops a device at
  once. Revoking stops the device syncing; it does **not** wipe what it already
  copied: those records and files stay on that computer (the same holds when a
  person's access is narrowed, below).
- **HTTPS or SSH only.** Devices refuse `http://` except to this computer. Use
  [Tailscale](../how-to/set-up-sync.md), or bind `civex serve --sync-only` to
  `127.0.0.1` behind a reverse proxy (Caddy, nginx). `--sync-only` serves only
  `/api/sync/v1/`. Never put the full app on a network: it has no sign-in. On a
  machine you can SSH into, an `ssh://` address needs no server running at all
  ([Over SSH instead](../how-to/set-up-sync.md#over-ssh-instead)).
- **A server or a device, not both.** A project that serves devices can't
  connect to another server, and one that follows a server can't serve devices:
  civex refuses either. To make the old server follow a new one (moving
  servers), stop it serving first (Settings → Sync, or `civex sync authority
  disable`) and connect its devices to the new one. A project set up both ways
  by hand doesn't sync until one is turned off, and says so.
- **Big projects** show progress while copying, and an interrupted copy finishes
  when you connect again. Records arrive first. History and files follow in
  the background.

## When it syncs

While `civex serve` runs, a few seconds after each change and every minute.
Without the app, `civex sync watch` does the same in a terminal.

| To… | CLI | App (Settings → Sync) |
|---|---|---|
| Sync now | `civex sync now` | **Sync now** (also in the status bar) |
| See where it stands | `civex sync status` | the page itself |
| Change how often | `civex sync interval 300` | interval |
| Only when asked | `civex sync interval never` | *Never* |
| Pause / resume | `civex sync pause` / `resume` | **Pause** / **Resume** |
| Stop following | `civex sync disconnect` | **Disconnect** (keeps the data) |

An unreachable authority is retried with back-off (up to 15 minutes). A refusal
that waiting can't fix, such as a revoked device, says so and waits for you.

## Files

Changes and files travel separately. A sync moves records only, so it takes
seconds however large the files are, and a missing file never holds up a change.
Files move in the background, on their own, beside syncing.

- **Sending:** a device uploads files its records use that the authority lacks,
  with their own progress in the status bar: how many files and how much in
  all (`120 MB of 2.1 GB`), how fast, and how long is left, on one bar from
  the first file to the last. A file on an unplugged drive is
  sent once it can be read. Until the server has a file, its chip says **not on
  the server yet** (other computers can't open it), and the status bar counts
  such files and says why they haven't gone: going up in the background, on a
  drive that can't be read, or not on this computer at all (a computer that has
  them must send them). **Send now** (`civex sync send` from the command line)
  sends at once; `civex sync now` syncs records only and says how many files are
  still to go. civex remembers which files the server has said it holds and asks
  only about the rest; every few minutes, on **Send now** and on every manual
  sync it asks about all of them again.
- **Receiving:** a file another device added arrives in the background (for
  collections this computer keeps), when you open it, or before an export. Until
  then it is marked **on the server**.
- **Straight to storage:** an authority whose files are in a bucket (see
  [Storage volumes](storage.md#files-in-a-bucket-instead)) offers `direct_files`:
  a device sends files over 4 MiB to the bucket itself, up to 100 to a
  handshake (`POST /files/uploads` answers where and gives a ticket each,
  `POST /files/uploads/complete` finishes them), as many at once as fit about
  64 MiB in flight (at most 24). Smaller files still go in packs through the
  authority, which puts them into the bucket several at once. Downloads ask for
  up to 100 links in one request (`POST /files/downloads`) and fetch each
  straight from the bucket, many at once; a big one comes in ranges. The
  authority only says where and records what arrived. A big upload that is
  interrupted asks the authority which parts the bucket holds
  (`POST /files/{sha256}/upload/resume`) and sends only the rest, with fresh
  links, and a big download is kept in `_civex/incoming` with the ranges that
  arrived, so a try after a stop fetches only the others. An authority with its
  files on drives streams them as before.
- **A change of mind stops a file mid-way:** every transfer asks, at each
  part (each chunk or range of a download), whether it is still wanted, from
  the settings as they are now, wherever they were changed (here, or on
  another device and synced). A field set to keep its files on devices stops
  its uploads at the next part, and a collection set to fetch its files when
  opened stops its background downloads the same way; the other files carry on.
  What arrived is kept for a later try (parts with the authority, ranges in
  `_civex/incoming`) and nothing stored is removed; a clean-up
  (`civex store gc`) later removes uploads that were never finished, after a
  day.
- **Cancelling:** **Cancel upload** / **Cancel download** on a file (click its
  chip) stops that transfer at its next part, and **Stop all** in the status
  bar cancels everything queued (files added later move as usual). A
  cancelled file stays where it is (here, or on the server) until that file
  is sent or fetched again: its own **Send now** / **Fetch**, opening it,
  **Send them** / **Fetch them** on the cancelled files, or
  `civex sync send <hash>` / `civex sync fetch <hash>` (`--cancelled` for all
  of them). A plain Send now or `civex sync send` leaves cancels as they are.
  From the command line: `civex sync cancel <hash>...` or
  `civex sync cancel --all`. Nothing is deleted; the list is kept on this
  computer only (`_civex/cancelled_transfers.json`), and a cancel on a file
  that went up or came down anyway is dropped.
- **Packs and parts:** small files go many to a request (`file_packs`; about
  32 MiB or 100 files, four requests at a time, answered per file), and a big
  file goes in 16 MiB parts four at a time (S3 multipart in a bucket, else
  `file_parts` on an authority with files on drives, resumable per part). Both
  are offered through `hello`; an authority without them is sent one file per
  request.

### Keeping a field's files on devices

Light files (a CSV a workflow reads) belong on the host; large ones (videos,
large images) may not need to be. A `file` or `file_list` field has an
**Upload to host** setting, on by default (`restrictions: {upload_to_host:
false}` turns it off; the field editor has the switch, and changing it needs
the right to change structure, like any schema setting). With it off, a device
never uploads that field's file bytes. The record and the file's details (name,
size, hash, which device added it) sync in full as always, so the host knows
the file exists. The host and the other devices show such a file as **Kept on
devices**, not missing and not arriving, and `civex sync status` counts them
apart. A device that holds the bytes is unaffected, and a file that another
field of the project does upload still goes. A workflow step on the host that
declares such a file in `files:` skips that record with a `civex warn`-style
warning (`<file> is not on the host yet`) and the run finishes **completed with
warnings**; saving is never blocked.

### Which files a computer keeps

Each collection either **keeps its files here** (downloaded in the background)
or **fetches them when opened**. The project has a default and each collection
can override it.

```bash
civex sync files                       # per collection: here, not here, setting
civex sync files opened                # default for the project (or: all)
civex sync keep survey-2024              # keep this one here
civex sync keep archive-2019 --opened  # or --reset to follow the default
civex sync free archive-2019           # remove local copies
civex sync fetch                       # download everything kept, now
```

```text
Collection   Keeps                 On this computer  Not on this computer
survey-2024   every file (default)           0 (0 B)                     2
```

**Free up space** removes only copies the server confirms it holds, never one a
kept collection also uses, counts first, and then sets the collection to *fetch
when opened* so the files don't come straight back. In the app: Settings →
Storage → **Collections**.

## Conflicts

| What happened | Result |
|---|---|
| Two edits to **different fields** of a record | Both go in |
| Two edits to the **same field** | The authority's value stays; yours waits on your device for review |
| An edit to a record someone **deleted** | The record is kept, with an item to review |
| A delete of a record someone added something **beneath** | The record is kept |
| Deleting something **for good** that someone changed after you last synced | It is kept, and comes back to your device |
| A record's change the authority **refuses** | Kept on your device with the reason |
| Any other change it refuses (a schema, a field, a collection, a move) | On hold, with the reason: your device shows what the authority has until it is accepted |
| A change from the authority that **can't go in yet** (what it belongs to isn't here) | Listed as *Waiting*; goes in by itself |
| Two **schema** changes | Applied in the order the authority receives them |
| Two things given the **same name** (a field, schema, collection or view) | Both are kept: the one that reaches the authority second becomes `name_2` |

Nothing is lost: a value that didn't go in stays on the device that made it until
someone decides.

**Reviewing in the app.** The status bar says when something waits. **Review**
lists it, and each record's **Resolve** tab settles it:

- **A clash** shows the authority's value on the left and yours on the right,
  differences marked. **Accept theirs**, **Accept yours**, or edit the middle.
- **A refused record** shows the reason and the field it names, editable in
  place. Fix it and save to send it again, **Send unchanged**, or **Let it go**.
- **A change on hold** can be sent again (**Retry**) or dropped (**Discard**).
  Your device also tries again by itself, at growing intervals.
- **An edit that met a delete** offers **Keep it** or **Delete it**.

**Keep theirs for all** on the review page settles everything the authority's
way, after counting, with **Undo**. In Activity, a change that didn't go in as
made is badged *Clashed*, *Refused* or *Met a delete*.

**In a terminal:**

```bash
civex sync conflicts [--record <id>]
civex sync resolve <conflict id> --take theirs|mine|delete|retry
civex sync resolve <conflict id> --take value --value '"M"'
civex sync resolve --all --take theirs [--kind rejected|conflict|edit_vs_delete|unfit]
civex sync reopen <conflict id>...       # take back a "theirs"
```

`--force` puts your value back even if it changed again since.

## What the authority enforces

A change from a device must pass the same rules as an edit on the authority:
field rules (choices, limits, required, unique keys, references), where the
record sits (its collection lists its schema; its parent, collection and schema
aren't deleted), and schema rules (templates and unique keys name real fields).

An action travels whole. Deleting a record takes what's beneath it, and a schema
change can touch several fields. If it can't go in whole, none of it does, and
the whole action is on hold on the device, which shows the authority's state.

## Who may change what

A project in a folder is yours: everything is allowed. A hosted civex knows who
is signed in and what they may do (`GET /api/me`: read, write records, change
the structure, add or delete files, notes, shared views, delete, manage members
and devices, each everywhere or in named collections), and holds a person's
device to the same rule as their browser: a change a device pushes that its
person may not make is refused like any change that breaks a rule, and the app
shows the control switched off, saying why.

### A device that may not read everything

Changing the project's structure (kinds of record, their fields, collections)
reaches the records of every collection, so it is for someone who can read them all:
`change_structure` is unavailable (in `Permissions` itself, so for every route,
service and push alike) when read is limited to some collections. Deleting a field
takes `delete` as well, since it destroys the values held in it. A push that does
either without the right is refused, and so is deleting a collection that records
the device cannot see still reference. On the device itself everything stays
possible locally: this is the authority's judgement on a push.

When its person may not read some collections, their device holds a **partial
copy**: it simply never has those collections. The authority leaves them out of
everything it sends that device (the feed, the copy a joining device reads, the
counts it reports, and the files only they use), so no record, note, id or count
of a hidden collection reaches it. A change that would put something in a
collection the device may not read, or point at a record in one, is refused (the
change is marked **not taken**, as any refused change), and so is one that names a
collection it may write to for a record the authority holds in one it may not.
A record moved out of sight is removed from such a device (it is never told
where it went); one moved into sight is sent whole.

If the person is **given more** later, the device asks for it by itself: the
authority says which collections the device may read (sync protocol 5), and the
device reads the ones it did not have as they are now, then carries on with the
feed. That includes a record that moved out of a collection it could not read
into one it can, while it was away: such a record is read too, so the feed's later changes to it apply. A device that
was never told what it could read (it synced on an older protocol) reads any
collection it lacks the first time it is.

A device whose person may not read everything needs **protocol 5**: on an older
one the authority answers 426 ("update civex on this device"), because it could not
be told how far the authority looked or of a collection it is given. A device whose
person reads everything works on any supported protocol.

History stored by an older civex carries the collection a device *claimed*, not where
the authority had the record. The upgrade records the feed number it happened at
(`sync_meta.placed_from`, no rewrite of history); a limited device is sent an entry
from before it only while its record is still somewhere that device may read, so a
stale claim cannot carry a value out of a collection. Fetching history before joining
remembers how far it looked (`sync_meta.history_scan`), so it can be done in steps.
Values written while a record was hidden, before the upgrade, can reach a device once
the record is visible again (a record carries its earlier history with it, as in
`hosting.md`); after the upgrade the feed sends such a record only as a whole creation,
and a note is placed only by changes made since the upgrade.

A hidden stretch of the feed is looked past in bounded steps: one request reads at
most 2,000 entries, and when nothing in them is for the device it answers an empty
page with `more` and `through`, and the device asks again from there.

If the person is **given less**, the authority stops sending, and that is all it
can do: **what the device already holds cannot be taken back.** The records it
copied stay on that computer, and its person can read them there. Revoking the
device or removing the person is the same: it ends syncing, never the copy. A copy made
again from the authority (an authority that pruned its history does this) drops
what the device may no longer read. A host that needs a person never to keep
data it once showed them should not give it to a device at all.
Hidden collections' ids can still appear in shared things that are project-wide:
the Analytics page, and the number of changes (gaps in feed numbers).

## Who a change is recorded as

Your changes carry your OS user name, or the name set with
`civex sync user "Dana"` (saved in the project's `config.toml`;
`--reset` to undo). The authority also records which device sent each change,
and Activity shows both ("Dana via laptop"). A device key proves the device, not
the person.

## Sharing workflows

Workflows don't sync. They are shared on purpose through the authority's
**library**: one person publishes, another installs.

```bash
civex sync library list                            # what's shared and how it stands here
civex sync library publish workflow tidy           # with the files of its own folder
civex sync library show workflow tidy -v 2         # read a version first
civex sync library install workflow tidy           # asks before writing anything
civex sync library install workflow tidy -v 1      # roll back
civex sync library remove workflow tidy -v 1
```

- **Nothing arrives by itself.** Published text is kept in the authority's
  database and written into `_civex/` only when someone installs it, after
  showing every file, its version and hash, and every command it runs. Those
  commands and files are code: install it only if you trust whoever published
  it. It is installed switched off, and never under the name of another
  workflow here.
- **The authority checks without running:** safe names, 256 KB at most, valid
  YAML with no aliases. A workflow that isn't in [format
  2](workflows.md#workflows-from-before-format-2) is never installed. A
  workflow's own files are published with it.
- **Versions:** each changed publish is the next version, and all are kept. A
  workflow pins the versions of its own folder's files it was published with.
- **Who can publish:** the authority's own computer always can. A device can
  once allowed (`civex sync device allow-publish laptop`), within
  `civex sync authority library off|workflows|all` (default `workflows`).
- **On a host, a publish waits.** A workflow published from a computer adds a
  version that doesn't run yet: the workflow shows **Version N available** and
  **Update**, and the version that was running stays until someone uses the new
  one. A workflow that is new to the host arrives off. The workflow's **History**
  tab compares versions and has **Use this version**.
- Schedules run on a host only: a computer that installs a workflow with one
  doesn't start it.
- Changes that arrive by sync never start a workflow.

In the app, the **Workflows** page lists the library beside your own workflows
with a **Sharing** column, and each workflow's **Sharing** tab has its versions.

## History

A device whose person may read everything has the full history in Activity. A new
device downloads it after joining, a little at a time. A device limited to some
collections has the history of those only, and a collection it is given later is
not backfilled: its earlier Activity history is not sent, only changes from then on. Edits are stored as what changed, so history stays
small. Projects from civex 1.2.0 and earlier are converted in the background
after opening (*Tidying history* in the status bar). Reclaim the space with
Settings → Database → **History storage** or `civex history compact --vacuum`.

## Reliability

- Each change has an id, so sending one twice changes nothing.
- The authority saves a change before answering, so a device is never told
  "done" for a change that wasn't saved.
- A device finding itself ahead of an authority's history copies the project
  again.

## Upgrading

Devices and the authority agree on the newest sync protocol both speak. When a
release changes it (the changelog says "sync protocol N"), **update the authority
first**, then the devices. A device that can't sync says which side to update.

## Moving

- **A new authority:** run `civex sync connect <new address> --invite …` on each
  device. If the old authority is to follow the new one, stop it serving
  first. If the new one is empty, the first device fills it. Review items about
  the old server are closed.
- **A device to a new computer:** its id and key live in `~/.civex/sync.toml`,
  not in the project, so a copied folder isn't the same device. Connect the copy
  with a new invite.

## What doesn't sync

Schemas, fields, collections, saved views, the Analytics page, records, the
notes left on them and their files sync. These
stay on each computer:

- saved exports, and workflows (use the library);
- `config.toml` settings: volumes, retention, the map, automation;
- workflow runs and their logs;
- pins and recent items (kept by each browser).
