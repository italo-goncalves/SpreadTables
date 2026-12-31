# Build notes

Decisions and gaps filled while building the prototype from [SPEC.md](SPEC.md), started
2026-11-22. Each entry says what was decided and why. Where the build differs from the
spec, the spec is not yet updated; this file is the record.

## Architecture

- **No Jupyter wire protocol (yet).** The spec proposed ipykernel with a Jupyter comm.
  The prototype runs its own Python process instead: an IPython `InteractiveShell` plus
  a small framed protocol over stdin/stdout (desktop) or a WebSocket (browser development).
  Reasons: no ZeroMQ in Rust, one less moving part, and the frame format (JSON header +
  binary buffers) is the same idea as a comm message, so switching to ipykernel later only
  changes the transport. Interrupting a long computation is therefore not implemented.
  The IPython shell is real: the **Python console** (toolbar, or `Ctrl K` → *Python
  console*) runs code in it, with every table available as a DataFrame variable.
- **Two transports, one protocol.** `python -m spreadtables_kernel` speaks
  length-prefixed frames on stdio; `--ws PORT` speaks the same frames over a WebSocket.
  The front end picks the transport automatically (Tauri or browser). This makes it
  possible to develop and test the UI in a plain browser.
- **Dependency graph per column, not per card.** The spec's card-level DAG cannot express
  a very common case: a formula column that compares against a calc value computed from
  the same table (`[mpg] > {mean mpg}`, where `mean mpg = MEAN(mpg[mpg])`). Recompute now
  works on nodes: each table's base data, each formula column, each calc value, and a
  final "card" node. Loops are still detected and refused with the names involved.
- **Arrow carries display strings.** Viewports are Arrow IPC batches, but cell values are
  formatted in the kernel (numbers to six significant digits, dates as ISO). This keeps
  the grid simple and identical in both themes; raw values never need to reach the UI for
  display. Conditional formats travel as extra Arrow columns (`__bg_<col>`, `__bar_<col>`).

## Data and types

- **pandas 3 default dtypes**, not `dtype_backend="pyarrow"` everywhere: text columns are
  pandas 3's Arrow-backed `str`; numbers stay NumPy so formulas can use NumPy functions
  without surprises. Integer columns that gain missing values become nullable `Int64`.
- **Stable row labels.** Source tables get a hidden `_row` index at import. Edits use it.
  Derived tables are re-indexed `0..n-1` after each recompute.
- **Inserting rows** is written as
  `df = pd.concat([df.iloc[:p], new_rows, df.iloc[p:]])` rather than keeping a separate
  order list, so the exported code reproduces the order exactly.
- **Edit blocks** up to 24 cells are written inline in the code (`df.loc[...] = [...]`);
  larger blocks are assigned from a `block_<n>` variable defined just above. In the board
  file all edit values are stored inline in `board.json` (the spec's Parquet blocks for
  large pastes are not implemented).
- **Undo vs revert.** Undo restores the board state per command. Revert (Changes panel)
  appends an inverse entry, so the log stays append-only. Deleting rows or columns and
  changing types can be undone but not reverted later (their old data is kept in memory
  only, not in the file).
- **Sort and filter are view state** and do not change the data or the exported code.
  *Current view as new table* turns them into a derived table with real code.
- **Moving and resizing cards** are not undoable (they would flood the undo stack).

## Formula language

- Implemented as specified: brackets for columns, bare or braced board names, UPPERCASE
  functions, lowercase keywords, `??`, `&`, `in (...)`, `by=` for grouped aggregates and
  window functions. The Python and TypeScript lexers share one fixture file.
- **Columns of another table** are used inside an aggregate or `LOOKUP`, or, when that
  table has exactly one row, as a single value (SPEC 7.7, added for parameter tables
  and the solver). Using a longer column element-wise fails when the formula runs, with
  a message that says so.
- `WEEKDAY` is ISO (Monday = 1). `MID`, `SPLIT` are 1-based like spreadsheets.
  `COUNT` counts non-missing values, `COUNTA` counts rows.
- Static type checking is limited to syntax, names and arity; type errors (for example
  `UPPER` on a number column) are reported when the formula runs, on the column.

## Interface

- **Click a header** selects the column (inspector shows its statistics and type).
  Sorting has its own target: a toggle just left of the header's ⋯ (an arrow, faint on
  hover), which cycles ascending → descending → off and replaces the sort; Shift adds the
  column as the next key or flips it. It is also in the header menu and the inspector.
