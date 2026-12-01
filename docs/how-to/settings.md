# Settings

Click **Settings** at the bottom of the menu on the left. Each section is listed
down the side.

![Settings, Appearance](../assets/screens/settings/01-appearance.png)

## Appearance

Light, dark or the same as your computer; text size (80% to 125%); and how dates
are written (**Date format**). These are yours alone: other people on the
project keep their own.

## Retention

How long deleted things can be restored, and how long change history and run
logs are kept. Everything is kept until you change it.

![Settings, Retention](../assets/screens/settings/03-retention.png)

- **Restorable for (days)**: how long something deleted shows under
  **Activity → Deleted** with **Restore**. Tick **Delete them for good when
  cleaning up** to remove them after that.
- **Keep history for (days)** / **Keep history forever**: the change history
  behind each record's **History** tab and **Activity**.
- **Keep runs and logs for (days)**: workflow runs and their logs.

Click **Save**, then **Clean up now…** to apply the settings to what is already
there. civex says what would go before it removes anything.

## Map

**Map tile URL** and **Credit shown on the map**, for the map on records with a
location. Leave them empty for the default map.

## Logs

What civex has written to its log, filtered by level (**Errors**, **Warnings and
errors**, **Info and above**) or searched. Useful when something went wrong and
someone asks what it said.

<!-- desktop -->
## Storage

The drives this project's files are kept on, how full each is, and which
collection's files go where. See [Put files on another drive](storage-drives.md).

![Settings, Storage](../assets/screens/settings/02-storage.png)

## Database

Where the project's records are kept (a SQLite file, or PostgreSQL), and
**Move to another database…**. See [PostgreSQL](../guides/postgresql.md).

## Sync

Connect this project to a server, or see how it syncs once connected. See
[Connect to a server](set-up-sync.md).

## Updates

Whether a newer civex is out, and **Check again**. Tick **Include
pre-releases** to be offered test versions too.

![Settings, Updates](../assets/screens/settings/04-updates.png)

## Advanced

Tick **Show Advanced section in navigation** to add **Health** and **Terminal**
to the menu on the left.
<!-- /desktop -->
<!-- host -->
!!! note
    The server keeps some of a project's settings, such as retention, on its own
    settings page for the project.
<!-- /host -->
