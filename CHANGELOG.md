# Changelog

Releases are tags on `main`; installers are attached to each GitHub release.

## v0.3.2 (2026-12-31)

### Added
- **Recovery of unsaved boards** (desktop app): after a crash, a power cut or a forced
  shutdown, the next start offers the boards that were not saved. Copies are kept in the
  app's data folder while a board has unsaved changes, and go away when it is saved or closed.

## v0.3.1 (2026-12-31)

### Added
- **Drop files on the window** (desktop app): a data file becomes a new table and a board
  opens in a tab. The file dialog takes a dropped file too.
- **Fill an empty table from a file:** drop the file on it, or use its *Choose file…*
  button. The card keeps its name, place and size; Undo brings the empty table back.
- **Pairs plot:** every pair of the chosen columns, with each column's histogram.
- **PCA** from the table's reshape menu: classical, robust to outlying rows (minimum
  covariance determinant) or robust to single bad cells (principal component pursuit), with
  their settings. Gives a table with the components, and a pairs plot of them with the
  share of variance on the axes and the loadings as labelled arrows.
- **Plot toolbar:** select, pan, zoom to a box, zoom in, zoom out and fit to the data. The
  wheel zooms at the pointer; arrows, `+`, `-` and `0` work on a focused plot.
- **Panels by column:** one panel per value of a column, across, down or wrapped.

### Changed
- Logarithmic axes work for every number axis of every plot type, box plots included.
- Point, line and box plots fit their axes to the data instead of starting at zero.
- Box plot whiskers show on the dark theme.

### Fixed
- A plot with the same column as x and y failed and stayed broken. It now draws, and the
  inspector greys out the x column in the list of y.
- Undo after reloading a table's file left the new rows on screen.
- Closing the desktop app with unsaved boards closed it without a word. It now lists them
  and asks first.
- A card just created stays selected when another card was selected before.
- Renaming a source column no longer breaks the plots, filters, sorts and formulas that use
  the matching column of a derived table.
- A pivot can count a column that is also in its rows or columns, whatever the size of the
  table. One column in both rows and columns gets a clear message, not a pandas error.

## v0.3.0 (2026-12-11)

### Added
- **Column tools in the format bar:** every action of the column menu has its own button:
  sort ascending, descending, by several columns and clear; filter; rename; insert left
  and right; formula column; conditional format; count duplicates; clean; fit
  distributions; statistics; delete. The bar wraps onto a second line on narrow cards.
- **Sort by several columns:** a small box to choose the columns, their order and the
  direction of each, also in the column menu.
- **Long descriptions for board functions,** in Markdown, under the one-line description:
  double-click to edit, click outside to see it rendered. Clicking a board function in
  Formula functions (F1) opens it.
- **Arrow highlight:** hovering a card highlights its arrows; hovering an arrow or its
  label highlights that arrow.

### Changed
- The solver objective is chosen in two steps: a calc card, then one of its values.

### Fixed
- A plot that lost a column now draws again when Undo brings the column back.
- Number formats (%, 1,000, 1e3, decimals) show on every visible row at once, not only on
  rows loaded later.

## v0.2.0 (2026-12-11)

### Added
- **Number formats and validation:** a format bar for selected columns (decimals, percent,
  thousands, scientific, a unit, the column type) and validation rules (allowed values, a
  range, required) checked on typing, pasting and fill down.
- **Reload** a source table from its file, keeping the edits that still fit.
- **Cleaning:** a column profile that points at problems and the fix for each, Similar
  values with Mapping tables, and Cleaned tables of steps that can be switched off,
  reordered and deleted. New functions SQUISH, UNACCENT, PROPER, REGEXREPLACE, NUMBER,
  LUMP and LUMPMIN.
- **Exploration:** number ranges and date periods as group-by and pivot keys, drill-down
  from a summary row to its source rows, and plot selections that filter linked tables.
- **Number tiles** that show a calc value large on the board, and **text cards** of notes
  in Markdown (raw HTML shown as text, links only to web or mail addresses).
- **Distributions:** density, cumulative and quantile functions for 17 families; Sample
  tables with seeded draws, bootstrap resamples and imposed rank correlation.
- **Simulations:** Monte Carlo runs, sweeps and bootstraps of part of the board, one result
  row per run, exported as a function and a loop.
- **Fitting distributions** to columns by maximum likelihood, ranked by AIC, with a
  Kolmogorov-Smirnov test, density and Q-Q plots.
- **Log plot axes**, calc-table formula columns grouped by their references, and a solver
  that splits a sum objective into independent parts.
- **Stop** for long runs: the status bar shows a running solver, simulation or import after
  a second, with its time and a Stop button. A stopped solver keeps the best values found;
  a stopped import adds no table.
- **Board:** a magnet button under the zoom controls turns grid snapping on and off, and a
  resized card's edges end on grid lines. Shift+click picks several cards to move together.
- **Restart kernel** button in the status bar when the kernel stops (desktop app).
- Samples: penguins, a messy copy for cleaning, Titanic, Old Faithful, exploration,
  simulation and particle size distribution boards.

### Changed
- Formula boxes grow with their text up to 10 lines, then scroll; the pandas translation is
  gone, and an error has a "Show where" link. Formula dialogs are wider.
- The side panel can be resized from its left edge; the width is remembered.
- Dialogs take the keyboard focus, keep Tab inside, close on Esc, confirm with Enter, and
  give focus back when closed. A drag that ends outside a dialog no longer closes it.
- Number fields accept a decimal comma (`2,5`), can be cleared and retyped, and show units.
- Error notices stay until dismissed; notices pause while the pointer is on them.
- Menus work with the arrow keys; focused controls show a visible ring.
- The toolbar drops its labels when the interface size makes it too narrow, not only in
  narrow windows.

### Fixed
- Closing the import dialog while a file was read no longer adds the table afterwards.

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
