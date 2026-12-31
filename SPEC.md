# SpreadTables: prototype specification

Status: draft for review, 2026-11-22 (revision 2: decisions on brand, framework, edit log,
formula keywords and naming). This document builds on [BACKGROUND.md](BACKGROUND.md) and
answers its open questions.

The prototype is built (2026-11-22); where it differs from this spec, see [NOTES.md](NOTES.md).

SpreadTables is an independent application. It borrows some design ideas from the ArtCraft
suite (section 10), but it is not part of that suite and does not use its name or branding.

## 1. What it is

A board of finite, editable tables and plots, backed by pandas. It sits between a
spreadsheet and a node tool such as Orange: tables are edited directly, as in Excel, and
every pivot, melt, group-by or join creates a new card linked to its sources, with the
link drawn on the board. Derived cards recompute when their sources change.

### Goals for the prototype

- Sleek: a calm, minimal interface with its own identity.
- Fast: smooth scrolling and editing on tables of up to about 10 million rows.
- Honest about pandas: anything on the board can be exported as a readable pandas script.

### Non-goals for the prototype

- Attaching Jupyter to the kernel (the design leaves room for it later).
- An agent/MCP control channel. Commands are designed for it (section 6), but it is
  not exposed yet.
- macOS and Windows builds. The code stays cross-platform, but only Linux is built and tested.
- Data larger than memory. That would need Polars or DuckDB.
- Collaboration and cloud features.

## 2. Decisions taken

| Topic | Decision |
|---|---|
| UI stack | Tauri 2 (Rust shell) with a web front end; the grid is drawn on canvas |
| Ideas borrowed from ArtCraft | Minimal interface principles, command architecture, viewport-only rendering, plain local file format (not its branding) |
| Kernel | A hidden IPython kernel is the source of truth for all data |
| Engine | pandas with Arrow-backed dtypes |
| Scale | Up to about 10 million rows per table; the UI only fetches visible rows |
| Board | Infinite canvas with lineage links between cards |
| Derivation | Live recompute through a dependency graph |
| Plots | Vega-Lite, drawn in the UI |
| Formulas | Both column formulas and a calc card of named values, in SpreadTables' own syntax, translated to pandas; lowercase keywords; colour-coded; cell formulas only in calc tables (section 8.3) |
| Front end | React |
| Edits | Stored one by one as pandas indexer operations (`at`, `loc`, …), never folded into the data |
| Names | Calc values are addressed by name only; strict rules for spaces and special characters (section 7.2) |
| Brand | Its own app, with a green and orange palette and an icon combining a DAG with tables |
| Formats | CSV/TSV and XLSX in and out; pandas script export |
| Python | A managed environment created with uv |
| Platform | Linux first |

## 3. Architecture

```
┌──────────────────────── Tauri window (web view) ───────────────────────┐
│  React + TypeScript                                                    │
│  Board (React Flow) ─ cards: TableCard (Glide Data Grid, canvas)       │
│                              PlotCard (vega-embed)                     │
│                              CalcCard (small canvas grid)              │
│  Command palette · Inspector panel · Status bar                        │
│  Viewport cache (Arrow JS) · Command client                            │
└───────────────▲───────────────────────────────┬────────────────────────┘
                │ Tauri IPC: JSON events +      │ commands
                │ raw binary (Arrow IPC bytes)  ▼
┌──────────────────────────── Rust core ─────────────────────────────────┐
│  Kernel manager: spawn, interrupt, restart, health                     │
│  Jupyter wire protocol over ZeroMQ (shell, iopub, control channels)    │
│  Relays "spreadtables" comm messages; forwards binary buffers as is    │
│  Environment setup: uv sidecar, venv in the app data directory         │
│  File dialogs, recent files, window state                              │
└───────────────▲───────────────────────────────┬────────────────────────┘
                │ comm_msg + binary buffers     │
┌───────────────┴───────────────────────────────▼────────────────────────┐
│  ipykernel (hidden)  ·  Python package `spreadtables_kernel`           │
│  Board model · lineage DAG · command handlers and undo log             │
│  Formula compiler (own syntax → pandas) · viewport server (Arrow IPC)  │
│  Import/export · script generator · stats · conditional formats        │
└────────────────────────────────────────────────────────────────────────┘
```

### Why these pieces

- **ipykernel over a custom Python server.** It gives interrupt, restart and a real IPython
  namespace without extra work, and keeps the option of attaching Jupyter later. All app
  traffic goes through one Jupyter *comm* (`spreadtables`). Comm messages carry binary
  buffers, so Arrow IPC bytes are never encoded as JSON or base64.
- **The Rust core forwards bytes and does not parse data.** Rust owns process lifetime and
  the Jupyter protocol. The kernel owns the data. The UI decodes Arrow itself. Rust crates
  to evaluate: `runtimelib` / `jupyter-protocol` (from the runtimed project) or `zeromq`
  with a thin hand-written protocol layer.
- **React Flow** for the board: pan, zoom, minimap, custom nodes and edges for lineage.
- **Glide Data Grid** for tables: canvas-drawn, virtualised, supports millions of rows
  through a `getCellContent` callback, and has custom cell renderers for data bars and colours.
  - *Risk:* a canvas inside a CSS-scaled React Flow node can blur when the board is
    zoomed. M0 includes a spike to test this. Fallbacks: redraw at `devicePixelRatio × zoom`,
    show a low-detail preview below 60 % zoom, or write our own canvas grid renderer.
- **Arrow JS** (`apache-arrow`) to decode viewport batches in the UI.

## 4. Data model (kernel side)

```
Board
 ├─ cards: {card_id → Card}
 ├─ dag: edges source_card → derived_card
 └─ log: undo/redo stacks of Command records

Card (common): id, name, kind, position, size, collapsed, version:int
 ├─ TableCard
 │   ├─ origin: Source(file, import options) | Derived(recipe)
 │   ├─ base_df        # imported data (Source) or recipe output (Derived)
 │   ├─ edits          # ordered edit log of indexer operations (Source only, section 4.1)
 │   ├─ computed_cols  # ordered column formulas, evaluated on top
 │   ├─ df             # cached result: base + edits replayed + computed_cols
 │   └─ view           # sort keys, filters, cond. formats, column widths, pinned cols
 ├─ PlotCard:  input table, Vega-Lite encoding choices, sampling policy
 └─ CalcCard:  small grid of cells, each holding a literal or a formula
```

