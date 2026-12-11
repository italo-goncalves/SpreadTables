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

**Number format**:
How a **Column**'s numbers are shown: decimals, percent, thousands separator, scientific
notation, a unit. Part of the **View**; it never changes the values.
_Avoid_: display format, number style

**Linked filter**:
A **Filter** set by selecting points or bars in a plot, applied to the views of the plot's
table and of the tables derived from it.
_Avoid_: brushing, cross-filter, slicer

**Drill-down**:
Showing the source **Rows** behind one cell of a pivot or group-by, or one bar of a plot,
as a filtered **View** of the source table.
_Avoid_: drill-through, details

**Current view as new table**:
The action that turns a **View**'s **Sort** and **Filters** into a derived table card,
with real code in the exported script.
_Avoid_: apply view, materialize

## Data entry and cleaning

**Validation rule**:
What a **Column** of a table you type into may hold: a list of allowed values, a range, or
"required". Typing and pasting are checked against it, and it can be run as a check on
imported data.
_Avoid_: constraint, data validation (for the rule itself)

**Reload**:
Reading a source table's file again with the same import options, keeping the edits that
still apply and recomputing everything derived from it.
_Avoid_: refresh, re-import

**Column profile**:
The summary of one **Column** that points at problems: empty values, values of the wrong
type, unusual lengths or patterns, and outliers.
_Avoid_: column statistics (for the problem summary)

**Similar values**:
Text values of one **Column** that are probably the same thing written differently
(`"North"`, `" north"`, `"N."`), grouped so that one spelling stands for all of them in a
new **Column**.
_Avoid_: clusters, fuzzy matches

**Cleaned table**:
A derived table that copies its source and applies a list of **Cleaning steps**; the
source keeps its original values.
_Avoid_: query, staging table, clean copy

**Cleaning step**:
One change made by a **Cleaned table**: a cleaned **Column** (added, or replacing the one
it cleans) or rows removed (near-duplicates, rows breaking a **Validation rule**).
_Avoid_: applied step, transformation

**Mapping table**:
A small table of `from` and `to` values that a cleaned **Column** looks its values up in,
for **Similar values** and merged categories. It lists every value, the unchanged ones
mapped to themselves, so a value it does not list is new.
_Avoid_: lookup table, dictionary, recode table

**Regroup**:
Giving rare or chosen categories of a **Column** a shared name (such as "Other") in a new
**Column**; the original stays as it was.
_Avoid_: lump, bucket, collapse

**Bin**:
A range of numbers or a period of dates (month, quarter, year) used as a group in a
group-by or pivot, instead of each separate value.
_Avoid_: bucket, interval

## Simulation

**Sample table**:
A derived table of random draws: each **Column** follows a distribution, or the rows are
drawn with replacement from another table (a bootstrap resample). It has a seed, so the
same draws come back until it is redrawn. Random draws exist nowhere else.
_Avoid_: random table, Monte Carlo table

**Simulation**:
A card that runs part of the board once for each **Row** of a **Driver table**: it sets
chosen inputs from that row, recomputes, and records chosen calc values, one result row
per run.
_Avoid_: sweep, data table (in the Excel sense), scenario

**Driver table**:
The table whose **Rows** a **Simulation** runs through: a **Sample table**, a grid of
parameter values, or a list of replicate numbers.
_Avoid_: input table, design table

## Presentation

**Number tile**:
A calc value shown on the board as a large number in its own card.
_Avoid_: KPI card, big number

**Text card**:
A card of formatted notes that sits on the board next to the work it describes.
_Avoid_: note, comment, markdown card

