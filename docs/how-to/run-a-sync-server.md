---
audience: desktop
---

# Run your own sync server

**Goal:** one of your own computers (the **authority**) holds the shared copy of
a project, and other computers (**devices**) connect to it as in
[Connect a project to a server](set-up-sync.md). No hosted server needed.

This page uses [Tailscale](https://tailscale.com) to give the authority a private
`https://` address, because devices only connect over HTTPS. It is free for
personal use and small teams, and needs nothing configured on the civex side.
(Already run a web server? Put any HTTPS reverse proxy in front of
`civex serve --sync-only --host 127.0.0.1` instead, and skip step 1. Can you SSH
into the machine, such as a university lab machine? See
[Over SSH instead](#over-ssh-instead): nothing needs to run there.)

```mermaid
flowchart LR
    L[Laptop] <-->|https| A[Authority<br>lab-pc]
    D[Desktop] <-->|https| A
```

## 1. Install Tailscale everywhere

1. [Install Tailscale](https://tailscale.com/download) on the authority and on
   every device, signed in to the same account.
2. In the Tailscale admin console → **DNS**, turn on **MagicDNS** and **HTTPS
   Certificates**.

## 2. Let devices in

In the project folder:

```bash
civex sync authority enable
civex sync device invite laptop
```

```text
This project now accepts devices. Invite one with `civex sync device invite <name>`.
Invite for laptop (shown once, works until 2026-10-10T11:08:28+00:00):

  civex_inv_tQyt6v66…  (the full invite)

This authority's key: RMLC-CDV3
```

Copy the invite now: it is shown once, works once, and expires after 24 hours
(`--hours` changes that).

**In the app:** Settings → **Sync** → *Other devices following this project* →
**Accept devices**, then **Invite**.

**Without an invite:** a device that connects with no invite shows a code like
`ABCD-2345` and waits. On the authority it is listed under **Asking to join**
(Settings → Sync): check the code, name it, and click **Let in**. Or:
`civex sync device approve ABCD-2345 laptop`.

## 3. On the authority: start the sync server

```bash
civex serve --sync-only --port 8100     # leave this running
```

In a second terminal:

```bash
tailscale serve --bg 8100
```

This prints the authority's address, such as `https://lab-pc.tail1234.ts.net`.

!!! warning "Point Tailscale at port 8100 only"
    `--sync-only` serves the sync API and nothing else. The full app (`civex serve`,
    port 8000) has no sign-in, so never expose it, and never use `tailscale funnel`,
    which publishes to the internet.

To use civex on the authority yourself at the same time, run `civex serve` as
usual in another terminal.

## 4. Connect each device

On each device, follow [Connect a project to a server](set-up-sync.md) with the
authority's address (`https://lab-pc.tail1234.ts.net`). Without an invite, the
device shows a code and waits: approve it on the authority in **Settings →
Sync → Asking to join**, or with `civex sync device approve <code> <name>`.

Keep the authority's `civex serve --sync-only` running (start it with the
computer: a login item, Task Scheduler or a systemd service). While it's down,
devices keep working and catch up later.

## Over SSH instead

If you can SSH into the machine that holds the authority, a device can reach it
at an `ssh://` address, the way git reaches a remote. Nothing runs there between
syncs: each sync starts civex on that machine over SSH, and SSH carries the same
sync API.

On the machine you SSH into (once):

```bash
uv tool install "civex[server]"        # civex must be on PATH or in ~/.local/bin
cd ~/projects/birds && civex init      # or an existing project
civex sync authority enable
civex sync device invite laptop
```

On each device:

```bash
civex clone ssh://you@lab-machine/~/projects/birds --invite civex_inv_…
```

The address is `ssh://[user@]host[:port]/path`. `/~/` starts in your home folder,
`?civex=/path/to/civex` says where civex is if it is elsewhere, and hosts in your
`~/.ssh/config` work (`ssh://lab/~/birds`).

- **SSH must sign in without asking**, since syncing runs in the background: use a
  key (an agent is fine). If the machine asks for a password or a code every time,
  share one connection (`ControlMaster auto`, `ControlPersist 8h` in
  `~/.ssh/config`) and sign in to it once with `ssh lab`.
- **Accept the host key first:** run `ssh lab` once in a terminal.
- **One machine at a time.** Lab machines often share one home folder. While one
  serves the project it says so in `_civex/open-on-host.json`, and another refuses
  until two minutes after the last sync: two machines writing one database over a
  network drive can damage it. Use one machine's name in the address.
- **SSH forwarding must be allowed** (it is by default). If an administrator has
  turned it off, use Tailscale instead.
- civex there stops five minutes after the last request, and the next sync starts
  it again (about a second). `CIVEX_SSH_COMMAND` replaces `ssh`, as
  `GIT_SSH_COMMAND` does for git.

## Manage devices

```bash
civex sync device list            # devices, their key codes, waiting invites
civex sync device revoke laptop   # a lost laptop stops syncing at once
civex sync user "Dana"            # the name your changes are recorded under
```

## See also

- [Syncing between machines](../guides/sync.md): what syncs, the rules the
  authority enforces, sharing workflows, versions.
- [`civex sync` reference](../reference/cli/sync.md).