Rules:

- **Sort and filter are view state.** They do not change the data, so they are cheap and
  undoable. They are stored as a row permutation (argsort, cached per sort key) and a
  boolean mask. "Apply as new table" turns the current view into a Derived card.
- **Derived tables are read-only**, except that column formulas can be added to them, because
  those are part of the card. Editing a derived cell offers **Detach**: freeze the current
  result as a Source card and cut the link.
- **Live recompute.** An edit bumps the card's `version` and marks its descendants dirty in
  the DAG. A single recompute queue in the kernel works through dirty cards in topological
  order. Repeated edits are merged, with a 150 ms debounce. Each result carries a version
  number, so the UI drops any viewport or plot that arrives late for an older version.
  Recomputes that take longer than about 300 ms show a progress shimmer on the card.
  **Freeze** on a derived card pauses its recompute.
- **Identifiers.** Every card has a stable id and a user-facing name, which must be a valid
  identifier and is used in formulas and the exported script (`sales`, `sales_by_region`).
  Each column has a stable id as well as its name, so renaming a column does not break
  recipes, formulas or plot encodings. Naming rules are in section 7.2.

### 4.1 Edit log

Every edit to a source table is stored exactly as it was made, as the pandas indexer
operation that performs it. Edits are never merged into `base_df`: the table is always
`base_df` with the log replayed in order. This gives a full, readable history (shown in
the Inspector as "Changes", with the option to revert any single entry) and makes the
script export a direct copy of the log.

- **Stable row labels.** On import, every source table gets an integer index `_row`
  (0, 1, 2, …) that never changes. New rows get the next unused label. Edits address rows
  by this label, so `.at` and `.loc` stay correct after sorting, filtering, inserting or
  deleting other rows. The label is hidden in the grid; the visible row number is the
  position in the current view.
- **Column addressing.** Entries store the column id, and the column's name is filled in
  when the code is shown or exported, so renames do not break older entries.
- **One entry per action**, using the narrowest indexer that expresses it:

| Action | Stored entry (as shown and exported) |
|---|---|
| Edit one cell | `df.at[1042, "price"] = 19.9` |
| Paste or fill a contiguous block | `df.loc[1042:1061, ["price", "qty"]] = block_17` |
| Paste into scattered rows (filtered view) | `df.loc[[3, 18, 77], "status"] = block_18` |
| Clear a range | `df.loc[1042:1061, "price"] = pd.NA` |
| Insert rows | `df = pd.concat([df, new_rows_19])` (row order kept in a separate `order` list) |
| Delete rows | `df = df.drop(index=[3, 18, 77])` |
| Insert column | `df.insert(4, "notes", pd.Series(dtype="string[pyarrow]"))` |
| Delete columns | `df = df.drop(columns=["tmp"])` |
| Rename column | `df = df.rename(columns={"qty": "quantity"})` |
| Change type | `df["date"] = pd.to_datetime(df["date"], format="%Y-%m-%d")` |

  `.loc` slices are label based and inclusive, which matches a selected block. A block
  that is not contiguous in labels (because of the current sort) is stored with an
  explicit label list instead of a slice.
- **Values.** Scalars are stored inline in JSON with their dtype. Blocks (`block_17`)
  are stored as small Parquet files in the board file, so pasting 100,000 cells does not
  bloat `board.json`.
- **Each entry also keeps the previous values** (inline or as a block) so undo is instant
  and a single entry can be reverted out of order: reverting writes a new inverse entry,
  so the log is append only.
- **Replay speed.** Replaying thousands of single-cell `at` entries is fast. For very long
  logs the kernel keeps a cached checkpoint of the result in memory and, optionally, in
  the board file; the log stays the source of truth.

## 5. Kernel ↔ UI protocol

Messages are JSON, with optional binary buffers. All of them go over the `spreadtables` comm.

| Direction | Message | Payload |
|---|---|---|
| UI → K | `command` | `{id, name, params}`; reply `{id, ok, result \| error}` |
| UI → K | `fetch_viewport` | `{card, version, rows:[r0,r1), cols:[...]}`; reply: Arrow IPC buffer with the hidden `_row` label column (used to address edits), plus a per-cell style-code column when conditional formats apply |
| UI → K | `fetch_plot_data` | `{card, version}`; reply: Arrow IPC buffer, possibly binned or sampled |
| K → UI | `card_changed` | `{card, version, shape, schema, stats_dirty}` |
| K → UI | `board_changed` | added or removed cards and edges, positions |
| K → UI | `progress` | `{card, fraction \| null, label}` |
| K → UI | `error` | `{card?, command?, message, traceback}` |

Viewport policy: the UI requests the visible rows plus 2 screens of margin above and below,
caches decoded batches in blocks of 512 rows (LRU, about 50 MB), and refetches only when
the version changes. Target: under 30 ms per fetch on a 10M-row table with an active sort.

## 6. Command architecture

Every user action is a named command with typed parameters. Toolbar buttons, menus,
shortcuts, the command palette, drag and drop, and later an agent channel, all call the same
commands.

- Each command record stores what it needs to be undone (for example the previous value
  of an edited cell, or the id of a created card). Undo and redo cover the whole board.
- The command palette (`Ctrl+K`) lists every command with its shortcut.
- Each command declares its pandas equivalent, which feeds the script export (section 11).

Initial command set:

