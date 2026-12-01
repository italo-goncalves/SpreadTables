# Cell formulas only in calc tables

Some models need a different formula in each row: an income statement, or a mass balance
by stream. SpreadTables refers to data rather than to cell addresses, so ordinary tables
keep one rule per column. Formulas for single cells exist only in a separate kind of card,
the calc table. Its rows are named, and its cells are reached by row name and column
(`[amount]@Revenue`, `[balance]@([year] - 1)`), never by position or `A1` address.
Downstream cards treat a calc table as an ordinary table.

## Considered options

- **Cell formulas in any table.** Rejected: it would bring position-based references and
  per-cell rules into tables of millions of rows, where they can't be vectorised and are
  hard to read in the exported script.
- **Column formulas combined with joins and concat.** This still works and is preferred
  where it fits. It becomes awkward when each row of a small model is a different line
  item.
- **Positional row numbers (`@3`).** Rejected: inserting a row would silently change
  what the reference points to. A row's position stays available through `ROWNUM()`,
  but not as an address.

## Consequences

- Recurrences on ordinary tables use `PREV([x], start, by=[group])` inside the formula
  column `[x]`, not cell formulas. It follows the stored row order and is exported as a
  loop.
- Calc tables have a size cap (about 10,000 cells), because each overriding cell is
  exported as its own `df.loc[...]` line.
