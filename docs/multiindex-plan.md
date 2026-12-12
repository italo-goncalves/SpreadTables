# Plan: multi-level columns and index levels

Status: draft for review. Nothing in this plan is built. It was written from a read of
`SPEC.md` (sections 4, 4.1, 5, 6, 7, 8, 9, 11), `GLOSSARY.md`, the four ADRs, `NOTES.md`,
and the kernel and app files named below (line numbers are those of the checkout on
2026-12-11 and will drift).

## 1. The idea in one page

Today SpreadTables flattens every pandas MultiIndex it meets. `pivot` and `transpose` call
`helpers.flat_columns` (`helpers.py:11`, called at `recipes.py:115` and `recipes.py:187`),
which joins column levels into one text name (`body_mass_g · female`), and `group_by` uses
`as_index=False` (`recipes.py:151`), so row index levels become ordinary columns. The rest
of the app can then assume "a table is a list of uniquely named text columns plus a
`_row` RangeIndex".

"Full" support means a table can keep its shape: stacked column levels, and row index
levels. The plan rests on three decisions (details in section 3):

1. **A column's name becomes a path**: a string for a flat column, a tuple of strings for a
   column under groups. pandas already uses exactly this convention (`df[("sales","2023")]`),
   and `repr()` of a tuple is valid pandas code, so most of the code generation that writes
   `df[{name!r}]` keeps working untouched. Column ids (`k1`) stay the stable identity.
2. **Row index levels are ordinary columns flagged as Label columns.** The DataFrame keeps
   its stable `_row` index, so edits, drill-down, sort permutations and the viewport do not
   change. The pandas MultiIndex row index is rebuilt (`set_index`) only where code is
   exported. This is what `pivot(...).reset_index()` already produces, so it costs little.
3. **The protocol and the app change additively.** `ColumnMeta.name` stays a display string
   (levels joined with ` · `, as today), and a new `path` array carries the levels. Code
   that only reads `name` keeps working; only the grid header, the formula bar and a few
   dialogs read `path`.

The work splits into six phases. The first one gives the user stacked headers on pivots
after a short, low-risk change (display only). The hard part is phase 2, the kernel refactor
to path names; everything after builds on it.

New glossary terms (to add in phase 1, avoiding the existing "Row name" and the
"row index" the glossary tells us to avoid):

- **Column path**: the tuple of labels naming a column under groups, `("body_mass_g", "female")`.
- **Column level**: one position of the path; level 0 is the top header row. A level may have a **level name** (`sex`).
- **Column group**: the columns sharing a label at some level; it is drawn as a spanning header.
- **Label column**: a column that stands for a pandas row index level: frozen at the left of the grid, and written as the index in exported code.

## 2. Current state: where flat columns and RangeIndex are assumed

Counted by reading and `grep` over `kernel/spreadtables_kernel/*.py` and `app/src`:
about 90 sites call `cols.name(...)` or `colname(...)`, about 45 touch `.columns`, and about
70 index a frame with `df[...]`. Most of these stay correct when the name is a tuple (they
pass the name straight to pandas). Roughly 40 to 50 need a real change, listed below.
In the app, about 80 lines read a column's `.name`; they keep working because `name` stays a
string, and about 10 places need `path`.

### 2.1 Kernel