| Area | Commands |
|---|---|
| Board | `import_file`, `new_table`, `duplicate_card`, `delete_card`, `rename_card`, `move_card`, `resize_card`, `detach`, `freeze`, `unfreeze` |
| Cells and structure | `edit_cell`, `paste_block`, `fill_down`, `insert_rows`, `delete_rows`, `insert_column`, `delete_columns`, `rename_column`, `retype_column`, `reorder_columns` |
| View | `sort`, `clear_sort`, `filter`, `filter_from_cells`, `row_filter`, `clear_filter`, `apply_view_as_table` |
| Reshape | `pivot`, `melt`, `group_by`, `join`, `concat`, `transpose`, `dedupe` |
| Formulas | `add_formula_column`, `edit_formula_column`, `new_calc_card`, `add_calc_value`, `edit_calc_value`, `rename_calc_value` |
| History | `revert_edit`, `show_changes` |
| Analysis | `summary_stats`, `count_duplicates`, `add_conditional_format`, `remove_conditional_format` |
| Plots | `new_plot`, `edit_plot_encoding` |
| File | `save_board`, `open_board`, `export_table`, `export_script` |

## 7. Formula language

The syntax is SpreadTables' own: it should feel familiar to spreadsheet users, it
compiles to readable pandas code, and it is the same in tables and calc cards. A small
hand-written Pratt parser in the kernel produces a typed AST. The AST is then compiled to
a pandas expression string, which is both what runs (`eval` in a restricted namespace) and
what the script export writes. Formulas are stored as the AST with column and card ids, so
renaming a column or card rewrites every formula that refers to it.

### 7.1 Syntax

```
=[price] * [qty]                         column of the same table: always in brackets
=sales[price]                            column of another table
={sales 2026}[unit price]                names with spaces or symbols: braces and brackets
=[revenue] / SUM([revenue])              aggregate broadcast over the column
=IF([margin] < 0, "loss", "profit")
=ROUND([x], 2) ?? 0                      ?? = fill missing values
=[first] & " " & [last]                  & = text concatenation
=[date] >= DATE(2026, 1, 1) and [region] in ("N", "S")
=net_revenue * tax_rate                  calc values, by name
```

The lexical classes never overlap, so each one can be recognised at a glance:

| Element | Written as | Example |
|---|---|---|
| Column | always in brackets | `[price]`, `[unit price]` |
| Card or calc value (board name) | bare identifier, or in braces | `sales`, `tax_rate`, `{sales 2026}` |
| Function | UPPERCASE, followed by `(` | `ROUND(`, `SUMIF(` |
| Keyword | lowercase, reserved | `and or not in true false na` |
| Literal | number, or text in double quotes | `2.5`, `1e6`, `"N"`, `"say ""hi"""` |
| Operator | symbols | `+ - * / ^ %  = <> < <= > >=  &  ??` |

- Keywords must be lowercase. `AND` or `Or` is an error with a suggested fix.
- Function names are case-insensitive when typed and shown in upper case.
- Missing values follow pandas semantics: they propagate, and `??` replaces them explicitly.
- Types are inferred from the Arrow schema. Type errors are reported at the exact span of
  the expression while typing, before the formula runs.

**Colour coding.** The formula editor (in the formula bar, the column-formula dialog and
calc cards) highlights every token by class. The colours come from the theme tokens
(section 10) and work in both themes:

| Class | Dark theme | Light theme | Extra cue |
|---|---|---|---|
| Column `[…]` | green `#5fd39a` | `#16794a` | light green chip background |
| Board name | orange `#ffad5c` | `#b85c0a` | light orange chip background |
| Function | blue `#8ab4ff` | `#2f5fc4` | — |
| Keyword | violet `#c9a0ff` | `#7340c0` | bold |
| Number | amber `#e8d27a` | `#8a6d00` | — |
| Text literal | teal `#7fd1d1` | `#16777a` | — |
| Operator, punctuation | muted grey | muted grey | — |
| Error | red underline | red underline | tooltip with the message |

Colour is never the only cue: references keep their brackets and braces, sit on a tinted
chip and show their source on hover, and keywords are bold. References use the same green
(columns) and orange (cards) as the board itself, so a formula visually points at the
things it uses. Hovering a reference also highlights that column or card on the board.

Implementation: a TypeScript lexer in the UI colours text instantly on each keystroke, and
the kernel parser returns errors and types, debounced. Both are tested against one shared
fixture file of formulas and their expected tokens, so the two cannot drift apart.

### 7.2 Names: spaces and special characters

Spreadsheet data has messy headers. These rules make every name safe to use in formulas,
the interface and the exported Python.

There are two scopes. **Column names** are unique within their table. **Board names**
(table cards, plot cards, calc cards and calc values) share one namespace and are unique on
the board.

**What a name may contain**

- Any printable Unicode, including spaces, accents and symbols (`Preço unitário (R$)`).
- Names are normalised to Unicode NFC. Leading and trailing whitespace is removed.
  Tabs, line breaks, non-breaking and other Unicode spaces become a plain space, and
  zero-width characters are removed. Control characters are rejected.
- At most 255 characters. Names may not be empty.
- Two names in the same scope may not differ only by letter case or normalisation
  (`Price` and `price`, `Preço` written two ways). Matching otherwise stays exact.

**Fixing names on import and reshape.** Changes are never silent; each one is listed in the
import preview and in the card's Changes log.

- An empty header becomes `column_3` (by position).
- Duplicate headers become `name (2)`, `name (3)`.
- Labels that are not text, such as the years or dates produced by a pivot, become text
  (`2024`, `2026-01-31`). Multi-level column labels are joined with ` · ` (`sales · 2024`).
- pandas' own `Unnamed: 0` headers are treated as empty.

**Writing names in formulas**

- Columns are always written in brackets. Inside them, a `]` is doubled: the column
  `a[1]` is written `[a[1]]]`.
- A board name may be written bare when it is a simple identifier: it starts with a
  letter or `_`, continues with letters, digits or `_` (Unicode letters allowed, so `preço`
  is fine), and is not a keyword or a function name. Anything else goes in braces, with
  `}` doubled inside: `{sales 2026}`, and `{a}}b}` for the name `a}b`.
- Autocomplete always inserts the correct form, so quoting rules rarely need to be typed by
  hand. When a rename makes a bare name invalid, formulas show it in braces automatically.

