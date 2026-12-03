---
audience: desktop
---

# Install

The civex app runs on your own computer and opens in its own window. You don't
need a terminal.

## Install the app

Download the installer for your computer from the civex releases page.

=== "Windows"

    1. Run `civex-<version>-windows-setup.exe`. It installs for you only, so
       you don't need an administrator.
    2. The installer isn't signed yet. If Windows says *Windows protected your
       PC*, click **More info**, then **Run anyway**.

=== "macOS"

    1. Open `civex-<version>-macos.dmg` and drag **civex** into
       **Applications** (macOS 11 or later, Intel or Apple silicon).
    2. The app isn't signed yet. The first time you open it, click **Done**,
       then go to **System Settings → Privacy & Security** and click **Open
       Anyway**.

=== "Linux"

    The window doesn't open on Linux yet. Install from the command line
    (below), then run `civex serve --open` to use civex in your browser.

The first start downloads the rest of civex (a minute or two; you need to be
online). Then the start screen opens.

![The civex start screen: Open project and Create project](../assets/screens/first-project/01-start-screen.png)

**Next:** [Your first project](first-project.md).

## Updates

civex tells you when there is a new version, in the bar at the bottom of the
window. To update, click the notice, or go to **Settings → Updates**. Your
projects carry on as they were; each one updates itself the next time it opens.

## Something wrong?

If the app won't start or a project won't open, the command `civex doctor`
says what is wrong and how to fix it (see the box below).

??? note "From the command line"

    civex installs with [uv](https://docs.astral.sh/uv/), which brings its own
    Python, so you don't need one.

    1. Install uv, once per computer:

        === "macOS / Linux"

            ```bash
            curl -LsSf https://astral.sh/uv/install.sh | sh
            ```

        === "Windows (PowerShell)"

            ```powershell
            powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
            ```

        Open a new terminal afterwards. (`brew install uv`,
        `winget install --id=astral-sh.uv -e` and `pipx install uv` work too.)

    2. Install civex:

        ```bash
        uv tool install civex
        civex --version
        ```

        `civex: command not found`? Run `uv tool update-shell` and open a new
        terminal. `pipx install civex`, or `pip install civex` in a virtual
        environment, work too.

    To use the desktop app's own copy from a terminal, turn it on in
    **Settings → Updates → Command line** (on Windows, the installer's *Add the
    civex command to PATH*). With civex installed by uv,
    `uv tool install --force "civex[desktop]"` then `civex desktop` opens the
    same window as the app.

    ```bash
    civex update           # update to the latest release
    civex update --check   # only say whether there is one
    civex update --pre     # include release candidates
    civex doctor           # check the install, and the project you are in
    ```

    `civex update` works out how civex was installed (uv, pipx, pip, the
    desktop app) and updates that copy. A server running from that copy is
    stopped and started again afterwards (it asks first; `--yes` skips that).