- **Filtering from cells** (right-click) asks the kernel to read the cells' raw values, so
  a rounded display never filters the wrong value. "Exclude" narrows an existing value
  filter, otherwise it adds an "all except" value filter (`exclude: true`), which stays
  short however many distinct values the column has.
- **Row filter:** one formula per card, stored in the view with its AST (like formula
  conditional formats) and re-rendered after column renames. A missing result counts as
  false. When it fails or is not true/false it is kept, marked broken, and hides nothing.
  *Current view as new table* evaluates it in the board (it needs the formula namespace)
  and writes it into the recipe's code.
- **Find** searches in the kernel, in row chunks of about 300,000 cells requested one by
  one, so the bar shows progress and Stop just stops asking. Matches are kept as flat cell
  numbers in view order and stepped with a binary search. The grid highlights matches on
  screen itself, from the same displayed text. A plain query with a character a number,
  bool or date column can never display skips formatting that column; 2M rows × 3 columns
  took 3.8 s before that and 0.7 s after for a text query. Glide's own search (which only
  sees loaded rows) is off.
- **Dialog choices are remembered until the app closes** (`app/src/remember.ts`), never
  saved: options per dialog kind, column choices per board and card (cleaned against the
  table's current columns). Editing an existing recipe or formula starts from it instead.
  Import remembers sheet and delimiter per file, since another file's delimiter is no guide.
- **Column statistics** are drawn inside the header (sparkline histogram or top-value
  bars, unique and missing counts), toggled per card with the bars icon.
- **Lineage highlighting** works both ways: hovering a plot series highlights its source
  columns in orange; selecting a column glows every plot card that uses it. Selecting a
  card brightens its lineage edges and outlines connected cards.
- **Pinning calc values as big tiles** was not built; calc cards show name, formula and
  value.
- Board zoom goes up to 2× and stays sharp: see "Zoom levels, interface size, Delete key"
  below (it used to stop at 1.6×, with canvas grids going soft above 1.0).
- Both builds use the same in-app file dialog (folder listings come from the kernel), so
  they look and behave alike; the desktop build also accepts files dragged onto the window.
  The dialog has places (Home, Desktop, Documents, Downloads, Samples, Computer),
  recent files, back/forward/up, clickable breadcrumbs, a typed path (`Ctrl L`), search,
  sortable columns, "All files" and "Hidden" toggles, keyboard navigation, and an
  overwrite check when saving.
- **Several clients, one kernel.** In WebSocket mode the kernel answers each request on
  the connection that sent it and sends events to every connection. (It used to send all
  replies to the newest connection, which left a second tab, or a page after a hot
  reload, waiting forever; the empty Open dialog was this bug.)

## Board, layout and preferences (2026-11-22, later)

- **Zoom acts on the board only.** Ctrl/⌘ + wheel and touchpad pinch are caught for the
  whole window: over the board (cards included) they zoom around the pointer; elsewhere
  they do nothing, so the interface itself never scales. `Ctrl +`, `Ctrl −`, `Ctrl 0` zoom
  the board too. The zoom level shows in the status bar (click for 100%).
  On Linux, WebKitGTK handles a touchpad pinch itself (as page zoom) and never passes it
  to the page, so the desktop shell attaches a GTK zoom gesture to the web view's parent
  in the capture phase, claims the pinch and forwards its scale to the board.
- **Arrange** (toolbar, `Shift L`, palette) runs a layered layout of the lineage graph:
  cycles from formula links are broken, cards are layered by longest path with sources
  pulled next to their children, long links get dummy nodes, layers are ordered by
  barycentre sweeps plus adjacent swaps (keeping the ordering with fewest crossings), and
  cards sit near the average height of their neighbours. Unconnected groups are stacked,
  lone cards go in a row underneath. It is one undo step. Code: `app/src/layout.ts`.
- **Resizing** works on every card from any edge or corner; handles appear on hover. A
  resize is not an undo step, like moving.
- **Preferences** (`Ctrl ,`, gear icon): theme, interface size, significant digits for
  decimals (applied by the kernel when formatting), column statistics on by default,
  minimap, snap to grid, zoom speed. Stored in the web view's local storage. (The table
  and side-panel font sizes were replaced by the interface size on 2026-12-01.)