**Names in generated Python**

- Columns are always accessed as `df["…"]`, with the name written as a safe Python string
  literal (via `repr`). Attribute access (`df.price`), `df.eval` and `df.query` are never
  used, because they break on spaces and symbols.
- Card names become Python variables in the exported script, converted to snake_case
  ASCII identifiers (`Vendas 2026` → `vendas_2026`, `2024 data` → `t_2024_data`, `class` →
  `class_`). Collisions get a numeric suffix, and each variable has the original name in a
  comment.

**Tests.** The name and formula tests include brackets, braces, quotes, `#`, emoji,
leading digits, names that equal keywords or function names, line breaks in headers,
names that differ only by case, and names that are 255 characters long.

### 7.3 Translation examples

| Formula | Generated pandas |
|---|---|
| `[price] * [qty]` | `df["price"] * df["qty"]` |
| `[revenue] / SUM([revenue])` | `df["revenue"] / df["revenue"].sum()` |
| `IF([m] < 0, "loss", "profit")` | `np.where(df["m"] < 0, "loss", "profit")` |
| `ROUND([x], 2) ?? 0` | `df["x"].round(2).fillna(0)` |
| `[unit price] * {fx rates}[usd]` | `df["unit price"] * fx_rates["usd"]` |
| `LOOKUP([sku], products[sku], products[name])` | `df["sku"].map(products.set_index("sku")["name"])` |

### 7.4 First function set

- **Math:** `ABS ROUND FLOOR CEIL SQRT LOG LN EXP POWER MOD SIGN CLIP`
- **Logic:** `IF IFS ISNA COALESCE BETWEEN` (`and`, `or` and `not` are keywords)
- **Text:** `LEN UPPER LOWER TRIM LEFT RIGHT MID CONCAT CONTAINS REPLACE SPLIT TEXT`
- **Dates:** `DATE YEAR MONTH DAY WEEKDAY TODAY DATEDIFF EOMONTH`
- **Aggregates:** `SUM MEAN MEDIAN MIN MAX COUNT COUNTA COUNTUNIQUE STD VAR QUANTILE`,
  plus `SUMIF`/`COUNTIF`/`MEANIF` of the form `SUMIF([sales], [region] = "N")`
- **Window:** `RANK CUMSUM LAG LEAD ROWNUM PREV` with an optional `by=[group]` argument
- **Lookup:** `LOOKUP`
- **Position:** `FIRST LAST` (added with the solver work)

Every function has a syntax line, a description and an example in
`kernel/spreadtables_kernel/function_docs.py`, the one place they are written. The
formula editor shows them when the pointer is over a function name and under the
highlighted suggestion; the **Formula functions** page (toolbar `?`, F1, or the
Functions link under a formula) lists them by category with a search box, with the
board's own functions last. `docs/functions.md` is generated from the same file, and a
test fails when a function has no help or the Markdown file is out of date.

### 7.5 Calc card

A calc card holds named values for scalars and key figures, shown as rows of
*name · formula · value*. Values are addressed **by name only**: there are no cell
addresses. A value can use other values and whole table columns
(`=SUM(sales[revenue]) * tax_rate`), and values recompute through the same DAG as
tables. Each value can be pinned to the board as a large number tile. Names follow
section 7.2.

### 7.6 Board functions

The user's own functions, defined in a dialog (toolbar **Functions**): a name, typed
variables (number, text, true/false, date or any) and a body written as a normal
formula in which the variables are the `[columns]`:

    CLÁSSICO(t: number, Rinf: number, k: number) = [Rinf] * (1 - EXP(-[k] * [t]))

They are called like built-in functions, in UPPERCASE, and table columns, values or
any expression fill the variables: `=CLÁSSICO([t (min)], clássico[Rinf], clássico[k])`.
- The body can only use its variables, constants and other functions (no table or
  value names), so a function is pure and has no lineage of its own. Calling itself,
  directly or not, is refused.
- Calls are checked when written: the number of arguments, and the type of each
  argument whose type is known (a literal or a column).
- The compiler writes the body out in place, with the arguments substituted, so the
  result type (column or single value) follows the arguments, and exported scripts need
  no extra code (they list the functions in a comment).
- Functions are board state with undo, saved in `board.json`. Renaming a function or
  its variables updates every formula that uses it; editing one recomputes them; a
  function in use cannot be deleted.

### 7.7 One-row tables as values

A column of another table used next to the current table's columns (or next to a
third table's) stands for a single value, and that table must have exactly one row. A
small blank table of parameters is therefore usable directly: `=[x] * params[k]`.
A formula that is only such a column (`=params[k]`) is also a single value, in a calc
card too. When the table has more rows the formula reports it when it runs, suggesting
an aggregate such as `FIRST` or `SUM`. (Earlier, any such use was refused.)

### 7.8 Recurrences: PREV

A formula column cannot otherwise refer to itself: `=LAG([x]) * r` inside `[x]` is a loop.
`PREV([x], start, by=[group])`, written inside the formula column `[x]`, is the value of
`[x]` in the row before; the first row (of each group, with `by=`) gets `start`:

```
[balance] =PREV([balance], 0) + [in] - [out]
[level]   =MAX(PREV([level], [capacity]) - [draw], 0)
```

- `PREV` may only name the column it is written in; `LAG` covers other columns.
- It follows the table's stored row order, never a view's **Sort** (views do not change data).
- pandas has no general recurrence (`cumsum`, `cumprod`, `ewm` and `scipy.signal.lfilter`
  cover special cases only), so it runs as a Python loop over the rows, about 0.5 to 2 s
  per million rows. The exported script calls the same short helper (`scan`, a plain
  `for` loop), copied into the script.

## 8. Table card features (first slice)

- **Sort:** click a header's sort toggle (the arrow left of its menu) to sort; Shift+click
  adds a secondary key.
- **Filter:** a popover for each column: pick values (with counts) for categorical
  columns, a range with a histogram for numeric columns, contains/regex for text.
  Right-clicking cells filters by their values: only these, exclude these, at least / at
  most this (numbers and dates). A **row filter** is a formula true or false per row (it
  can combine columns, use `or` and aggregates); a row is shown when it passes every filter.
