# Connect a project to a server

**Goal:** work on a project that lives on a server, from your own computer.
Your computer keeps its own copy, so everything works offline; changes go
when the server can be reached, and other people's changes come back.

You need the project's **address** on the server, such as
`https://data.example.org/library/books`. Whoever runs the server can give it
to you, or copy it from the project's page there.

## 1. Start from an empty project

Create a new project (see [Your first project](../getting-started/first-project.md))
and leave it empty: it becomes a copy of the one on the server.

To send a project that already has data to an empty project on the server, open
that project instead.

## 2. Open Connect to a server

On **Home**, click **connect to a server**. (Or press **Ctrl K** and choose
**Connect to a server**.)

![Home, with the link to connect to a server](../assets/screens/connect/01-home-link.png)

## 3. Paste the address

Paste the project's address into **Server address**.

![Connect to a server, with an address filled in](../assets/screens/connect/03-connect-plan.png)

Check what civex says it will do:

- **Server:** the server's name. If this project has not connected to it
  before, civex asks you to check that it is the server you mean.
- An empty project *will become a copy of* the project on the server.
- A project that has data asks you to tick **Send this project's data to …**
  before it connects.

Were you given an **invite code**? Open **Have an invite code?** and paste it:
the server lets this computer in straight away, and you can skip step 5.

## 4. Connect

Click **Connect to** *server*.

## 5. Approve in your browser

The server needs to let this computer in. civex shows a code and an
**Approve in your browser** button:

1. Click **Approve in your browser**. The server's sign-in page opens.
2. Sign in there, and check that the page shows the same code.
3. Approve it.

civex carries on by itself once you have approved: records arrive first and you
can work straight away; history and files follow in the background.

Your computer is let in from now on. It has a key of its own, so you only do
this once per project.

On a server someone runs with civex itself (not a hosted one), there is no
sign-in page: whoever runs it approves the code in their own app (see
[Run your own sync server](run-a-sync-server.md)).

## Day to day

While the app is open, the project syncs by itself a few seconds after each
change and every minute otherwise (**Settings → Sync** sets how often). The
sync button in the top bar says when it last synced, or that changes are
waiting or need a look; click it to sync now. If you are offline, keep working:
your changes go next time.

## When two people change the same value

The server's value stays, and yours is kept on your computer until you decide.
The sync button in the top bar says when something needs a look. Go to
**Settings → Sync**, and under **Needs a look** click **Review**. Each change
shows both values side by side: choose **Accept theirs** or **Accept yours**,
or type a value of your own.

Edits to *different* fields of the same record never clash: both go in.

## Choose which files your computer keeps

By default your computer downloads every file. For a large project, keep only
what you work on: **Settings → Sync → Files on this computer** sets, per
collection, whether files are kept here or fetched when you open one. A file that isn't here
downloads when you open or export it.

## Disconnect

**Settings → Sync** shows the server this project follows, with **Sync now**,
**Pause** and **Disconnect**. Disconnecting keeps your copy on your computer.

??? note "From the command line"

    ```bash
    civex clone https://data.example.org/library/books books   # a new copy
    cd books
    civex sync connect https://data.example.org/library/books  # or: connect this project
    ```

    Both open your browser at the server's sign-in page to approve this
    computer, and print the link and code too (to approve from another device,
    such as a phone). `--no-browser` only prints them. With an invite code, add
    `--invite <code>`.

    ```bash
    civex sync status        # where this project stands
    civex sync now           # sync once
    civex sync watch         # keep syncing in this terminal
    civex sync conflicts     # values that did not go in as made
    civex sync resolve <id> --take mine    # or theirs
    civex sync files                  # per collection: here, not here, the setting
    civex sync files opened           # fetch a file only when it's opened
    civex sync keep <collection>      # keep this collection's files here
    civex sync free <collection>      # remove local copies the server holds
    civex sync user "Dana"            # the name your changes are recorded under
    ```

    `civex sync now` signs in again by itself if the server asks for it.

## Your own computer as the server { #over-ssh-instead }

No hosted server? One of your own computers can be the server, reached over
Tailscale or SSH: see [Run your own sync server](run-a-sync-server.md).

## See also

- [Run your own sync server](run-a-sync-server.md): one of your own computers
  as the server, over Tailscale or SSH.
- [Syncing between machines](../guides/sync.md): what syncs and the rules the
  server enforces.
