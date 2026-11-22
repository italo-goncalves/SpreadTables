# SpreadTables: background and existing-tool survey

Written 2026-11-21 from a conversation about what kind of app was wanted and
whether it already exists.

## The idea

A spreadsheet-like app that works as a UI for pandas:

- Instead of one infinite grid, a **board** holding a number of **finite tables**,
  plus **plots**, all visible together.
- Tables can be **interactively sorted, edited and organized** (cell editing, row and
  column operations), like in a spreadsheet.
- Reshaping is one click: for example, **pivot** a table or turn it into **long form
  (melt)**, producing a new table on the board.
- **Joins** between tables are possible.
- Positioned **between Excel and a node-based tool** such as Orange: more direct and
  editable than a pipeline of widgets, more structured than a single grid.

## What was checked

| Tool | Verdict |
|---|---|
| **Tableau / Power BI** | Can pivot, unpivot and join, but as a separate data-preparation stage (Tableau Prep, Power Query), not as editable tables on a board next to the plots. Neither runs natively on Linux. Not a fit. |
| **Tablexplore** | Closest in features (pandas-based, pivot, merge, join, plots, Python console), but one table at a time and **abandoned**: last push June 2023, last release May 2022. |
| **Pretzel** | Had chained transform blocks and a canvas on its roadmap, but the organization's recent activity is on other projects, so it looks **dead or pivoted**. The main repository was not directly confirmed. |
| **Orange Data Mining** | Active (release 3.41.0 on 2026-11-08, push on 2026-11-20). Has **Pivot Table**, **Melt**, **Merge Data**, **Concatenate**, **Group by**, **Transpose** and many plots. But it is a **flow of widgets**, aimed at machine learning, not a board of editable tables. The user judged it was not what they wanted. |
| **KNIME** | Similar node-based idea to Orange, heavier. Mentioned, not examined. |
| **VisiData** | Terminal tool with sorting, editing, pivot, melt, joins and quick plots, in Ubuntu's repositories. Rejected by the user: not graphical and no board. |
| **Mito, Quadratic** | Spreadsheets with Python or pandas, but still grid-based. Mentioned, not examined. |
| **Research prototypes** (OpenRoundup, Buckaroo) | Multi-table wrangling interfaces, but no installable Linux release found. |

Claims about Orange's widgets and release dates, and the repository activity of
Tablexplore, were checked against Orange's widget catalog and the GitHub API. The
descriptions of KNIME, Mito, Quadratic and VisiData come from general knowledge and
were not verified.

## Conclusion

No polished, maintained app was found that offers a board of editable tables with
sorting, cell editing, pivot, melt, joins and plots on top of pandas. This looks like
a real gap, which is the reason for this project.

## Proposed first version (not started)

- **Form:** local web app: Python with pandas for the data, a small local server, and
  a browser page for the board.
- **Board:** draggable, resizable cards. Each card is a table or a plot.
- **Tables:** sort, filter, in-place cell editing, add and delete rows and columns.
- **Table actions:** pivot, melt and group-by create a new card from the selected one.
  Join is a dialog where the user picks two tables, key columns and the join type.
- **Plots:** a card that plots a chosen table with columns chosen from dropdowns.
- **Persistence:** save and reload the whole board as a file.
- **Optional:** show the equivalent pandas code for each step.
- **Input:** CSV and Excel import.

## Open questions

- Is a browser tab acceptable, or is a standalone window wanted?
- Is the feature set above the right first slice?
- Confirm the formats to import and export.