- **Window icon on GNOME/Wayland.** The shell matches a window to a desktop entry by
  app id. Tauri now sets the GTK app id to the identifier `org.spreadtables.SpreadTables`,
  the .deb's desktop entry carries `StartupWMClass=org.spreadtables.SpreadTables`, and for
  development `app/scripts/dev-desktop-entry.sh` installs a hidden entry in
  `~/.local/share/applications` pointing at the icon.

## Environment

- Tested with Python 3.14, pandas 3.1.1, pyarrow 26, IPython 9.18, React 18.3,
  @xyflow/react 13, Glide Data Grid 6.0.3, Vega-Lite 6, Tauri 2.
- Desktop start-up looks for Python in this order: `SPREADTABLES_PYTHON`; the repository's
  `kernel/.venv` (development); `<app data>/env`, created with **uv** on first run from the
  bundled `pyproject.toml`. uv is not bundled; it must be on `PATH` or in `~/.local/bin`.

## Measured performance

Browser build, kernel over WebSocket, on this machine (8 cores), with a generated
5,000,000-row × 5-column CSV (152 MB):

| Operation | Time |
|---|---|
| Import (pyarrow CSV reader) | 0.3–0.6 s |
| First viewport (200 rows) | 43 ms |
| First viewport after sorting by a number column | 0.95–1.7 s (sort computed once, then cached) |
| Viewport deep in the sorted table | 30 ms |
| Cell edit (command round trip) | 8–12 ms |
| Sorted viewport after an edit outside the sort column | 11 ms (order kept) |
| Add a formula column over 5M rows | 48 ms |
| Group-by over 5M rows (recomputed live after each edit) | about 1 s |

The view order is recomputed only when an edit touches a sort or filter column, or rows
are added or removed.

## Desktop build status

- `npx tauri dev` was run: the shell started the kernel from `kernel/.venv` over stdio
  and the interface connected through the raw IPC channel.
- `npx tauri build --bundles deb` produces `SpreadTables_0.1.0_amd64.deb` (2.6 MB) with the
  kernel package under `/usr/lib/SpreadTables/kernel`. The bundle copies `__pycache__`
  folders too (harmless).
- **Not verified:** the first-run setup on a machine without the repository (the app
  creates `<app data>/env` with uv). On this machine the built binary finds the repository's
  `kernel/.venv` first, because its path is compiled in for development.
- The .deb was not installed (that needs sudo).

## Debugging round (2026-11-22)

A click-everything pass, partly by hand and partly with `app/src/dev/smoke.ts` (a dev-only
script that opens every card, menu, dialog, plot type and preference and reports errors;
run it from the browser console of the dev build). Fixed:

- **Blank screen on clicking a plot**: the plot inspector read store values that were new
  arrays on every render, which looped until React gave up. Error boundaries now keep any
  failure inside its card, panel or dialog, with a *Try again* button.
- Box and heatmap plots with several series failed (hover selection on a mark that cannot
  carry one).
- Pointing a plot at another table kept the old table's columns; they are now matched by
  name, with sensible defaults otherwise.
- Changing a number column to true/false failed; one `to_bool` helper now does it in the
  kernel and in exported scripts.
- Editing rows that were deleted meanwhile, and runtime formula errors, now give plain
  messages instead of pandas exceptions.
- Reshape and format dialogs keep their button disabled, with a hint, until required
  fields are filled.
- Lineage edges no longer draw over other cards when their card is selected.
- Excel imports are named after the chosen sheet; the Python console no longer prints
  results twice.

Pasting from the system clipboard was checked by hand in the desktop app (the test
browser blocks clipboard writes); copy and paste use Glide's own handlers.

## Board functions, solver and .stb (2026-11-22, evening)

- **File extension:** boards are saved as `.stb`; `.spreadtables` files still open and
  keep their extension when saved. `samples/demo.spreadtables` became `samples/demo.stb`.
- **Board functions** (SPEC 7.6) are inlined by the compiler rather than defined as
  Python functions. This keeps result types exact (a function of scalars stays a
  scalar) and exported scripts self-contained; the cost is that an argument used twice
  in a body is computed twice. Names are stored in UPPERCASE because the lexer reads
  any word followed by `(` as a function.
- **Solver** (SPEC 8.2) uses SciPy, now a kernel dependency. It runs on the kernel
  thread, so the interface waits for it (progress shows on the objective's card and in
  the dialog); the time limit (60 s by default) bounds that. Up to 2,000 cells.
