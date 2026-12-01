# SpreadTables

A board of linked tables, plots and calc values. These are the words used in the
interface, the docs and the code.

## Tables and formulas

**Row**:
One record of a table, holding one value for each **Column**. A row has no address:
formulas reach other rows through columns, with aggregates, lookups and window
**Functions**, or, in a **Calc table**, through its **Row name**.
_Avoid_: record, line

**Column**:
A named, typed sequence of values, one for each **Row** of its table. It is either a data
column, whose values are typed in or imported, or a **Formula column**.
_Avoid_: field, variable

**Cell**:
The value of one **Column** in one **Row**. Cells can be edited directly. Only in a
**Calc table** can a formula refer to a single cell, and then by its row's name and its
column: SpreadTables has no `A1`-style references.
_Avoid_: field

**Formula column**:
A **Column** whose values come from one formula applied to every **Row** of its table.
_Avoid_: column formula, computed column, calculated field

**Calc table**:
A small table whose **Rows** are named and whose **Cells** may each have their own
formula, for models where each row is a different line item. Downstream it is used like
any other table.
_Avoid_: sheet, model table, worksheet

**Row name**:
The unique text or number that identifies a **Row** of a **Calc table**, so that formulas
can reach its **Cells** by name rather than by position.
_Avoid_: row index, row number, row address

**Override**:
A value or formula given to one **Cell** of a **Calc table**, replacing what its
column's formula would give that cell.
_Avoid_: exception, manual value

**Function**:
A named operation used in formulas, written in upper case and followed by its
**Arguments** in parentheses. It is either built in or a **Board function**.
_Avoid_: formula (for the function itself), macro

**Argument**:
A value passed to a **Function** inside its parentheses, given by position or by name
(`by=[group]`).
_Avoid_: parameter (when it means the value passed in)

**Board function**:
A **Function** defined on the board from a formula with named parameters, usable in any
formula on that board.
_Avoid_: custom function, user function, UDF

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
