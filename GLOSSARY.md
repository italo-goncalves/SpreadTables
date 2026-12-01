# SpreadTables

A board of linked tables, plots and calc values. These are the words used in the
interface, the docs and the code.

## Table views

**View**:
How a **Table card** is displayed: its **Sort**, **Filters** and formatting. A view never
changes the table's data, the exported script, plots or derived tables.
_Avoid_: layout, display state

**Sort**:
An ordered list of sort keys (column and direction) that orders the rows of a **View**.
_Avoid_: ordering, sort order

**Filter**:
A condition that hides rows from a **View**. A **Column filter** and a **Row filter** can
be active at the same time, and a row is shown only when it passes every one of them.
_Avoid_: query, where clause

**Column filter**:
A **Filter** on one column, built from values, a range, text, or empty / non-empty. A
column has at most one.

**Row filter**:
A **Filter** written as a formula that is true or false for each row, so it can combine
columns and use OR.
_Avoid_: formula filter, custom filter

**Find**:
A search that moves between matching cells among the rows the **View** shows, without
hiding any rows.
_Avoid_: search (when it means filtering)

**Current view as new table**:
The action that turns a **View**'s **Sort** and **Filters** into a derived table card,
with real code in the exported script.
_Avoid_: apply view, materialize