- **Find** (`Ctrl+F`): steps through cells whose displayed text matches (substring or
  regex, case-insensitive) among the shown rows, in all columns or the selected one,
  without hiding rows.
- **Editing:** type over a cell; paste rectangular blocks from the clipboard
  (TSV); fill down; insert and delete rows and columns; rename and change a column's type.
- **Summary statistics:** a collapsible strip under the headers with type, missing count
  and unique count for each column, and a sparkline histogram or top values. `summary_stats`
  also creates a full describe() card (count, mean, std, min, quartiles, max, missing,
  unique) linked to its source.
- **Duplicates:** `count_duplicates` over chosen columns shows the number in the status
  bar and can highlight duplicate rows. `dedupe` (keep first, last or none) creates a
  linked derived card.
- **Conditional formatting:** rules per column or range: colour scale (2 or 3 points), data
  bars, threshold highlight, top/bottom N, duplicate or unique, and a custom formula
  condition. The kernel evaluates the rules vectorised and sends one style code per
  visible cell with each viewport.
- **Reshape actions** (toolbar and palette): pivot (index, columns, values, aggfunc), melt
  (id vars, value vars), group-by (keys, aggregations per column), join (two tables, key
  columns, inner/left/right/outer, suffixes, with a preview of the match count), concat,
  transpose. Each creates a linked card placed to the right of its source.

### 8.1 Blank tables

**New blank table** asks for a name, the number of rows and the columns with their
types (decimal by default), and creates an empty source table to type or paste into.

### 8.2 Solver

Like the spreadsheet Solver: change the cells of tables to minimise, maximise or reach
a target for one calc value (the objective).
- **Variables:** every row of chosen number columns of source tables the objective
  depends on (the dialog lists only those), each with optional lower and upper bounds.
  Derived tables and formula columns cannot be variables. One-row blank tables are
  ticked by default.
- **Constraints:** other calc values `<=`, `>=` or `=` a number.
- **Methods (SciPy):** automatic (L-BFGS-B, or SLSQP with constraints, with a Powell
  fallback), Nelder–Mead, Powell, SLSQP, and differential evolution (global, needs
  bounds on every variable). A time limit stops the search and keeps the best values.
- **Independent parts:** when the objective is a plain sum of terms (calc values
  `=a + b + c`, `=SUM(t[col])` over a calc table column, or cells `t[col]@row`), terms
  that depend on different variables are optimised on their own: same optimum, faster,
  and a kink in one term (a square root reaching zero) no longer stalls the others. A
  variable table that feeds several terms is split by row: each variable cell is nudged
  once to see which terms and constraints it moves, and terms that share a row (or a
  constraint) are merged into one part. Each constraint goes with the part whose
  variables move it.
- **Speed:** each try writes the trial values without logging an edit and recomputes
  only the formulas between the changed tables and the objective.
- **Result:** the best values are written as one ordinary cell edit per table, so the
  change log shows them and Undo restores the old values. Setups can be saved with the
  board, with the last result.
- **Calc tables:** cells of a calc table (section 8.3) that hold a plain value, not a
  formula, can be variables too, so one calc table can hold the parameters of several
  models.

### 8.3 Calc tables

Some models need a different formula in each row: an income statement, a mass balance by
stream. Ordinary tables keep one rule per column (rows reached through columns, never by
address); where column formulas with joins and concat do the job, they are preferred. For
the rest there is a separate kind of card, the **calc table** (decision in
`docs/adr/0001-cell-formulas-only-in-calc-tables.md`).