- **Gradient methods and symmetric starts:** with the flotation spreadsheet's starting
  values (all 0.5), the Kelsall model has kf = ks, a saddle point where the gradient in
  φ is exactly zero, so a gradient solver (Excel's GRG too) never moves φ. The converted
  board starts kf = 1 and ks = 0.1.
- **Separable objectives:** fitting all five models at once through the sum of their
  RMSEs stalled (gamma stopped at RMSE 0.0132 instead of 0.0049) because the Kelsall
  RMSE reaches zero, where the square root has a kink. Solving each term of a sum on its
  own (SPEC 8.2) found the best fit in 1,208 tries and 4 s instead of 4,700 tries and
  20 s.
- **Converted spreadsheet:** `kernel/scripts/make_flotation.py` turns
  `cinética de flotação.xlsx` (data, five models drawn as equation pictures, Solver
  cost cell) into `samples/cinética de flotação.stb`: data table, five one-row
  parameter tables, five board functions, an RMSE calc card with the cost function, the
  0 to 30 min comparison table and plot, and a saved solver setup. Parameters start at
  the sheet's 0.5 (Kelsall as above); press Solve. Fitted: classical R∞ 0.796, k 0.515;
  Klimpel 0.874, 1.073; Kelsall R∞ 1, φ 0.286, kf 0.6, ks 0.0305 (RMSE ≈ 0: the data
  look generated from this model); gamma 0.825, λ 5.71, P 3.23; mixed 0.922, k 1.60.
- **Tabs:** one kernel holds several boards; requests act on the active one, and
  `switch_board`, `new_board`, `open_board` (new tab, or the tab already showing that
  file, or the current tab when it is an empty untitled board) and `close_board` manage
  them. Board meta carries `board_id` and `tabs`. Each board keeps its own undo history;
  the interface keeps each tab's selection, statistics toggles and view. The IPython
  console shares one namespace, refreshed with the active board's tables on a switch.
  Keys: Ctrl N new board, Ctrl W close, Ctrl Tab / Ctrl PgDn next (browsers keep some of
  these; the desktop app gets them all).
- **Command line and single instance:** `spreadtables a.stb b.stb` opens each file in a
  tab once the kernel is up (data files are imported instead). A second launch hands
  its files to the running window (tauri-plugin-single-instance) and exits. In
  development: `npx tauri dev -- -- /absolute/path.stb` (cargo runs in `src-tauri/`).
  The kernel logs `opened <path>` to stderr.
- **File type:** `application/x-spreadtables` for `*.stb` (and `*.spreadtables`), a zip
  subclass, defined in `app/src-tauri/mime/spreadtables.xml`. The .deb installs it and
  an icon; `app/scripts/dev-desktop-entry.sh` installs it for the current user and makes
  the development build the default app, so double-clicking a board opens it in a tab
  while `tauri dev` runs. `.stb` is also an AutoCAD plot style extension; the glob
  weight is low so an installed AutoCAD type would win.
- **Line plots** can draw chosen series as points only (measured data next to curves).
- **Disabled primary buttons** looked enabled (only the text colour changed); they are
  now dimmed.

## Windows (2026-11-23)

- **Release:** `.github/workflows/release.yml` builds an NSIS installer on
  `windows-latest` and a `.deb` and AppImage on `ubuntu-22.04` (oldest supported glibc
  for the AppImage), and attaches them to a GitHub release when a `v*` tag is pushed
  (run by hand, it keeps them as build artifacts instead). `tauri.windows.conf.json`
  adds the `.ico`, a per-user install and the WebView2 bootstrapper. The workflow
  downloads the latest uv and ships it next to the app's executable as `spreadtables-uv` (`externalBin`, set
  in `app/src-tauri/release/*.conf.json` so development builds don't need it); the .deb
  no longer depends on the system Python.
- **First start:** the shell finds the bundled uv, which creates the environment in
  `%APPDATA%\org.spreadtables.SpreadTables\env`, downloading a Python 3.12 build when the
  system has none, and installs the kernel's packages from the bundled pyproject.
- **Processes** are started with `CREATE_NO_WINDOW`, so no console windows appear. The
  kernel puts its stdin and stdout in binary mode on Windows (no `\r\n` translation)
  and writes each frame in full.
- **Paths:** the kernel sends paths with forward slashes on every system
  (`C:/Users/…`); the file dialog lists drives as places and builds breadcrumbs from
  the drive (`app/src/paths.ts`).
- **Not verified:** nothing here has run on Windows yet; the first workflow run is the
  first Windows build. The installer is unsigned (SmartScreen warns).

## Zoom levels, interface size, Delete key (2026-12-01)

- **Zoom levels.** The board zooms between fixed levels: 10, 25, 33, 50, 67, 75, 90, 100,
  110, 125, 150, 175 and 200%. A wheel notch, `Ctrl +` / `Ctrl −` and the + / − buttons
  move one level; a touchpad swipe has to scroll about half a notch per level; a pinch
  snaps to the level nearest its scale. Fitting the board picks the largest level that
  shows every card (at most 100%). The minimap no longer zooms.
- **Why it was blurry.** The board scales cards with a CSS transform. DOM text is laid
  out again at the new size, but the table grids and Vega plots are canvases drawn at the
  screen's pixel ratio, so above 100% the transform stretched their bitmaps.
  `app/src/zoom.ts` now makes `window.devicePixelRatio` report the screen's ratio × the
  zoom level (never less than the screen's ratio), and grids and plots redraw when the
  level changes: the grid through a new theme object, Vega by rebuilding its renderer
  (`_resetRenderer`, a private method, because Vega resizes its canvas only when the
  plot's size changes). The grid rounds the ratio up, so on a 1× screen every level above
  100% draws at 2×.
- **Card titles and icons** were still soft when zoomed in on the desktop app: WebKitGTK
  puts the board in a GPU layer (it contains canvases) and draws that layer at 100%, so
  React Flow's `scale()` transform stretched every card's DOM text and icons. The board now
  draws its zoom with CSS `zoom` on the viewport (`ViewportZoom` in `Board.tsx` sets CSS
  variables, `styles.css` replaces the transform), which lays the cards out again at the
  zoomed size. React Flow's own transform, used for pointer and drag maths, is unchanged;
  WebKitGTK 2.52 and Chromium report the same element geometry under `zoom` as under
  `scale()`. Checked by snapshotting the app in a WebKitGTK view at 50, 125 and 200%.
- **Interface size** (Preferences; palette: Larger / Smaller interface, Interface size
  100%): 80–150%, for text and layout of the whole app, tables included. The desktop app
  zooms its web view (`Webview.setZoom`, permission `core:webview:allow-set-webview-zoom`),
  which lays everything out again, so it stays sharp; a plain browser gets CSS `zoom` on
  the page. The pixel-ratio override multiplies by the interface size too.
- **Delete key** deletes the selected card at once, with an Undo button in the toast
  (`Ctrl Z` works too); the card menus still ask first. When a table's grid has the
  focus, Delete clears cells as before. Clicking a card's header now selects the card:
  the header is the drag handle, so the card's own mousedown never saw those clicks.
- **Not verified:** the desktop web view zoom and the WebKitGTK pixel ratio were checked
  only in the browser build (Chromium).

## Calc tables and PREV (2026-12-01)

Design in SPEC 7.8 and 8.3, the decision in `docs/adr/0001-cell-formulas-only-in-calc-tables.md`,
terms in `GLOSSARY.md`.

- **Calc tables are source tables** with a `calc` record: the row-name column and the cells
  with their own formula or value. Everything for tables (views, plots, reshapes, edits,
  undo, save) works on them unchanged. Row names are checked for uniqueness on every edit
  (text ignores case; `2025` and `2025.0` are the same name).
- **Evaluated one cell at a time** (`calctable.py`): each cell is computed when first
  needed and remembered, with loop detection per cell, so an opening balance can use last
  year's closing balance in another column. Column formulas run per row there too
  (cheap: at most 10,000 cells). On the board's dependency graph a calc table is one
  node, so a calc value that both uses a calc table and is used by it is reported as a
  loop even when no cell would actually loop.
- **Literal row names are stored as row labels** in the formula, so renaming a row
  rewrites every formula, and deleting a row that a formula names is refused.
- **PREV** compiles to `scan(len(df), lambda i, prev: …, lambda i: start, groups, index)`;
  columns are turned into arrays once before the loop and aggregates (`SUM([x])`) are
  computed once. Timings on 1,000,000 rows: `PREV([b], 0) + [in]` 0.6 s;
  `MAX(PREV([b], 0) * 0.9 + [in], 0)` 1.9 s; with `by=` and `SUM` 0.9 s.
- **IF in one row** (PREV and calc tables) treats a missing condition as false
  (`is_true`), as whole-column IF already did.
- **Toolbar:** below 1180 px wide, its text buttons show only their icons; with the new
  Calc table button the labels no longer fitted a 1024 px window.
- **Checked in the browser build:** creating a calc table, typing a cell formula, value
  overrides, the loop error, the suggestion and its button, Copy as calc table.

## Editing, arrows and function help (2026-12-01)

- **Clicking outside ends an edit.** The board's pan and drag handlers cancel the
  browser's focus change, so a card title, a calc value's formula or any field on a card
  kept the focus when the board was clicked. The board wrapper now blurs the focused field
  on any pointer-down outside it; editors opened in place keep what was typed (card
  titles and calc formulas save, as Enter does; Escape still discards). A blur caused by
  switching windows does not end the edit. Menus close on a pointer-down anywhere outside
  them, listened for in the capture phase because the board stops those events bubbling.
- **Arrows join the nearest sides.** Each lineage arrow leaves from the middle of one side
  of its source card and enters the middle of one side of its target, chosen to make it
  shortest (`edgeSides.ts`), never through a side facing away; overlapping cards fall
  back to right-to-left. Arrows may pass behind a card between the two.
- **Function help** lives in `function_docs.py` and reaches the app in the kernel's hello
  reply. Opening the help page from a dialog (the formula column dialog) returns to that
  dialog when the page closes.

## Phase 1: busy spinner, format bar, number formats, validation (2026-12-01)

- **Busy spinner:** the store counts work in flight per card (`busy`, `trackBusy`). A
  command marks the cards it names and everything downstream of them on the board's edges
  (undo, redo and commands naming no card mark every card); grid row fetches and plot data
  mark their own card. `useBusy` turns on only after 150 ms. Moving and resizing cards
  never spin.
- **Number formats** are view state (`view.numfmt`), applied where cells are turned into
  text in the kernel, so Find matches what is shown. Halves round away from zero
  (0.125 → 0.13), as in spreadsheets, unlike Python's own formatting.
- **Validation rules** live on the table (`rules`, saved with it), checked by typing,
  pasting, fill down and calc-table edits before anything is written; a pasted block with
  one bad value writes nothing. Text values match ignoring case. Columns with allowed
  values edit through a short list (`ChoiceEditor`, Glide's `provideEditor`).
- **Datasets:** Palmer Penguins, Titanic and Old Faithful added to `samples/` (sources and
  licences in `samples/README.md`); `samples/penguins.stb` shows formats and rules and is
  built by `kernel/scripts/make_samples.py`.

## Phase 2: Reload (2026-12-01)

- **Reload** (card menu, inspector, palette) is an undoable command that reads the file
  again with the stored import options; a bare file name is looked for next to the board
  file, as in the sample boards.
- **Rows keep their labels by position**; rows beyond the old length get unused labels, so
  they never collide with rows inserted by hand. Columns keep their ids by name, so
  formulas, formats and rules survive.
- **A cell edit is replayed only where the cell still holds the value it had before the
  edit** (its recorded `prev`); otherwise, and for any edit that fails, it is left out and
  listed in the message. This catches a file whose rows moved, though not a file whose
  rows moved and kept the same values in the edited cells.

## Phase 3: cleaning (2026-12-01)

- **Nothing is cleaned in place** (ADR 0004). `clean_column` adds a formula column right
  after the column it cleans, or a step to a **Cleaned table** (a derived table, recipe op
  `clean`, whose steps run in `cleaning.py`). A step's formula names columns as they are at
  that step, by name, so a step naming a column the source renamed shows a warning and the
  table still computes. Steps can be switched off, reordered and deleted; each reports how
  many values changed or rows it removed (text read as numbers counts only values that
  were not already that number).
- **Formula columns may sit anywhere** (`after`), and may use any other column of their
  table; loops are refused by the board's dependency order, as before.
- **Mapping tables** are ordinary tables, not calc tables, because keys may differ only by
  case (`gentoo`, `Gentoo`). They list every value of the column, unchanged ones mapped to
  themselves, so the profile can point at values a mapping does not cover (new spellings
  after a Reload) and add them.
- **Similar values** group by a fold (no case, accents, punctuation, extra spaces) and, for
  spelling, an edit distance of 1 to 3 by length between folded values that start with the
  same letter, compared pairwise among up to 3,000 distinct values. On auto-mpg it finds
  exactly chevroelt, toyouta, vokswagen and maxda; chevy, vw and mercedes are merged by
  hand.
- **New functions:** `SQUISH UNACCENT PROPER REGEXREPLACE NUMBER LUMP LUMPMIN`.
- **Samples:** `samples/penguins_messy.csv` (made by `kernel/scripts/make_messy.py`, fixed
  seed) and `samples/cleaning.stb`, whose Cleaned table gives back the real penguin counts
  (344 birds; Adelie 152, Gentoo 124, Chinstrap 68).

## Phase 4: exploration (2026-12-01)

- **Bins** are part of group-by and pivot recipes (`bins`: width, about N ranges with a
  round width, or a date period). A number key becomes "x from" and, in a group-by, "x to";
  a date key becomes "x (month)" holding the period's start. Each width gets its own
  script variable (`w1`, `w2`). Pivot labels that are whole numbers drop the ".0".
- **Drill-down** (a group-by or pivot row's menu, Show source rows) replaces the source
  table's column filters with the key values of that row (a bin: its range, the upper end
  left out, a new `below` flag of range filters) and selects the source.
- **Linked filters:** dragging a box over a point, line or area plot, or clicking a bar,
  sets range or value filters on the plot's table and on tables derived from it that have
  the same column names; `view.linked` marks them so the chip (or an empty selection)
  clears them together. Plots always show their table's full data, so a selection never
  feeds back into the plot that made it. Aggregated y values are never filtered on.
- **Testing note:** Vega starts a box only after the pointer has moved over the plot, as
  a real mouse does; synthetic events must send a `pointermove` first. The dev build puts
  each plot's Vega view in `window.__vega` for such checks.
- **Sample:** `samples/exploration.stb` (Titanic passengers).

## Phase 5: number tiles and text cards (2026-12-01)

- **Number tiles** (calc value menu, Show as number tile) are cards of kind `tile` that
  point at a calc value and carry their own Number format; they need no computing (the
  value comes with the calc card's meta) and go with their calc card when it is deleted.
- **Text cards** hold Markdown, rendered with `marked`. A board file may come from someone
  else, so raw HTML is shown as text and links and images may only point at web or mail
  addresses (`markdown.ts`, tested). Double-click to edit; clicking elsewhere saves,
  Escape discards. Their text is copied into the exported script as comments.
- **Sample:** the exploration board has a calc card with two tiles and a notes card.

## Phase 6: distributions and Sample tables (2026-12-01)

- **Families** are one table (`formula.FAMILIES`, 17 of them) that writes each family's draw
  function and its `PDF_`, `CDF_` and `QUANTILE_` functions, and their help. All map to
  `scipy.stats` in one helper (`frozen`), so the board and exported scripts agree. Every
  family's draws were checked against its mean. 137 functions are documented now.
- **Draws exist only in Sample tables** (ADR 0002): a draw function anywhere else is an
  error that says so. A Sample table (derived, op `sample`) has a seed; its columns run in
  order on one `numpy` generator, and the exported script runs the same lines with the
  same seed, so it draws the same numbers (tested).
- **Bootstrap:** made from a table, a Sample table resamples its rows: plain, stratified
  (each group keeps its size) or moving blocks. Columns can then add draws to each row.
- **Rank correlation** (Iman–Conover) is applied as soon as every correlated column
  exists, so columns computed after them (a sum of two correlated draws) use the
  reordered values; columns computed before them would not.
- **Fixed on the way:** the lineage helper crashed on a Sample table's recipe and took the
  kernel down with it; it now skips recipes whose columns are not ids, and a failure
  while sending the board is reported instead of ending the kernel.
- **Sample:** `samples/simulation.stb` (Old Faithful): a resample, correlated draws, a
  histogram.

## Phase 7: Simulations (2026-12-01)

- **A Simulation** is a derived table (op `simulate`) whose rows are runs. It runs only
  when asked (Run on the card, the inspector or the menu); its results are saved with the
  board (`data/<id>/simulation.parquet`) and flagged out of date when its driver, its input
  tables or its calc cards change (card versions at run time; a loaded board takes them
  again once it has computed).
- **Each run** sets its inputs from one driver row (a parameter cell, or a source table
  swapped for a resample seeded with seed + replicate), recomputes only the nodes between
  inputs and outputs (`simulation.plan`), optionally runs a saved solver setup without
  recording edits (`solver.run(log=False)`), and records the output calc values. Input
  tables and the solver's tables are restored afterwards, and the solver's tables are
  reset before each run, so runs do not depend on each other.
- **Stop** reaches the kernel while it is busy: the reader thread looks at each message as
  it arrives (`Kernel.peek`) and sets a flag the run checks between runs; the runs done
  are kept, marked partial. This is the first way to interrupt a long computation.
- **Export** (ADR 0003): the steps between inputs and outputs become `def model_<name>(…)`;
  tables it changes are default arguments copied on entry, so runs never leak into the
  script's own tables; a loop over the driver rows builds the results. Same seeds, same
  numbers (tested). A solver step is not exported: the script says where it ran.
- **Sample:** the simulation board has a 500-resample bootstrap of the mean wait and the
  median eruption, with a histogram.

## Phase 8: fitting distributions (2026-12-01)

- **Fit distributions…** (table menu, or a number column's header menu) makes a fit table
  (derived, op `fit`, run by the `fit_table` helper so the script makes the same table) and
  two plots: the histogram with the best three densities, and a Q–Q plot of the best
  family; the plot inspector picks the fitted column. With groups, the plots show the first
  group.
- **Fits are maximum likelihood** (scipy `fit` with the location fixed at 0 for gamma and
  Weibull, closed forms where they exist), except the negative binomial (method of
  moments). PERT, truncated normal, Student's t, chi-squared and binomial are not offered:
  they need fixed bounds or counts the data cannot give. Families that cannot describe the
  values say why ("needs values above 0"). The Kolmogorov–Smirnov p-value is approximate,
  since the parameters come from the same data.
- **Use in a Sample table** (a fit row's menu) copies the draw formula, numbers and all,
  into a new or existing Sample table; it is not linked to the fit.
- **Sample:** the simulation board fits eruption length and waiting time per kind of
  eruption; long eruptions follow a Weibull well (KS p 0.88), while all eruptions together
  (bimodal) fit no single family.
## Fitting gaps from the particle size sample (2026-12-10)

Solving a curve-fitting assignment in the app showed five gaps; all are closed.
- **Note card**, merged into dev's text card when this branch joined dev (one card
  kind, `text`, with this branch's editor, renderer and limits) (Markdown, rendered with `marked`; raw HTML escaped, link and image
  targets allow-listed in `markdown.ts`).
- **Log plot axes**, dropping values ≤ 0 in the kernel so Vega-Lite never sees them.
- **Calc-table column groups** instead of one node per calc table, so parameters and the
  fit error can share a table.
- **Solver split by row**: probing each variable cell once costs one recompute per cell,
  far less than a joint search. With it, five single-curve fits take 1.4 s instead of
  8 s, and five 9-parameter mixtures in one calc table solve in about 85 s. Recompute
  during the search is row-aware: a formula column that reads one row of a variable
  table is recomputed only when that row's values change.
- **Constraints per part**, so constraints no longer switch the split off. L-BFGS-B now
  restarts from its own result (up to 5 times) while it still improves, because a split
  part sometimes stopped early.
- A new card created off screen is now brought into view once it reaches the board (its
  selection used to arrive first, so the board did not pan to it).

## Plots, PCA and dropped files (2026-12-31)

- **Each role of a plot is its own column** in `plots.py` (x, y, colour, size, facets). They
  used to be picked from the table by name, so one column in two roles gave duplicate
  labels and pandas refused them.
- **Zoom** is a Vega parameter per axis (`dom_*`) read by the scale's `domainRaw`, so
  panning needs no new chart. Shared axes share the parameter.
- **Panels** have no "fit the container" in Vega-Lite: `PlotNode` estimates the panel size,
  draws, measures what axes and titles took, and draws again (at most three times).
- **Robust PCA** takes about 6 s (outlying rows) and 14 s (bad cells) for 200,000 rows of 10
  columns. With few columns the bad-cell method also adjusts many good values a little; the
  plot's note says what share.
- **Dropped files** come from Tauri's drag events, because a browser does not give a
  file's path. `onFileDrag` in `dnd.ts` can be called by hand to test it in the browser.

## Known gaps

- No interrupt for long computations other than Simulations (stopped between runs); a
  runaway formula blocks the kernel until it ends.
- A Simulation that runs the solver exports without the solver step.
- Undo history is lost when a board is reopened (by design for now).
- Plots of more than 20,000 points are sampled; aggregated marks are computed exactly.
- Only Linux was built and tested.
- The solver cannot be interrupted except by its time limit, and handles bounds and
  calc-value constraints only (no integer variables).
- Board functions cannot have optional arguments or named arguments.
