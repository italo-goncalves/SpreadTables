# SpreadTables

A board of finite, editable tables and plots, backed by pandas. Import CSV or Excel
files, edit cells like a spreadsheet, and create linked tables with pivot, melt, group-by,
join, stack, transpose and de-duplication. Derived tables, formula columns, calc values
and plots recompute when their sources change, and the whole board exports as a
readable pandas script.

<p align="center"><img src="design/icon/png/spreadtables-128.png" width="96" alt="SpreadTables icon: two green tables joined by orange edges into a third"></p>

- [SPEC.md](SPEC.md): the design. [NOTES.md](NOTES.md): decisions taken while building.
- `kernel/`: the Python package `spreadtables_kernel` (pandas, the formula language,
  the edit log, recipes, file formats) with its tests.
- `app/`: the React interface and the Tauri desktop shell (`app/src-tauri`).
- `samples/`: MPG and Iris, and `demo.stb`, a board built from them;
  `cinética de flotação.stb`, a flotation kinetics spreadsheet converted to a board
  (board functions for five models, parameter tables and a solver setup);
  `particle size distribution.stb`, Rosin-Rammler curves and three-curve mixtures fitted
  to five laser granulometer samples (a Markdown note, calc tables holding parameters
  and fit errors, cell references, solver setups split by sample, log-axis plots).

## Install

From the repository's [Releases](https://github.com/italo-goncalves/SpreadTables/releases)
page:

- **Windows:** download `SpreadTables_…_x64-setup.exe` and run it. It installs for your
  user only, so no administrator rights are needed. The installer is not code-signed, so
  Windows SmartScreen may warn: choose **More info**, then **Run anyway**.
- **Linux:** the `.deb` for Debian and Ubuntu (`sudo apt install ./SpreadTables_…_amd64.deb`),
  or the `.AppImage` for other distributions (make it executable, then run it).

On first start the app downloads Python and its packages (pandas,
pyarrow, SciPy, IPython) into its data folder, which takes a minute or two; later starts
are quick. `.stb` boards then open with SpreadTables when double-clicked.

New releases are built by `.github/workflows/release.yml` whenever a version tag is
pushed:

```bash
git tag v0.1.0 && git push origin v0.1.0
```

## Run it

You need Python 3.12+, Node 20+ and, for the desktop build, Rust and the WebKitGTK
development packages (Debian/Ubuntu: `libwebkit2gtk-4.1-dev libxdo-dev
libayatana-appindicator3-dev librsvg2-dev build-essential`).

Set up the kernel environment once:

```bash
cd kernel && python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
```

Install the front-end packages once:

```bash
cd app && npm install
```

**Desktop app** (starts the kernel itself):

```bash
cd app && npx tauri dev
```

**In a browser** (two terminals):

```bash
cd app && npm run kernel
```

```bash
cd app && npm run dev
```

Then open http://127.0.0.1:5183. Open `samples/demo.stb` from the toolbar to see
a finished board.

## Test

```bash
cd kernel && .venv/bin/python -m pytest
```

```bash
cd app && npm test
```

## Using it

- **Import** a CSV, TSV or Excel file (`Ctrl I`). Column names are cleaned so they work in
  formulas and code; every change is listed. In the desktop app you can also drop files on
  the window, or on an empty table to fill it.
- **Edit** cells by typing; paste blocks from a spreadsheet; `Ctrl D` fills down; `Del`
  clears. Every edit is stored as a pandas `df.at[...]`/`df.loc[...]` statement, listed in
  the inspector's *Changes*, where single edits can be reverted.
- **Sort and filter** from the column header menu (right-click a header). They change the
  view only; *Current view as new table* makes them permanent.
- **Reshape** from the card's ⋯ menu or `Ctrl K`. The result is a new card, linked by an
  orange edge and recomputed whenever the source changes. *Freeze* pauses it; *Detach*
  turns it into an editable table.
- **Formulas**: add a formula column (`=ROUND([mpg] * 0.425, 2)`), or a calc card of named
  values (`mean mpg = MEAN(mpg[mpg])`) that any formula can use (`[mpg] > {mean mpg}`).
- **Functions**: define your own (`FIRST_ORDER(t, Rinf, k) = [Rinf] * (1 - EXP(-[k] * [t]))`)
  with typed variables, and call them in any formula with columns filling the variables.
- **Blank tables** with typed columns. A one-row table works as a set of parameters:
  `=[x] * params[k]` uses its value.
- **Solver**: minimise, maximise or reach a target for a calc value by changing the
  number cells of tables it depends on, with bounds and constraints. The result is one
  undoable edit.
- **Plot** a table from its card; choose mark and columns in the inspector. Hover a
  series to see which columns it comes from. Split it into panels by a column, use
  logarithmic axes, and pan or zoom with the card's toolbar. *Pairs* plots every pair of
  the chosen columns.
- **PCA** (reshape menu), classical or robust to outliers: a table of components and a
  pairs plot of them with the loadings as arrows.
- **Tabs**: each open board has a tab (`Ctrl N` new, `Ctrl W` close, `Ctrl Tab` next).
  In the desktop app, double-clicking a `.stb` file or running `spreadtables file.stb`
  opens it in a tab of the window already open.
- **Save** the board as a `.stb` file (`Ctrl S`), or export tables to CSV/XLSX
  and the whole board to a `.py` script.
- **Recover** unsaved boards after a crash: the desktop app offers them at the next start.

## License

MIT; see [LICENSE](LICENSE).
