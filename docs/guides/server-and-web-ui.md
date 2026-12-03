---
audience: desktop
---

# Server & web UI

`civex serve` starts civex's web app and HTTP API for the project you're in. It
runs on your own computer, for you, like `git`: there are no accounts or
passwords.

## Start it

From inside a project (any folder at or below the one holding `_civex/`):

```bash
civex serve --open
```

This starts the server at [http://localhost:8000](http://localhost:8000) and
opens it in your browser. Stop it with **Ctrl+C**.

To start it with a double-click instead, run `civex shortcut` once: it puts a
shortcut for this project on your Desktop.

## Who can reach it

By default only this computer can. Pick the row that matches what you want:

| You want… | Do this |
| --- | --- |
| To use civex yourself, on this computer | `civex serve` (the default) |
| Other computers to **sync** with this project | `civex serve --sync-only`, reached over HTTPS: see [Run your own sync server](../how-to/run-a-sync-server.md) |
| To use this computer's civex **from another computer** | Forward the port over SSH: `ssh -L 8000:localhost:8000 <this computer>`, then open `http://localhost:8000` there |

Sharing the web app itself on a network isn't supported: it has no sign-in, so
anyone who could reach it could read and change everything, and run workflows.
`--allow-remote` (below) exists for setups that put their own protection in
front, and civex prints a warning when it's used.

??? note "What protects the default"
    The server listens on `127.0.0.1` only, so other computers can't connect at
    all. It also refuses requests that don't come from this computer's own
    pages: a `Host` header that isn't `localhost` (DNS rebinding) and a change
    sent from another site (`Origin`, cross-site request forgery).

## The web UI

The app in the browser is the same as the desktop window: see
[Find your way around](../getting-started/tour.md).

## HTTP API

Everything the web UI does goes through `/api/`, as JSON. The full, current
list of endpoints is at [`/docs`](http://localhost:8000/docs) while the server
runs. Two you're likely to script against:

```bash
# Upload a file; use the returned sha256 as a file field's value
curl -X POST http://localhost:8000/api/files -F "file=@20240315_093000.csv"
# → {"sha256": "abc123…", "filename": "20240315_093000.csv", "size": 4096000}

# Run a workflow against a record
curl -X POST http://localhost:8000/api/workflows/extract-start-time/run \
  -H "Content-Type: application/json" \
  -d '{"record_id": "abc123…"}'
```

## Options

| Option | Default | What it does |
| --- | --- | --- |
| `--open` | off | Open the browser once the server is up (or just open it, if civex is already running on that port) |
| `--port`, `-p` | `8000` | The port to listen on |
| `--sync-only` | off | Serve only what syncing devices call; see [Syncing between machines](sync.md) |
| `--log-level` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR`; see [Logging & telemetry](logging-and-telemetry.md) |
| `--host` | `127.0.0.1` | The address to listen on. Anything but this computer's own is refused without `--allow-remote` |
| `--allow-remote` | off | Allow `--host` to be a network address. There is no sign-in: only behind protection of your own |
| `--reload` | off | Restart when civex's own code changes, for working on civex itself |
