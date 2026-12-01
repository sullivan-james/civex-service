# Your first project

This page makes a small library catalogue: a collection of books, the fields a
book has, and one book with a photo of its cover. It takes about five minutes.

A **project** holds everything: collections of records, the files attached to
them, and the history of every change. A **collection** is a group of records,
such as the books in a library. A **schema** is the form each record fills in:
for a book, its title, the date you got it and a photo of the cover.

## 1. Make a project

Open civex. The start screen lists the projects you have opened before.

![The civex start screen, with a list of recent projects and buttons to create or open one](../assets/screens/first-project/01-start-screen.png)

1. Click **Create project**.
2. Choose an empty folder for it, or make one, for example `library`.

civex opens the new project at its home page.

![Get started: Start a collection, Add records, Automate the rest](../assets/screens/first-project/02-home.png)

## 2. Start a collection

1. Click **Start a collection** (or **Collections** in the menu on the left),
   then **New collection**.
2. Type a name, `books`, and a description if you like.

    ![The New collection form with the name books](../assets/screens/first-project/03-new-collection.png)

3. Click **Create collection**, then click **books** in the list. (If
   **books** isn't listed yet, reload the page.)

The collection is empty. Before you add a book, tell civex what a book looks
like.

![The empty books collection, asking for a schema first](../assets/screens/first-project/04-empty-collection.png)

## 3. Describe a book

1. Click **New schema…**.
2. Name it `Book` and give it a short description.

    ![The New schema form with the name Book](../assets/screens/first-project/05-new-schema.png)

3. Click **Create schema**, then click **Book** in the list of schemas.
4. Choose the kind of the first field: **Text**.

    ![The kinds of field you can add: text, choice, date, file, a link to another record and more](../assets/screens/first-project/06-field-types.png)

5. Name it `Title` and tick **Required**, so no book can be saved without one.
   Click **Add field**.

    ![The Title field, marked required](../assets/screens/first-project/07-title-field.png)

6. Click **Add field** again and add a **Date** field called `Date acquired`,
   then a **File** field called `Cover`.

A book now has three fields. You can add, rename or reorder fields at any time,
even after you have records.

![The Book schema with three fields: Title, Date acquired and Cover](../assets/screens/first-project/08-fields.png)

## 4. Add a book

1. Go back to the **books** collection (in the menu on the left).

    ![The books collection, ready for its first record](../assets/screens/first-project/09-collection-ready.png)

2. Click **New**, then **New book**.

    ![The New menu: New book, Import spreadsheet](../assets/screens/first-project/10-new-menu.png)

3. Click the dash beside **Title** and type the title. Do the same for **Date
   acquired**.

    ![A blank new book](../assets/screens/first-project/11-new-record-empty.png)

4. Beside **Cover**, click **Add file** and choose a photo of the cover.

    ![The new book with a title, a date and a cover photo](../assets/screens/first-project/12-new-record-filled.png)

5. Click **Add book**. To enter several books in a row, click **Add and add
   another** instead.

The book has its own page. Click the cover's name to open the photo, or
**Replace** to change it.

![The saved book, with its cover attached](../assets/screens/first-project/13-record.png)

## Next

- [Find and edit records](../guides/find-and-edit-records.md): search,
  filter, and change a value.
- Have a spreadsheet already? On a collection, click **New**, then **Import
  spreadsheet**. See [Import data](../how-to/import-data.md).

??? note "From the command line"

    Everything above can also be done in a terminal:

    ```bash
    mkdir library && cd library
    civex init
    civex collection create books -d "Books in the library"
    civex schema create book --label Book -d "One book on the shelves"
    civex schema add-field book title --label Title --type string --required
    civex schema add-field book date_acquired --label "Date acquired" --type date
    civex schema add-field book cover --label Cover --type file
    civex record add --to books --schema book   # asks for each field
    civex serve --open                          # open the app in a browser
    ```

    `civex init` uses PostgreSQL in a container if Docker is running, otherwise
    SQLite; `civex init --sqlite` always picks SQLite. See
    [PostgreSQL](../guides/postgresql.md).

    `civex demo` makes a throwaway project with sample data to click around in,
    and `civex shortcut` puts a shortcut that opens this project on your
    Desktop.