| Where | Assumption | Fate |
|---|---|---|
| `edits.py:120` `Columns` | pairs are `(id, str)`; `name()` / `id()` / `names()` / `to_json()` (`:129-148`) | name type widens to `str \| tuple`; add `level_names`, `depth`, `path(cid)`; JSON must write a tuple as a list |
| `edits.py:202` `rename_column` | `df.rename(columns={old: new})` | **breaks** on MultiIndex: `rename` maps labels per level, not whole tuples. Needs a tuple-safe form (section 3.4) |
| `edits.py:191` `insert_column` | `df.insert(pos, name, ...)` | works with a tuple name; the new name must have the table's depth |
| `edits.py:153-200` `at`, `loc`, `delete_columns`, `retype` | `df[name]`, `df.loc[rows, name]`, `drop(columns=names)` | work with tuples (`loc` with a list of tuples is valid); checked in the phase 0 spike |
| `edits.py:293` `code()`, `:326` `describe()` | write `{name!r}`; `describe` writes names as text | tuples print as valid pandas; `describe` must use the display string |
| `edits.py:18` `ROW` and `add_table` (`board.py:1089`) | source index is `RangeIndex(name="_row")` | unchanged (decision 2) |
| `names.py:34` `normalize` | a tuple is joined with ` · ` into one string; `dedupe()` (`:67`) works on flat labels; `validate()` (`:55`) checks one string | add `validate_path` (per-label rules of SPEC 7.2, uniqueness of the whole path); `quote_column` (`:113`) takes a path |
| `formula.py:259` (parser), `:361` `Scope.cols: dict[str, str]`, `:379` `_find`, `:448` `resolve`, `:620` `render` | a column reference is one bracket group with one name | `col` and `tcol` nodes get a `path` (decision 3.3); `Scope.cols` is keyed by path-text; `render`/`Namer` write the path back |
| `formula.py:864, 966-972, 988-1031, 1316` (`compile_`) | emit `df[{name!r}]`, `.at[label, {name!r}]`, `drop_duplicates(subset=[{kc!r}])` | tuple `repr` is valid pandas; only the `by=` and LOOKUP forms need a test |
| `recipes.py:48-66` `_bin` | `src.assign(**{key: ...})` | **breaks** for tuple keys (`assign` needs strings): use `out[key] = ...`; bin keys stay flat names (they are created by the recipe) |
| `recipes.py:94-119` pivot | `reset_index()` then `flat_columns` | stop flattening; keep the MultiIndex; label columns get padded paths `("species", "")` (what pandas already produces) |
| `recipes.py:151` group_by | `groupby(..., as_index=False).agg(**spec)` | `agg(**spec)` needs string output names: keep it; add the label-column option (phase 4) |
| `recipes.py:169-189` transpose | `.T.reset_index()` then `flat_columns` | phase 6; before that, still flattened |
| `recipes.py:161-165` join, `:167` concat, `:191` dedupe | `merge(left_on=names)`, `concat`, `drop_duplicates(subset=names)` | pandas rejects or flattens merges between frames of different column depth; needs padding to a common depth and a rule for suffixes (risk R2) |
| `recipes.py:240-247` end-of-run cleaning | `N.dedupe(list(out.columns))` flattens labels to strings | must keep tuples; dedupe the whole path |
| `recipes.py:input_columns_used`, `filter_mask` `:277+`, `view_positions` | by column id, then `df[name]` | work with tuples |
| `board.py:128-160` `TableCard.state()/load()` | `base_cols`, `colids: {name: id}` serialised as JSON | `colids` is keyed by name, and a JSON key cannot be a tuple: store as a list of `[path, id]` pairs |
| `board.py:819-870` `_compute_base` | derived: `colids[name]`, `renames[id] = new name`, `out.rename(columns=mapping)` | `rename` again; use the tuple-safe rename; `colids` lookups by path |
| `board.py:887-912` `_compute_formula`, `_place_formulas` `:3198` | `df[f["name"]] = val`, `df[[names]]` | work with tuples when the formula's name is a padded path |
| `board.py:382` `table_col_names`, `:402` `namer` | `{name: id}` for formula resolution | keyed by path-text, see decision 3.3 |
| `board.py:1473-1542` insert / delete / rename / reorder column commands | `N.validate(name, existing)`; `rename_column` writes a string | take a path or a (group, name) pair; `cmd_rename_column` (`:1505`) gets a sibling for a group label |
| `board.py:1234` `cmd_reload`; `board.py:3198-3235` `_advance_cols` | match columns by name (`by_name`) | match by path |
| `board.py:3101` `meta()` | `{"id","name","kind",...}` per column | adds `path`, and a table-level `levels` object (section 3.6) |
| `board.py:1884` `cmd_drill`, `:1866` `_key_filter` | one key column per pivot cell | with levels: a drill from a pivot cell needs the row's Label column values and the column path (phase 4) |
| `analysis.py:117, 177, 232, 315, 372, 407` | `c.df[c.cols.name(id)]` | tuples work; `viewport` (`:220`) builds the Arrow table with `ids` as field names, so it is safe |
| `analysis.py:426-433` `join_preview` | `lc.df[lk].drop_duplicates()` | tuples work if both sides have equal depth |
| `plots.py:103-153` `plot_data` | `df[[x] + ...]`, then `rename(columns={x: "x", ...})` | **breaks** on MultiIndex (rename per level): select the columns, then set flat names with `set_axis` |
| `helpers.py:11` `flat_columns`, `:48` `summary` | flatten; `str(name)` | `flat_columns` stays as the explicit "flatten levels" step (phase 6); `summary` uses the display string |
| `cleaning.py:86-145`, `sampling.py:53-86` | `name in df.columns`, `list(df.columns).index(after)` | tuples work; the formulas they parse use `list(df.columns)` as names, so they follow decision 3.3 |
| `fileio.py:82-112` `read`, `:49` `inspect`, `:115` `export` | one header row; `to_csv(index=False)` / `to_excel(index=False)` | import: phase 5. Export: pandas refuses `index=False` with MultiIndex columns, so export must write the Label columns as the index (spike to confirm) |
| `persist.py:50-58, 98-106` | Parquet written with the real column names and `index=True` | for tables with levels write columns named by id and keep the paths in `board.json` (section 3.7) |
| `script.py:200-211`, `:266` and `helpers_used` | emits each recipe's `code`; source tables use `read_code` then the edit log verbatim; `var = out.reset_index(drop=True)` after every recipe (`:203`) | the `reset_index(drop=True)` after a recipe is only right for `RangeIndex` frames: with Label columns the script variable holds the indexed frame and consumers call `reset_index()` (section 3.2) |
| `server.py:134-141` Python console | `shell.user_ns.update(ns)` puts each table in as a DataFrame | expose the indexed form (with real MultiIndex), so console code matches the export |
| `calctable.py`, `solver.py`, `simulation.py` | `df[name]`, `df.at[row, name]` by `cols.name` | tuples work; calc tables stay flat (decision 3.8) |

### 2.2 App

