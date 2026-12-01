# Find your way around

Where things are in the civex app. The pictures use a small library project:
a *books* collection and an *authors* collection.

## Home

A project opens on **Home**: its collections, with how many records each holds,
and what has run lately.

![Home: the collections and recent activity](../assets/screens/around/01-home.png)

## The menu on the left

| Section | Item | What it's for |
|---|---|---|
| **Data** | **Collections** | Your records, one collection under another. Each collection is listed below it. |
| | **Exports** | Files you have exported, and new exports. |
| | **Activity** | Every change made to the project, newest first, by whom. |
| **Insights** | **Analytics** | Charts and counts across the project. |
| **Structure** | **Schemas** | The forms records are filled in on: their fields and views. |
| **Automation** | **Workflows** | Steps that run by themselves, such as checking new records. |
| | **Runs** | What workflows have done, and what went wrong. |
| **Settings** | **Settings** | Appearance, storage, sync, updates and more. |

**Advanced** (Health and Terminal) appears once you tick **Show Advanced section
in navigation** in **Settings → Advanced**. The button at the top of the menu
folds it away.

## A collection

A collection's page lists its records. Search, filter and add records here,
and choose columns or add a chart beside the table.

![The books collection](../assets/screens/around/02-collection.png)

See [Find and edit records](../guides/find-and-edit-records.md).

## Jump to

**Jump to** in the top bar (or **Ctrl K**; **⌘K** on a Mac) finds a collection, schema, saved
filter or record by name, and runs commands such as **Connect to a server**.

![Jump to, finding a book by a word of its title](../assets/screens/around/03-jump-to.png)

## The top bar

- **Jump to**: see above.
- The **sync** button, once the project is connected to a server: when it last
  synced, or what is waiting. Click it to sync now. See
  [Connect to a server](../how-to/set-up-sync.md).
- **Ask AI**, when it is set up: ask about the project in your own words.

## Handy everywhere

- **The star** pins a collection, record, saved filter or place to the top of
  the navigation. Pins and recent items are kept in this browser only.
- **Shift-click** a second tick box to tick everything between it and the last
  one you clicked.
- **The bar at the bottom** shows work going on in the background (file
  moves, workflow runs, sync) and anything that needs you.
- **Dates** are shown and typed as **DD/MM/YYYY** unless you choose another
  pattern in **Settings → Appearance → Date format**: MM/DD/YYYY, YYYY-MM-DD
  or D MMM YYYY (14 Jun 2019). Times are 24-hour. A date field that takes a
  month or a year shows it the same way (`06/2019`, `2019`). Every date box
  reads what you type in that pattern (an ISO date like `2019-06-14` works in
  any) and has a calendar button. The choice is kept in this browser only, and
  it changes only what you see: what is stored, the API, exported tables and
  the CLI keep `YYYY-MM-DD`.

## Where next

| To… | Read |
|---|---|
| Make a project and add records | [Your first project](first-project.md) |
| Bring in a spreadsheet or a folder of files | [Import data](../how-to/import-data.md) |
| Work on several computers, or with other people | [Connect to a server](../how-to/set-up-sync.md) |
| Put things right | [Undo a mistake](../how-to/undo-mistakes.md) |
