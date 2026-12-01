# Find and edit records

This page finds one book in a library of ten, changes it, and shows where the
change is kept. The library has a **books** collection; each book has a title,
an author, a category, a date and a status (On shelf, On loan, Repair, Lost).

## Search

1. In the menu on the left, click the collection, **books**.

    ![The books collection: a search box, a Filter button and the list of books](../assets/screens/find-and-edit/01-books.png)

2. Type a word into **Search book…**. The list keeps only the books that
   contain it, in any field.

    ![Searching for "dark" leaves one book](../assets/screens/find-and-edit/02-search.png)

Clear the box to see every book again.

## Filter

A filter keeps the records whose fields match, for example every book that is
on loan.

1. Click **Filter**.
2. Choose a field, **Status**, then a value, **On loan**.
3. Click **Done**.

The filter shows above the list as **Status is On loan**, and the count says
how many books match. Click **+ Condition** in the filter to add another
condition, or **Save this filter** to keep it for next time. **Clear filters**
shows everything again.

![Three of the ten books are on loan](../assets/screens/find-and-edit/03-filter.png)

To choose which fields the list shows, click **Columns**.

## Open and edit a record

1. Click a book's title to open it.

    ![The Left Hand of Darkness: its author, category, date and status](../assets/screens/find-and-edit/04-record.png)

2. Click the value you want to change. For **Status**, a list of the allowed
   values opens.

    ![Changing Status: a list of the allowed values](../assets/screens/find-and-edit/05-edit-status.png)

3. Choose **On shelf**. The change is saved at once; there is no Save button.

    ![The book, now On shelf](../assets/screens/find-and-edit/06-saved.png)

Press **Esc** while editing to leave a value as it was.

## See what changed

Every change is kept. Click the record's **History** tab to see who changed
what, and when.

![History: the book was created, then its status changed from On loan to On shelf](../assets/screens/find-and-edit/07-history.png)

To see changes across the whole project, click **Activity** in the menu on the
left. To put a value back, see [Undo mistakes](../how-to/undo-mistakes.md).

??? note "From the command line"

    ```bash
    civex record find --in books --search dark          # search
    civex record find --in books --where status="On loan"   # filter
    civex record show <record id>                       # a short prefix will do
    civex record update <record id>                     # asks for each field
    civex history                                       # what changed
    ```
