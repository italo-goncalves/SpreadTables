# Changelog

Releases are tags on `main`; installers are attached to each GitHub release.

## v0.1.3 (2026-12-01)

### Added
- **Calc tables:** small tables with named rows where any cell can have its own formula,
  reached by row name as `[amount]@Revenue` or `[balance]@([year] - 1)`. Cells are
  computed one at a time with loop checks; a value typed over a column formula overrides
  it; shared cell formulas can be turned into the column's formula. New calc table and
  Copy as calc table; the solver changes their plain cells; script export reproduces them.
- **PREV:** `PREV([balance], 0) + [in] - [out]` gives a formula column its own value in the
  row before, for running balances and other recurrences (with `by=[group]`).
- **Function help:** every formula function has a syntax line, a description and an
  example, shown on hover in the formula editor and on a Formula functions page (toolbar
  `?`, F1); `docs/functions.md` is generated from the same text.
- **Table navigation:** a sort toggle in each header, filters from selected cells, a row
  filter formula, and Find (`Ctrl F`).
- **Delete key** deletes the selected card, with Undo in the notice.

### Changed
- The board zooms in fixed levels (10% to 200%) and redraws tables, plots, card titles and
  icons sharply at each one.
- One **interface size** setting (80–150%) replaces the separate table and panel font sizes.
- Lineage arrows join the nearest sides of their cards instead of always running right
  to left.
- Clicking outside a field being edited on a card ends the edit and keeps the change;
  menus close on any click outside them.
- In windows narrower than 1180 px the toolbar shows icons only.

### Fixed
- Formula conditional formats kept working only until the board was next refreshed.
- Autocomplete in calc tables now offers every column.

## v0.1.2 and earlier

See the GitHub releases and the git history.