| Where | Assumption | Fate |
|---|---|---|
| `app/src/types.ts:3` `ColumnMeta`, `:85` `columns` of `TableMeta` | one `name` | add `path: string[]`; table `levels?: {names: string[]; depth: number; labels: string[]}` (`labels` = ids of Label columns) |
| `components/TableGrid.tsx:267-292` | `GridColumn.title = c.name`, width from `c.name.length` | pass `group` for depth 2 (Glide has one native group row); depth 3 and above need our own header band (R3) |
| `components/TableGrid.tsx:371-440` `drawHeader` | draws title, sort toggle, filter mark, stats under one header height | leaf row only; the stats strip stays under the leaf |
| `components/TableGrid.tsx:597-611` | `rowMarkers`, no frozen columns | `freezeColumns={labels.length}`; group header height |
| `components/TableGrid.tsx:636-663` header click / menu | acts on one column id | a click on a group label selects the group's columns (phase 3) |
| `components/menus.ts:11, 69` `columnMenu` | rename / delete one column | add "Rename group…", "Delete group", "Insert column in group" |
| `components/Inspector.tsx` (28 `.name` uses), `FormatBar.tsx`, `Cards.tsx`, `dialogs/*.tsx` | column pickers list `c.name` | keep `name`; show `path` as `group › leaf` where useful; pivot dialog gets "Keep levels" |
| `formula/lexer.ts:30-60` and `kernel/tests/fixtures/formula_tokens.json` | one `[...]` is one `column` token | adjacent brackets `[a][b]` become one token (decision 3.3); fixture updated for both lexers |
| `formula/FormulaInput.tsx` (autocomplete) | inserts `quoteColumn(name)` | insert the whole path |
| `components/plotspec.ts`, plot dialogs | fields are column ids | unchanged |

Estimate: about 50 kernel edits and about 20 app edits of real substance, plus about 30
test files or cases touched. The risk is not the count but the silent breakage: a `rename`
or `assign` on a MultiIndex gives a wrong result, not an error. That is why phase 0 pins
pandas behaviour in tests before anything is built on it.

## 3. Design decisions

### 3.1 How a column id maps to a level tuple

Options:

- **A. Flat internal names plus a side table of tuples.** The `df` keeps unique joined
  strings; `Columns` holds the tuple for display. Cheap and safe, but the string the
  formula compiler writes (`df["a · b"]`) is not what the exported script runs on, and
  SPEC section 7 says the compiled string is both what runs and what is exported.
- **B. Real tuple names; `df.columns` is a real `MultiIndex` whenever any column has depth above 1.**
  One truth. `repr(tuple)` is valid pandas. Cost: the refactor in 2.1.
- **C. Tuple names only in exported code**, converting at the boundary. Two code paths for every statement. Rejected.

**Recommendation: A in phase 1 (display only, because it is nearly free), B from phase 2.**
Phase 1 is thrown away at phase 2 only in its kernel half (a small `levels` side table);
the app half (grouped header) stays.

Rules for B:

- A table has one `depth` (1 means flat, today's behaviour; every existing board stays depth 1 and behaves identically). All paths have that depth; shorter ones are padded with `""` at the end, as pandas does (`("species", "")`).
- `Columns.pairs` becomes `(id, name)` with `name: str | tuple[str, ...]`; `path(cid)` always returns a tuple; `name(cid)` returns what pandas wants (a `str` when `depth == 1`).
- A path is unique as a whole, compared with `names.fold` per label (SPEC 7.2: no two names differing only by case or accents). Labels follow SPEC 7.2 for what they may contain, may be empty except that at least one label of a path is not empty, and the 255 character limit applies to each label.
- `level_names: list[str]` of length `depth` (empty text for none). pivot sets them from the pivoted column names (`sex`) and `value` for the values level.

### 3.2 Row index levels versus the stable `_row` label

Options:

- **A. Real pandas MultiIndex as the row index of the working frame.** Faithful, but `_row` is the stable address of every edit (`edits.py:18`, SPEC 4.1), the viewport, drill-down and the sort permutation. Replacing it breaks all of that. Rejected.
- **B. Label columns: ordinary columns flagged in a per-table `labels: [col id]` list; the frame index stays `_row`.**
  They are real columns for sort, filter, Find, copy, formulas and conditional formats. The grid freezes and styles them. Exported code ends with `set_index([...])`.
- **C. Keep an extra hidden MultiIndex next to `_row`.** Two sources of truth. Rejected.

**Recommendation: B.** Consequences to write down in an ADR (0005):

- Setting or clearing Label columns is table metadata, not an edit-log entry: it changes the shape of the exported frame, not its values. Exported code writes the final `df = df.set_index(["species"])` line after the edits.
- A table with Label columns exports its variable as the *indexed* frame (what a pandas user expects from `pivot_table`). Every consumer's code starts with `src = t.reset_index()`. This replaces the `reset_index(drop=True)` that `script.py:203` writes after each recipe.
- Editing a Label column cell is allowed (it is a column). Duplicate labels are allowed; the grid warns, pandas does not mind.
- Calc tables, sample tables and simulations never have Label columns (their Row name is a different idea).

### 3.3 Formula syntax for a column path

Options:

| Option | Example | Verdict |
|---|---|---|
| `/` separator inside one bracket | `[sales/2023]` | **No.** `/` is legal in real column names (SPEC 7.2 allows any printable character), so `[a/b]` is ambiguous between one column and a path. Any separator needs its own escape rule. |
| Adjacent brackets, one per level | `[sales][2023]` | **Recommended.** No new escape rule: each bracket is a normal SPEC 7.2 column reference (`]` doubled inside). `[sales]` alone is still a column of a flat table. Reads like pandas `df["sales"]["2023"]`. |
| Python tuple inside brackets | `[("sales","2023")]` | No. Mixes Python syntax into the formula language; needs a second quoting layer. |
| The joined display name | `[sales · 2023]` | Accept as a fallback only when it matches a column's joined name exactly, so formulas written against the old flattened names still work after a pivot is switched to keep levels. |

Rules:

- `[a][b]` with nothing between the brackets (no space) is one reference with path `("a","b")`. A space makes it two adjacent expressions, which is a syntax error as today. `sales[a][b]` and `{sales 2026}[a][b]` address another table's column the same way (`tcol` node with a `path`).
- A path shorter than the depth is padded with `""`. So `[species]` finds the Label column `("species","")`, and `[body_mass_g][female]` finds a leaf. If the padded path does not exist but other columns start with it, the reference is a **group** and the error says so with a suggestion: `[body_mass_g] is a group of 2 columns: write [body_mass_g][female] or [body_mass_g][male].`
- Groups as values (`SUM([body_mass_g])` summing across the group, or row-wise `ROWSUM`) are left for phase 6, once there is a clear need. Wildcards (`[body_mass_g][*]`) likewise.
- Level names are not part of paths. No `[sex=female]` form (open question Q4).
- AST: the `col` node keeps `name` for the first label and gets `path` (list); resolution adds `id` as today, so renames of any label rewrite formulas (SPEC 4: formulas are stored as AST with ids).
- Lexer: `lex()` (`formula.py:60`) and `lexer.ts:30` merge adjacent bracket groups into one `column` token whose `value` is the path joined with a private separator or whose `value` becomes an array. Both lexers are tested against `formula_tokens.json`, so the fixture gains cases (`[a][b]`, `[a]]b][c]`, `[a] [b]`, `{t}[a][b]`).
- Rendering: `N.quote_column(path)` writes `[a][b]`, dropping trailing empty labels (`("species","")` renders `[species]`).
- Python code stays `df[("body_mass_g", "female")]`, from `repr`.

### 3.4 What edits mean on a multi-level table

SPEC 4.1 stores each edit as the narrowest pandas indexer. Values: no change (`at`, `loc`, with tuples). Structure:

| Action | Entry and pandas code |
|---|---|
| Rename a leaf (one column) | `rename_column` with `new` a path. pandas `rename` cannot do this on a MultiIndex, so on a table with depth above 1 the code is plain pandas, `df.columns = [new if c == old else c for c in df.columns]`; flat tables keep `df.rename(columns={...})`. |
| Rename a group label | new entry `rename_label`: `{"level": 0, "old": "body_mass_g", "new": "mass", "prefix": []}`; code `df = df.rename(columns={"body_mass_g": "mass"}, level=0)`. For a sub-group (`prefix` non-empty) the code selects with a mask over `df.columns`. Inverse: swap old and new, so revert works (`invert()`, `edits.py:271`). |
| Insert a column in a group | `insert_column` with `name` a path: `df.insert(2, ("body_mass_g", "ratio"), pd.Series(...))`. The grid's "Insert column in group" asks for the group, then the leaf name. |
| Delete a group | `delete_columns` with every id of the group (one entry, `df.drop(columns=[...])`). |
| Move a column to another group | `rename_column` to the new path (it is a rename of a path). |
| Reorder | `reorder_columns` as today, over ids; "move group" is a reorder of its ids. |
| Add or drop a level | not an edit; a recipe (phase 6). |

Derived tables stay read-only: renames of their paths go through `renames[id] = new path`
as now (`board.py:1520`). Reload (`board.py:1234`) matches old and new files by path.

### 3.5 Which recipes produce or consume levels

| Recipe | Today | With levels |
|---|---|---|
| `pivot` | flat; label columns via `reset_index()` | keeps column levels (`columns=[a,b]` or several `values` give depth 2 or 3) and flags the `index` columns as Label columns. Option "Keep levels" defaults on for new pivots; a recipe without the key keeps the old flattening, so old boards compute the same values. |
| `group_by` | `as_index=False` | option `labels: true` flags the keys as Label columns (the frame is unchanged, only the flag and the exported `set_index`). Option "Statistics as a level" (several `fn` per column giving `(col, fn)` paths) in phase 6. |
| `melt` | flat | on a table with levels, `value_vars` are columns; the variable columns are one per level, named by the level names (`var_name=[...]`), which is `melt`'s native behaviour. Phase 6. |
| `transpose` | `flat_columns` at the end | phase 6: column paths become Label columns, Label columns become column levels. |
| **new** `stack` / `unstack` | none | `unstack(level)`: a Label column becomes a column level; `stack(level)`: a column level becomes a Label column. These two are the natural way to move between shapes and are pandas verbs. Phase 6. |
| **new** `swap_levels` / `drop_level` / `add_level` | none | small and cheap once paths exist; phase 6. |
| `join`, `concat` | flat | both inputs padded to the same depth; overlapping paths get the suffix on the top label (`mass_left`); phase 2 includes a test matrix because pandas behaviour for mixed depth is version-dependent (R2). |
| `dedupe`, `view` (sort and filter), `summary`, `clean`, `fit` | flat | work on paths unchanged; `summary` and `fit` produce flat output. |

### 3.6 Protocol shape for headers

`meta()` (`board.py:3101`) is the only place columns are described, and the viewport
(`analysis.py:220`) already addresses columns by id, so the protocol change is small:

```jsonc
// table card meta, additions only
"levels": { "depth": 2, "names": ["value", "sex"], "labels": ["k1"] },
"columns": [
  { "id": "k1", "name": "species",               "path": ["species", ""],            "kind": "text",  ... },
  { "id": "k2", "name": "body_mass_g · female",  "path": ["body_mass_g", "female"],  "kind": "float", ... }
]
```

- `levels` is absent for depth-1 tables with no Label columns, so every old payload is valid.
- `name` is the joined display text (empty labels skipped), used as the title, in menus, plot labels and the Python console. `path` is only for the grid header and the formula editor.
- Column order in `columns` is already the display order, and a group is contiguous only if
  the kernel keeps equal prefixes together. Rule: the recipe output order is kept (pandas pivots are already sorted that way), and `reorder_columns` / "move group" keep groups contiguous. A split group is drawn as two spans, never merged.
- Messages `fetch_viewport`, `card_changed`, edits: no change (they use ids and row labels).

### 3.7 File format versioning and migration

`FORMAT_VERSION = 1` (`persist.py:17`); `load` rejects a larger version (`:78`).

- **Version 2** adds, per table card: `base_cols` entries whose name is a list when the path has depth above 1; `levels: {depth, names}`; `labels: [col id]`; `colids` as a list of `[path, id]` pairs.
- **Parquet.** pandas can write MultiIndex columns to Parquet but flattens them in the schema, so do not depend on it. For a table with levels, write the Parquet with columns named by **column id** (`k1`, `k2`, ...) and take names from `board.json`. That also removes any dependence on name quoting inside Parquet. Flat tables keep their current layout.
- **Writing.** `save()` writes `version: 2` only when some card has depth above 1 or Label columns, so a board without them still opens in older builds (no churn for existing sample `.stb` files).
- **Reading.** `load()` accepts 1 and 2; version 1 needs no migration (all names are strings, depth 1). A `.stb` file is never rewritten silently. A test loads each committed `samples/*.stb` and compares the computed tables with the current build.
- Derived tables are recomputed from recipes (SPEC 11), so only recipe parameters need versioning (`keep_levels`, `labels`): a missing key means the old behaviour.

### 3.8 Things deliberately left out

- Calc tables, Sample tables and Simulations stay flat (ADR 0001, 0002, 0003). Their outputs have no levels; they can consume a table with levels through paths like any card.
- Number formats, validation rules, conditional formats stay per column id; a rule on "the whole group" is a later convenience.
- Row-level `MultiIndex` on a source import that is not a stable label (section 3.2).

## 4. Worked example: penguins, species by sex

Recipe: pivot of `samples/penguins.csv`, index `species`, columns `sex`, values
`body_mass_g` and `flipper_length_mm`, aggregate `mean`. (With one value and one column
variable pandas gives a single column level, `sex`; it only becomes a MultiIndex with two
values or two column variables.)

The DataFrame that pandas builds and that phase 2 keeps (rounded):

```
          body_mass_g         flipper_length_mm
sex            female    male            female   male
species
Adelie         3368.8  4043.5             187.8  192.4
Chinstrap      3527.2  3939.0             191.7  199.9
Gentoo         4679.7  5484.8             212.7  221.5
```

`out.columns.tolist()` after `reset_index()`:
`[('species',''), ('body_mass_g','female'), ('body_mass_g','male'), ('flipper_length_mm','female'), ('flipper_length_mm','male')]`,
level names `[None, 'sex']` (the kernel records `["value", "sex"]`).

**Today**: `flat_columns` turns it into five flat columns `species`, `body_mass_g · female`, ...

**Meta sent to the app (phase 2 and 4)**:

```jsonc
"levels": { "depth": 2, "names": ["value", "sex"], "labels": ["k1"] },
"columns": [
  { "id": "k1", "name": "species",                    "path": ["species", ""] },
  { "id": "k2", "name": "body_mass_g · female",       "path": ["body_mass_g", "female"] },
  { "id": "k3", "name": "body_mass_g · male",         "path": ["body_mass_g", "male"] },
  { "id": "k4", "name": "flipper_length_mm · female", "path": ["flipper_length_mm", "female"] },
  { "id": "k5", "name": "flipper_length_mm · male",   "path": ["flipper_length_mm", "male"] }
]
```

**Grid header** (phase 1 shows the same, with `species` not yet frozen):

```
 #  | species ║  body_mass_g          |  flipper_length_mm
    |         ║  female   |  male     |  female   |  male
 1  | Adelie  ║  3368.8   |  4043.5   |  187.8    |  192.4
```

`║` marks the frozen Label column (phase 4). The sort arrow, filter mark and menu sit on the
leaf row; clicking a group label selects its columns.

What the user can do with it, phase by phase:

- **Phase 1**: sees the table above with spanning headers. Formulas still use the flat name: `=[body_mass_g · male] - [body_mass_g · female]`.
- **Phase 2**: writes `=[body_mass_g][male] - [body_mass_g][female]`; sorts and filters on `[body_mass_g][male]`; the exported script ends with the pivot (`out = src.pivot_table(index=["species"], columns=["sex"], values=["body_mass_g", "flipper_length_mm"], aggfunc="mean", observed=True)`) with no `flat_columns` and the formula as `out[("body_mass_g", "male")] - out[("body_mass_g", "female")]`; plots a leaf (`body_mass_g · male`).
- **Phase 3**: renames the group `body_mass_g` to `mass (g)` (entry: `rename(columns={"body_mass_g": "mass (g)"}, level=0)` on a source copy); adds a formula column `gap` under `mass (g)`; saves and reopens the board with the same header.
- **Phase 4**: `species` is frozen at the left; the script ends with `out = out.set_index(["species"])`, and a downstream group-by starts with `src = out.reset_index()`.
- **Phase 5**: imports a CSV exported from this table (two header rows, one label column) back as the same shape.
- **Phase 6**: `unstack`s `sex` back into a Label column, or `stack`s it; `swap_levels` puts `sex` above `body_mass_g`.

## 5. Phases

Sizes: S is one or two days, M three to five, L one to two weeks of focused work, including
tests and the manual check in the app. Every phase ends with kernel `pytest`, app `vitest`,
a type check, and a look at the real app (the repo rules, section "Checking a UI change").
Each phase is its own branch (`feat/levels-*`), released through `dev` as the repo does today.

### Phase 0: pin pandas behaviour and write the decision (S)

Scope: a spike, no feature. `kernel/tests/test_levels_pandas.py` records what pandas 3.1
does, so later phases do not rely on memory:

- `rename(columns={tuple: ...})` on a MultiIndex (expected: no-op or per-level), and `rename(..., level=0)`;
- `assign(**{...})` with tuples; `df.loc[rows, [tuples]]`; `df.at[row, tuple]`; `insert(pos, tuple, ...)`; `drop(columns=[tuples])`;
- `merge` and `concat` of frames with equal and different column depth, with overlapping paths (suffixes);
- `sort_values([tuples])`; `groupby([...]).agg(**named)` with a MultiIndex frame as input;
- `to_csv` / `to_excel` with MultiIndex columns and `index=False`; round trip of MultiIndex columns through `to_parquet`;
- `pivot_table(...).reset_index()` padding; `melt` on MultiIndex columns.

Files: that test file; `docs/adr/0005-column-paths-and-label-columns.md` (decisions 3.1 to 3.3); `GLOSSARY.md` terms; `SPEC.md` section 7.2 note (the ` · ` rule becomes the display rule, not the identity rule).

Result for the user: nothing visible. For us: the risks R2 and R4 become facts.

### Phase 1: stacked headers on pivots, display only (S to M)

Scope: the cheapest useful step. The kernel still flattens names, so formulas, sort, edits,
plots and export are untouched. It only remembers where the names came from.

- Kernel: `helpers.flat_columns` gains a sibling `split_levels(df)` that returns the flattened frame and `{flat name: path}`; pivot (`recipes.py:115`) records `levels = {"depth", "names", "paths"}` next to `recipe_code`; `TableCard` keeps it (`board.py:80`, not saved, recomputed); `meta()` adds `levels` and `path` (3.6). A column whose name is edited or deleted drops out of the map.
- App: `types.ts` fields; `TableGrid.tsx:267` sets `group` from `path[0]` and a group header height for depth 2 (Glide's native single group row); width of a group label never truncates content (the group takes the sum of its columns; the label wraps or is cut in the middle with a tooltip, per the UI rules).
- Out of scope: depth 3 and above (R3), Label columns, formulas by level.

Tests: kernel, pivot with two values and one column variable gives `levels.paths` and unchanged flat values and `script.py` output; meta of a flat table has no `levels`. App: a pure function in `grid.ts` (`groupSpans(columns)`) with vitest for contiguous, split and padded groups. Manual: screenshot of the penguins pivot at 1280x720 and 150% zoom, light and dark.

User can: see grouped, spanning headers on pivots; nothing else changes.
Heuristic traded off: consistency (the header says `body_mass_g / female` but the formula still needs `[body_mass_g · female]`). Phase 2 removes the gap.

### Phase 2: path names in the kernel, read side (L)

Scope: everything that reads a table with levels works; nothing edits it yet.

- `names.py`: `validate_path`, `quote_column(path)`, `fold_path`; keep `normalize(tuple)` for display.
- `edits.Columns`: `path()`, `depth`, `level_names`, JSON for tuples; `board.py` `colids` as pairs; `Namer.col/tcol` return a path; `Scope.cols` keyed by path text.
- `formula.py` and `lexer.ts`: adjacent brackets, group error, fallback to joined name (3.3). `FormulaInput.tsx` autocomplete inserts paths. Fixture file updated.
- `recipes.py`: pivot keeps the MultiIndex (`keep_levels`, default on for new pivots); fix `_bin`, end-of-run `dedupe` (`:240`), the join/concat padding rule; `plots.py:121-153` flatten before `rename`; `helpers.summary`.
- `script.py`: no `flat_columns` for pivots with levels; script variables of tables with levels stay MultiIndex; the Python console exposes the same frames.
- `fileio.export`: CSV and XLSX of a table with levels, written with the Label columns as the index (header rows and a corner cell), or flattened by a checkbox in the export dialog; whichever phase 0 shows pandas accepts.
- Grid: stacked header from `path` for depth 2 (as phase 1, now fed by real names); depth 3 uses the fallback of drawing the upper levels joined in the group row (`a › b`), pending R3.

Tests (`kernel/tests`): extend `test_names_formula.py` (path quoting, `]` inside labels, padded paths, group error, fallback to joined name, the existing fixtures untouched); `test_board.py` pivot keep-levels with the penguins sample, sort, filter, Find, summary stats, a join of two pivots, a plot over a leaf; `test_reload.py` unaffected; a script round trip test: export, run the script with `runpy`, compare with the board's frames (the M6 criterion in SPEC section 15). App: lexer vitest against the updated fixture; `grid.test.ts` for spans.

User can: pivot with several values or column variables and keep the levels; write formulas by level; sort, filter, search, plot, join and export; get a script that keeps the MultiIndex.
Not yet: edit headers, save and reload (derived tables recompute on open, so this works already; source tables with levels cannot be created before phase 3 or 5).

### Phase 3: editing and saving tables with levels (M)

Scope: source tables (typed or pasted, or detached from a pivot) with levels are editable and persist.

- `edits.py`: tuple-safe `rename_column` (3.4), new `rename_label` with `invert`, `code`, `describe`; `insert_column` takes a path; `delete_columns` by group; `_advance_cols` (`board.py:3221`) and `changes()` follow.
- `board.py`: `cmd_rename_column` accepts a path; new `cmd_rename_group(card, level, prefix, old, new)`; `cmd_insert_column(..., group=...)`; `cmd_detach` (`:1294`) keeps levels; `cmd_add_formula_column(..., group=...)`; reload by path.
- `persist.py`: format version 2 (3.7), Parquet by id, load tests.
- App: `columnMenu` entries (rename group, insert in group, delete group); header click on a group label selects its columns; the add-formula dialog gets a Group field (combo of existing labels, free text allowed); the Changes panel prints group renames.

Tests: `test_board.py` edit log on a MultiIndex source: each op, its `code()` executed on a copy and compared to the board (the existing pattern), revert of `rename_label`, undo; `test_reload.py` with levels; new `test_persist_levels.py`: save, load, compare, and load every `samples/*.stb`. App: menu items by selection.

User can: detach a pivot, rename a group, add a column under a group, delete a group, save and reopen. The Changes panel shows `df = df.rename(columns={"body_mass_g": "mass (g)"}, level=0)`.

### Phase 4: Label columns, the row index levels (L)

Scope: row index levels as first-class frozen columns, and the exported `set_index`.

- Kernel: `TableCard.labels: list[col id]` (saved, v2); `meta().levels.labels`; pivot flags its `index` columns; group_by option `labels` (default on for new group-bys); commands `set_label_columns(card, cols)` and `clear_label_columns` (a table property with undo, not an edit entry, 3.2); `script.py` writes `set_index` after the edits and each consumer begins with `reset_index()`; `recipes.run` input handling: the recipe receives the kernel frame (label columns as columns), so recipe code is unchanged, only the generated `{in0}` becomes `{in0}.reset_index()` when the input card has labels; drill-down (`cmd_drill`, `board.py:1884`) uses the row's label columns plus the column path; Python console exposes the indexed frame; CSV/XLSX export writes them as index.
- App: `freezeColumns`, a distinct header and a right border for Label columns, `Set as label column` / `Clear` in the column menu and the format bar, and a pivot/group-by dialog switch ("Keep as row labels").
- Reload and detach keep the flags.

Tests: kernel, script round trip with labels (indexed variable, consumer `reset_index`), group-by with two keys, drill from a pivot cell on a two-level table, set/clear with undo; app, a vitest for the freeze count and for column menu entries.

User can: see the pandas shape of a table (row labels at the left, column groups on top), change which columns are labels, and get an exported script whose frames have a real MultiIndex.

### Phase 5: import and export of multi-row headers (M)

Scope: bring such files in, and write them out the same way.

- `fileio.inspect`/`read` (`:49`, `:82`): options `header_rows: int` (1 by default) and `label_columns: int`; the preview dialog (`dialogs/Dialogs.tsx`, import dialog) shows the first rows and lets the user mark how many top rows are header and how many left columns are labels, with a guess (leading rows whose cells are mostly empty to the right, or repeated, are headers). CSV: `pd.read_csv(header=[0,1], index_col=[0])`. XLSX: with calamine, merged header cells arrive as the label in the first cell and empty after; forward-fill across the row before building the MultiIndex (this is how `read_excel(header=[0,1])` behaves too; confirm in the spike). `read_code` records the call.
- Name fixes (SPEC 7.2) run on the whole path: empty top labels are filled from the left, `Unnamed: n_level_k` is treated as empty (already done at `names.py:67`), duplicate paths get `(2)` on the leaf label, every change listed in the import preview.
- Export: XLSX writes group labels as merged header cells; CSV writes several header rows.
- Reload (`cmd_reload`) keeps the same options.

Tests: fixtures in `kernel/tests/fixtures/` (a small two-header CSV and XLSX written by a committed script, plus the penguins pivot exported by us and read back); round trip equality; the import preview guess on a one-row header (must stay 1, no regressions in the existing import tests).

User can: open a spreadsheet exported from other tools with grouped headers and get the grid above, and write one.

### Phase 6: reshaping levels (M to L)

Scope: the verbs that move data between rows and column levels, and the conveniences that were left out.

- Recipes `stack`, `unstack`, `swap_levels`, `drop_level`, `add_level`, `transpose` with levels, `melt` with level names, group-by "statistics as a level"; each with `code` and the lineage columns in `input_columns_used`; UI in the reshape menu with the usual dialog rules.
- Formulas: group references as values (`SUM([body_mass_g])` across a group is not obvious, so decide with the user, Q3).
- Grid: header band for depth 3 and above, collapse/expand of a group (a view state, never data), group-wide Number format.
- Inspector: levels panel (level names editable as a rename of the level, stored as `level_names` in a Source table or `renames` in a derived one).

Tests: each recipe against pandas on a small known frame and against its own script; invariants such as `unstack(stack(df))` equals the original up to column order, and values preserved.

User can: move a variable between the header and the row labels, which is the point of working with MultiIndex data.

### Size

| Phase | Size | Cumulative result |
|---|---|---|
| 0 pin pandas, ADR | S | facts |
| 1 stacked headers (display) | S to M | grouped headers on pivots |
| 2 path names, read side | L | formulas, sort, filter, plots, joins, export by level |
| 3 edit and save | M | editable, persistent levels |
| 4 Label columns | L | row index levels, frozen, exported `set_index` |
| 5 import / export of multi-row headers | M | files in and out |
| 6 level reshaping | M to L | stack, unstack, swap, transpose |
| **Total** | **XL: roughly 6 to 8 weeks of focused work** | |

Cheapest useful stopping points: after phase 1 (looks right), after phase 2 (works right
for pivot outputs), after phase 4 (pandas shape complete). Phases 5 and 6 are independent
of each other and can swap.

## 6. Risks

- **R1. Silent wrong results from per-level pandas APIs** (`rename`, `assign`, `merge`). Mitigation: phase 0 tests, a single `rename_path` helper, and a test that runs each exported statement on a copy and compares it with the board (already the pattern for edits).
- **R2. pandas merge and concat with different column depth** is deprecated or flattened depending on the version (pandas 3.x here). Mitigation: always pad to a common depth ourselves, test on the pinned version, fail with a clear message otherwise.
- **R3. Glide Data Grid has one native group row.** Depth 3 and above need either a drawn band above the canvas, synchronised with horizontal scroll through `onVisibleRegionChanged`, or our own header canvas. Mitigation: phase 1 and 2 only need depth 2; a half-day spike before phase 6 decides. A fixed-height canvas inside a CSS-scaled React Flow node already blurs at some zooms (SPEC 3), so the band must redraw at `devicePixelRatio x zoom`.
- **R4. Parquet round trip and `to_csv`/`to_excel` with MultiIndex columns** may not behave as hoped; phase 0 checks, and the design already avoids Parquet MultiIndex (columns by id).
- **R5. Performance.** Tuple lookups in a MultiIndex are slower than string lookups for very wide tables. The viewport reads by column, not by row, so it should not matter; a benchmark on a 2,000-column pivot is part of phase 2 (budget: viewport fetch unchanged within 10%).
- **R6. Scope creep through formulas.** Group-valued references are the slippery part; they stay out until Q3 is answered.
- **R7. Concurrent edits to `board.py` (3,200 lines).** Phase 2 touches about 40 places in it; do it as one reviewable branch, not in pieces.

## 7. Open questions for the user

1. **Pivot default.** Should a pivot that gives several columns (or several values) keep levels by default, or stay flat until the user ticks "Keep levels"? Recommended: keep levels on for new pivots, old boards unchanged.
2. **Label column default for group-by.** Should group-by keys become Label columns by default (pandas' own `groupby` does), or stay plain columns? Recommended: plain columns unless ticked, since a flag changes the exported code and the frozen layout.
3. **Group references in formulas.** Is `SUM([body_mass_g])` (sum over the group, per row) wanted, or only leaves? And do you want a wildcard `[body_mass_g][*]`?
4. **Level names in formulas.** Is `[sex=female]` ever needed, or is position enough?
5. **Depth limit.** Is depth 2 (or 3) enough as a hard limit, which would make phase 6's header work much smaller?
6. **Old flattened names.** Keep accepting `[body_mass_g · male]` forever, or only for boards saved before the change?
7. **Export.** When a table has levels and Label columns, should CSV export default to the multi-row header (round-trips with phase 5) or to flat names (what other tools read most easily)?