- **Row names:** a key column of unique row names, text or numbers (`Revenue`, `2025`).
- **Cell references:** `[amount]@Revenue`, `[amount]@{Gross margin}`, `[amount]@2025`,
  and from other cards `pnl[amount]@Revenue`. `@(expression)` finds a row by value, so
  `[balance]@([year] - 1) ?? 0` is last year's balance. Positions are never addresses
  (`ROWNUM()` still gives a row's position as a value).
- **Missing rows:** a literal name with no row is an error at the formula, like a type
  error; `@(expression)` that finds no row gives `na`.
- **Formulas:** a column may have a formula for every row, and any cell may **override**
  it with its own value or formula. When several cells of a column follow the same
  pattern, the interface offers to turn them into the column's formula.
- **Dependencies by column group:** the formula columns of a calc table are grouped by
  the strongly connected components of their references to one another, and each group
  is its own node in the recompute graph. So a table can hold a model's parameters and
  its fit error (`RMSE`, read from a table that reads the parameters) without a false
  loop; only a real circle of cells is an error.
- **Types and size:** each column keeps one type; a cell formula of another type is an
  error at its span. A calc table holds at most about 10,000 cells.
- **Renames and deletes:** renaming a row rewrites the formulas that name it; deleting a
  row that a formula names is refused, naming the formula (as for cards).
- **Creating:** *New calc table* starts blank; *Copy as calc table* copies any table's
  values once (no link), using the first column, or one chosen, as row names, which must
  be unique.
- **Downstream:** other cards see an ordinary table, so sort, filter, pivot, group by,
  joins and plots work unchanged. A calc table's rows are set by the user, never by an
  upstream recipe, though its cells may refer to any card.
- **Export:** the column formulas are vectorised as usual; each override is one
  `df.loc[df["item"] == "Revenue", "amount"] = …` line, in dependency order. When cells
  depend on each other across columns in a circle (an opening balance from last year's
  closing balance), every formula cell gets its own line, in the order the board
  computed them.
- **Interface:** typing `=…` into a cell gives it a formula; a value typed into a formula
  column's cell overrides the formula (orange corner), a cell formula has a green corner,
  and Delete removes either. The inspector edits the selected cell's formula, lists every
  cell formula with its error, and offers the column-formula suggestion.

## 9. Plot cards

- A Vega-Lite chart built from choices in the Inspector: mark (point, line, bar, area,
  histogram, box, heatmap, pairs), x, y, colour, size, facets and aggregate. Raw Vega-Lite JSON
  can be edited as an advanced option.
- **Lineage highlighting:** each encoded series knows the `(card, column)` it came from.
  Hovering a series, axis or legend entry highlights the source column headers on
  the board and brightens the lineage edge. Hovering a column header shows a glow on every
  series that uses it.
- **Log axes:** *log x* and *log y* in the Inspector, for the number axes of every mark (one
  switch per column in a pairs plot). Values ≤ 0 are left off the axis and the card says how
  many. Histogram and heatmap bins are even on the log scale. A box plot's quartiles and
  whiskers are computed on the values themselves; only the axis is logarithmic.
- **Facets:** one panel per value of a column, across, down (both together make a grid) or
  wrapped, at most 40 panels, with shared axes.
- **Pairs plot:** 2 to 8 number columns, the lower triangle of scatter plots with
  histograms on the diagonal, from a sample of at most 4,000 rows.
- **Toolbar:** select (sets a Linked filter), pan, zoom to a box, zoom in and out, fit. The
  wheel zooms at the pointer. The zoom belongs to the view on screen: it is not saved and
  starts over when the plot's columns or mark change.
- **PCA** (a table's reshape menu) makes a derived table with the components as columns, and
  a pairs plot of them. Axis titles give each component's share of the variance. Loadings
  are arrows, stretched by one factor per panel to fit the range shown; names that would
  cover each other are left out and shown on hover. Methods: classical; robust to outlying
  rows (minimum covariance determinant: at most this % of outlying rows, flagging cut-off);
  robust to bad cells (principal component pursuit: penalty, iterations).
- **Scale:** if a table has more than about 50,000 rows, the kernel pre-aggregates
  (histograms, bar sums, binned 2D density for scatter plots) or draws a stratified
  sample, and the card says so ("sample of 50 000 of 9.8M rows").
- The chart theme comes from the app's design tokens, so plots match the board in light and
  dark mode.

### 9.1 Text cards

A text card holds notes in Markdown (headings, lists, emphasis, code, tables, links and
images) to explain a board. Double-click, or the Inspector, edits it; Ctrl Enter saves
and Escape cancels; each save is one undoable edit. Raw HTML is shown as text, links open
only http(s), mailto and `#` targets, and images only http(s) or embedded PNG, JPEG, GIF
and WebP. A text card holds at most 200,000 characters. The exported script carries its text as
comments.

## 10. Look and feel and brand

SpreadTables is its own product with its own identity. From the ArtCraft suite it borrows
only general principles: minimal chrome, fast native-feeling interaction, offline, with
no account and no telemetry. It does not use ArtCraft's name, colours, icon style or
launcher, and it is not presented as part of that suite.

### 10.1 Palette

Two brand colours with fixed meanings, used consistently across the board, the grid,
formulas and plots:

| Token | Dark theme | Light theme | Meaning |
|---|---|---|---|
| `--st-green` | `#3ccf8a` | `#178a55` | data: source tables, columns, editable cells, selection |
| `--st-orange` | `#ff9a3d` | `#c7650c` | flow: lineage edges, derived tables, reshape actions, recompute progress |
| `--st-bg` | `#15171a` | `#f5f4f0` | board background |
| `--st-surface` | `#1e2125` | `#ffffff` | cards, panels |
| `--st-line` | `#2c3036` | `#e2e0da` | grid lines, borders |
| `--st-text` | `#e8e9eb` | `#1c1e21` | text |
| `--st-muted` | `#8b9099` | `#6b7078` | secondary text |

- A source card has a thin green top border; a derived card has an orange one, and its
  "derived from" chip is orange. Formula column headers are green on either kind.
- The wordmark sets "Spread" in orange and "Tables" in green, as one word with no space
  (`SpreadTables`), in Inter Semibold.
- Every colour pair is checked for at least 4.5:1 contrast for text and 3:1 for lines in
  both themes. Plot series colours exclude the two brand hues and use a
  colour-blind-safe set, so series are never confused with columns or lineage edges.

### 10.2 App icon

The icon combines a DAG with tables: small table tiles as the nodes, joined by edges.

- **Design (chosen):** a rounded square in `--st-bg`. Two small green table tiles on the left
  (each a rounded rectangle with a header row and two or three grid lines) connect
  through curved orange edges to one larger tile on the right, which has a green body and
  an orange header row: the result of combining its sources.
- **Small sizes:** at 16 and 24 px the grid lines are dropped and the tiles become solid
  rounded rectangles with a header stripe, so the shape still reads as "tables joined by
  edges".
- **Deliverables:** an SVG master plus PNG exports (16 to 1024 px), a Linux `.desktop`
  icon set, and a monochrome version for the tray and symbolic icons, all in `design/icon/`.
  Done so far: `design/icon/spreadtables.svg` (master, 48 px and up),
  `spreadtables-small.svg` (16 to 32 px, no grid lines, thicker edges),
  `spreadtables-symbolic.svg` (one colour, `currentColor`), and
  `design/wordmark-dark.svg` / `wordmark-light.svg`. Still to do: PNG exports, and
  converting the wordmark text to outlines once Inter is installed (it currently uses live
  text with a system-font fallback).

### 10.3 Interface

- **Themes:** dark by default, plus light, both built from the tokens in 10.1.
- **Type:** Inter for the UI, with tabular figures in grids; JetBrains Mono for formulas.
- **Layout:** a slim top bar (file name, undo/redo, palette), the board, a right-hand
  Inspector for the selected card or column, and a status bar (kernel state, row count,
  selection sum and mean, recompute progress).
- **Cards:** 8 px radius, a soft shadow, the title in the header with the row and column
  count, and a "derived from" chip that selects the source card.
- **Lineage edges:** thin orange curved lines labelled with the operation (`pivot`, `join`).
  They are dimmed by default and highlighted when a card is selected or hovered.
- **Motion:** at most 120 ms, and only where it helps orientation.
- **Keyboard first:** spreadsheet navigation in tables (arrow keys, Tab, Enter, Ctrl+arrow),
  board navigation (Space+drag to pan, Ctrl+scroll to zoom, `F` to fit the selection),
  and `Ctrl+K` for everything else.

## 11. Files

- **Board file `.stb`** (early boards used `.spreadtables`, which still opens): a zip archive containing
  - `board.json`: schema version, cards, positions, recipes, formulas, view state, formats and plot
    specs, plus the board functions and saved solver setups
  - `data/<card_id>/base.parquet`: each source table exactly as imported, with its
    stable `_row` labels (Parquet is used internally only, because it is fast and keeps
    the types)
  - the edit log of each source table, in `board.json`, with large value blocks in
    `data/<card_id>/blocks/<n>.parquet` (section 4.1)
  - optionally `data/<card_id>/checkpoint.parquet`, a cache of the edited table for fast
    opening; it is rebuilt from base and log if missing or out of date
  - derived tables are not stored; they are recomputed when the board opens (an optional
    cache can be added later)
- **Import:** CSV/TSV with the pyarrow CSV reader (delimiter, header, encoding and type
  guesses shown in a preview dialog); XLSX with `python-calamine`, one card per chosen sheet.
- **Export:** a table to CSV/TSV, or XLSX with `xlsxwriter`, which can write several
  tables as sheets.
- **Script export:** walks the DAG in topological order and writes a runnable `.py`
  file: imports, one `read_csv`/`read_excel` per source with `_row` set as the index,
  then the edit log verbatim (`df.at[…] = …`, `df.loc[…] = …`, with large blocks loaded
  from Parquet files written next to the script), then each recipe and formula as pandas
  code under the card's variable name (section 7.2).

## 12. Python environment

- The Tauri bundle ships `uv` as a sidecar binary. On first launch it creates
  `~/.local/share/spreadtables/env` from a pinned lock file (Python 3.13, pandas 3.x,
  pyarrow, numpy, ipykernel, python-calamine, xlsxwriter, plus the bundled
  `spreadtables_kernel` package). This takes a few seconds once, with a progress screen.
- On later launches the kernel starts in the background while the window opens, so the board
  is visible straight away and data appears as soon as the kernel is ready.
- pandas is configured with Arrow-backed strings and `dtype_backend="pyarrow"` on import,
  so viewport serialisation is close to zero-copy.

## 13. Performance budgets

| Operation | Target |
|---|---|
| Cold start to visible board (environment already created) | < 1.5 s |
| Kernel ready | < 3 s |
| Grid scrolling | 60 fps; never waits on the kernel (shows placeholder cells) |
| Viewport fetch, 10M rows, sorted | < 30 ms |
| Cell edit to updated derived card (100k rows) | < 200 ms |
| Sort of 10M rows | < 2 s with progress shown; result cached |
| CSV import of 10M rows × 10 columns | < 10 s with progress shown |

## 14. Repository layout

```
SpreadTables/
├─ app/                 # Tauri 2 project
│  ├─ src-tauri/        # Rust: kernel manager, Jupyter protocol, IPC, uv setup
│  └─ src/              # React + TS: board, cards, grid, palette, inspector
├─ kernel/              # Python package spreadtables_kernel (pyproject, uv.lock)
│  ├─ spreadtables_kernel/
│  │  ├─ board.py  dag.py  edits.py  names.py  commands/  formula/  viewport.py  io/  script_export.py
│  └─ tests/            # pytest: formulas, commands, undo, recompute, export round trip
├─ design/              # tokens.css, icon/ (SVG master, exports), mockups
├─ BACKGROUND.md
└─ SPEC.md
```

## 15. Milestones

| # | Result | Done when |
|---|---|---|
| M0 | Skeleton | Tauri window starts the uv environment and the kernel; one CSV imports into one table card that scrolls 10M rows smoothly; zoom-blur spike settled; design tokens; icon exports wired into the Tauri bundle |
| M1 | Board | Several cards on the canvas; sort, filter, cell editing, row and column operations recorded in the edit log; Changes panel with single-entry revert; undo and redo; command palette; name rules on import |
| M2 | Lineage | Pivot, melt, group-by, join, concat, dedupe as linked cards with edges; live recompute with versions and debounce; detach and freeze |
| M3 | Formulas | Parser and compiler with tests; shared lexer fixtures; colour-coded editor; formula columns; calc card of named values; errors shown inline |
| M4 | Plots | Vega-Lite cards, sampling, lineage highlighting in both directions |
| M5 | Analysis | Summary strip and stats card, duplicate tools, conditional formatting |
| M6 | Files | Save and load the board, XLSX import and export, script export that runs and gives the same tables |

Each milestone ends with pytest passing for the kernel and a manual check of the
interface in the app.

## 16. Decisions log

Settled on 2026-11-22:

1. **Brand:** green and orange (section 10.1); the icon combines a DAG with tables
   (section 10.2). SpreadTables is not an ArtCraft app.
2. **Front end:** React.
3. **Edits:** every edit is stored as it was made, as a pandas `at`/`loc` operation on
   stable row labels (section 4.1).
4. **Formula keywords:** lowercase, kept distinct from columns by syntax (columns always
   in brackets) and by colour coding (section 7.1).
5. **Calc values:** addressed by name only, with strict rules for spaces and special
   characters (section 7.2).

6. **Icon:** the DAG-of-tables design in section 10.2.
7. **Wordmark:** "Spread" in orange, "Tables" in green.

Settled on 2026-12-01:

8. **Cell formulas:** only in calc tables (section 8.3), with cells reached by row name
   and column, never by position; ordinary tables keep one rule per column.
9. **Recurrences:** `PREV` inside a formula column (section 7.8), not cell formulas.
10. **Scope:** an analysis and data-cleaning workbench for one person; BI features are
    borrowed for exploration, not for sharing or scheduled reports (section 17).
11. **Views or code:** every feature is either a view (changes only what is shown) or a
    card or formula that becomes real pandas code.
12. **Random draws** only in Sample tables (`docs/adr/0002-…`).
13. **Simulations** export as a function and a loop (`docs/adr/0003-…`).
14. **Cleaning** never edits data in place (`docs/adr/0004-…`).

No decisions are open.

## 17. Planned features (phases 1–8)

Settled on 2026-12-01. SpreadTables is a workbench for analysing and cleaning data. Each
phase is released through `dev` → `main`, tested on a well-known dataset and shown on a
sample board (17.9). Terms are defined in `GLOSSARY.md`.

### 17.1 Busy indicator, format bar, number formats, validation

- **Busy indicator:** a small spinner in the bottom-right corner of every card being
  recomputed (tables downstream of a change too, plots and calc cards as well), from the
  moment a change is sent until its new rows arrive, shown only after about 150 ms. The
  status bar's kernel dot turns orange while anything computes.
- **Format bar:** a thin strip under a table card's header, shown while columns or cells
  are selected, acting on the selected columns: decimals − / +, percent, thousands
  separator, scientific notation, a unit, the column type, and the validation menu.
- **Number formats** are part of the view: they change how numbers are shown, never the
  values, the script or other cards.
- **Validation rules** (allowed values, a range, required) belong to columns of tables
  you type into. Typing and pasting are checked against them; a value that breaks a rule
  is refused with a message naming the rule.

### 17.2 Reload

A source table imported from a file can be read again with the same import options. Edits
are replayed where their rows and columns still exist; edits that no longer fit are
listed, never dropped silently. Everything derived recomputes.

### 17.3 Cleaning

Cleaning never edits data in place (ADR 0004): each action adds a formula column (by
default right after the column it cleans; formula columns may now sit anywhere) or a
derived table. Each cleaning dialog has a **Put the result in** choice: this table, an
existing Cleaned table of this table (the default when one exists), or a new Cleaned
table.

- **Column profile** (column inspector): empty values, values that do not fit the column's
  type (`"12,5"` in a number column), unusual lengths or patterns, outliers (IQR), and for
  text the category counts with rare categories pointed out ("212 categories, 190 appear
  once").
- **Similar values:** text values grouped by case, space and accent folding or by edit
  distance; one spelling per group is chosen. The choices go to a **Mapping table**
  (`from`, `to`, an ordinary table listing every value) and the new column is a lookup
  into it. Values a mapping does not cover
  are listed in the cleaned column's profile, with a button that adds them.
- **Text tidy:** trim, case, spaces, accents, find and replace (regex), as a formula.
- **Regroup:** rare categories (fewer than N rows, under p%, outside the top K) or chosen
  ones get a shared name, such as "Other"; also as a formula, `LUMP([category], 10)`.
- **Split and merge columns:** by a separator or pattern; joined with a separator.
- **Near-duplicate rows:** duplicates on chosen columns after tidying.
- **Validation check:** the rows that break a column's rules.
- **Cleaned table:** a derived table that copies its source and applies a list of
  Cleaning steps (a column added or replaced, rows removed). The inspector lists the
  steps, which can be edited, reordered, switched off or deleted, each with how many
  values or rows it changed. It recomputes when its source changes or is reloaded; a step
  that no longer applies shows a warning.

### 17.4 Exploration

- **Drill-down:** a pivot or group-by cell, or a bar of a plot, opens the source rows
  behind it as a filtered view of the source table.
- **Bins** in group-by and pivot: numbers in ranges of a chosen width or count, dates by
  month, quarter or year, without writing a formula column first.
- **Linked filter:** selecting points or bars in a plot filters the views of its table and
  of the tables derived from it (a view: nothing is exported).

### 17.5 Presentation

- **Number tile:** a calc value pinned to the board as a large number with its name.
- **Text card:** formatted notes (Markdown) on the board (section 9.1).

### 17.6 Distributions and Sample tables

- **Draw functions**, only in Sample tables (ADR 0002): `NORMAL LOGNORMAL UNIFORM
  TRIANGULAR PERT TRUNCNORMAL BETA GAMMA EXPONENTIAL WEIBULL STUDENT_T CHISQ POISSON
  BINOMIAL NEGBINOMIAL GEOMETRIC BERNOULLI CHOICE RESAMPLE`.
- **Distribution functions**, anywhere: density, cumulative probability and quantile for
  the same families (`PDF_…`, `CDF_…`, `QUANTILE_…`), from `scipy.stats`.
- **Sample table:** N rows; each column a draw formula; a seed and Redraw. Made from an
  existing table it is a bootstrap resample: plain, stratified (`by=[group]`) or moving
  blocks of length L. A rank correlation matrix between its columns (Iman–Conover) keeps
  each column's own distribution.

### 17.7 Simulation

A Simulation card runs part of the board once per row of a Driver table (a Sample table, a
grid of parameter values, or replicate numbers): it sets chosen inputs (parameter cells,
or a table swapped for a resample of itself), recomputes only what lies between inputs
and outputs, and records chosen calc values, one result row per run. Progress shows on
the card; it can be stopped between runs and keeps the runs it finished, marked partial.
The exported script wraps the steps between inputs and outputs into a function and loops
over the Driver table (ADR 0003).

### 17.8 Fitting distributions

One dialog fits chosen number columns against chosen families by maximum likelihood
(scipy), optionally `by=[group]`, giving a derived fit table: one row per column, family
(and group), the parameters, log-likelihood, AIC, a goodness-of-fit test, and a **draw**
column with the matching Sample-table formula; sorted by column and AIC with the best
family marked. A companion plot draws the histogram with the best densities and a Q–Q
plot. Fitted numbers are copied into Sample tables, not linked.

### 17.9 Datasets for tests and sample boards

Well-known open datasets (licences checked before adding): Palmer Penguins (profiles,
missing values, validation), Titanic passengers (text cleaning, regrouping, bins),
auto-mpg, already in `samples/` (regrouping manufacturers, drill-down), Old Faithful
eruptions (fitting, bootstrap), the flotation board (bootstrapping a fitted model), and a
messy copy of one of them made by a committed script (case and space variants, typos,
numbers as text, duplicate rows) for Similar values and near-duplicates.
