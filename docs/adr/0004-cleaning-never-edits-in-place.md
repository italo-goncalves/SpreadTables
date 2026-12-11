# Cleaning never edits data in place

Cleaning actions (Similar values, Regroup, text tidy, split and merge, near-duplicate rows,
the validation check) never change existing cells. Each one adds a formula column, either
to the table itself (by default right after the column it cleans) or to a Cleaned table: a
derived table that copies its source and applies a list of cleaning steps, where a step
may replace a column, since the original stays in the source. Data changes in place only
when typed or pasted by hand. So the raw data is always there to compare against, and
every cleaning decision shows up as code in the exported script.

## Considered options

- **Find-and-replace style cleaning, recorded as edits on the source** (as in spreadsheets
  and OpenRefine). Rejected: the original values disappear from the board, and a long edit
  log is a poor record of why values were changed.

## Consequences

- Formula columns may sit anywhere among the columns, not only after the data columns.
- Long value mappings live in small Mapping tables (`from`, `to`) that a lookup uses, so
  they can be read and edited. They are ordinary tables, not calc tables, because keys
  may differ only by case.
