import { countDuplicates, newPlot, reshape } from "../actions";
import { cmd, MenuItem, useStore } from "../store";
import type { ColumnMeta, TableMeta } from "../types";

export function prompt(title: string, label: string, value: string, ok: string, onOk: (v: string) => void) {
  useStore.setState({ dialog: { kind: "prompt", title, label, value, ok, onOk } });
}

export function columnMenu(meta: TableMeta, c: ColumnMeta): MenuItem[] {
  const sort = meta.view.sort;
  const idx = meta.columns.findIndex((x) => x.id === c.id);
  const source = !meta.derived;
  const items: MenuItem[] = [
    { label: "Sort ascending", hint: "A→Z", onClick: () => cmd("sort", { card: meta.id, keys: [[c.id, true]] }) },
    { label: "Sort descending", hint: "Z→A", onClick: () => cmd("sort", { card: meta.id, keys: [[c.id, false]] }) },
    {
      label: "Then by this column",
      hint: "Shift",
      disabled: !sort.length || sort.some(([k]) => k === c.id),
      onClick: () => cmd("sort", { card: meta.id, keys: [...sort, [c.id, true]] }),
    },
    {
      label: "Sort by several columns…",
      onClick: () => {
        const m = useStore.getState().menu;
        useStore.setState({ dialog: { kind: "sort", card: meta.id, cols: [c.id], x: m?.x ?? 200, y: m?.y ?? 200 } });
      },
    },
    { label: "Clear sort", disabled: !sort.length, onClick: () => cmd("clear_sort", { card: meta.id }) },
    "-",
    {
      label: "Filter…",
      onClick: () => {
        const m = useStore.getState().menu;
        useStore.setState({ dialog: { kind: "filter", card: meta.id, col: c.id, x: m?.x ?? 200, y: m?.y ?? 200 } });
      },
    },
    { label: "Clear filter", disabled: !meta.view.filters[c.id], onClick: () => cmd("filter", { card: meta.id, col: c.id, spec: null }) },
    "-",
    {
      label: "Rename…",
      onClick: () => prompt("Rename column", "Column name", c.name, "Rename", (v) => cmd("rename_column", { card: meta.id, col: c.id, name: v })),
    },
  ];
  if (c.formula) items.push({ label: "Edit formula…", onClick: () => useStore.setState({ dialog: { kind: "formula", card: meta.id, col: c.id } }) });
  if (source && !c.formula) {
    for (const k of ["text", "int", "float", "bool", "date"] as const)
      if (k !== c.kind) items.push({ label: `Change type to ${k}`, onClick: () => cmd("retype_column", { card: meta.id, col: c.id, kind: k }) });
  }
  items.push("-");
  if (source)
    items.push(
      {
        label: "Insert column left",
        onClick: () => prompt("Insert column", "Column name", "", "Insert", (v) => cmd("insert_column", { card: meta.id, name: v, pos: idx })),
      },
      {
        label: "Insert column right",
        onClick: () => prompt("Insert column", "Column name", "", "Insert", (v) => cmd("insert_column", { card: meta.id, name: v, pos: idx + 1 })),
      },
    );
  items.push(
    { label: "Formula column…", onClick: () => useStore.setState({ dialog: { kind: "formula", card: meta.id } }) },
    { label: "Conditional format…", onClick: () => useStore.setState({ dialog: { kind: "format", card: meta.id, col: c.id } }) },
    { label: "Count duplicates in column", onClick: () => countDuplicates(meta.id, [c.id]) },
    { label: "Clean…", onClick: () => useStore.setState({ dialog: { kind: "clean", card: meta.id, col: c.id } }) },
    ...(c.kind === "int" || c.kind === "float"
      ? ([{ label: "Fit distributions…", onClick: () => useStore.setState({ dialog: { kind: "fit", card: meta.id, col: c.id } }) }] as MenuItem[])
      : []),
    { label: "Statistics", onClick: () => useStore.setState({ selected: meta.id, selectedCol: { card: meta.id, col: c.id } }) },
    "-",
    {
      label: "Delete column",
      danger: true,
      disabled: meta.derived && !c.formula,
      onClick: () => cmd("delete_columns", { card: meta.id, cols: [c.id] }),
    },
  );
  return items;
}

export function rowMenu(meta: TableMeta, labels: number[], cols: ColumnMeta[], viewRow: number): MenuItem[] {
  const source = !meta.derived;
  const n = labels.length;
  const s = n === 1 ? "" : "s";
  // view position -> position in the table's own order is only known for unsorted, unfiltered views
  const plainView = !meta.view.sort.length && !Object.keys(meta.view.filters).length && !meta.view.rows;
  const items: MenuItem[] = [];
  const op = meta.derived ? meta.origin.recipe?.op : null;
  if (op === "fit" && n === 1) {
    const samples = useStore
      .getState()
      .board.cards.filter((x) => x.kind === "table" && x.sample && !x.sample.resample) as TableMeta[];
    items.push(
      { label: "Use in a new Sample table", hint: "copy", onClick: () => cmd("use_fit", { card: meta.id, row: labels[0] }) },
      ...samples.map((s) => ({ label: `Add to Sample table ${s.name}`, onClick: () => cmd("use_fit", { card: meta.id, row: labels[0], sample: s.id }) })),
      "-",
    );
  }
  if ((op === "group_by" || op === "pivot") && n === 1)
    items.push(
      {
        label: "Show source rows",
        hint: "drill down",
        onClick: async () => {
          const r = await cmd<{ card: string; rows: number }>("drill", { card: meta.id, row: labels[0], col: cols.length === 1 ? cols[0].id : null });
          if (r) useStore.setState({ selected: r.card });
        },
      },
      "-",
    );
  if (cols.length === 1) {
    // filter by the selected cells' values (the kernel reads the raw values, not the display text)
    const c = cols[0];
    const by = (mode: string) => () => cmd("filter_from_cells", { card: meta.id, col: c.id, rows: labels, mode });
    const ranged = c.kind === "int" || c.kind === "float" || c.kind === "date";
    const these = n === 1 ? "this value" : "these values";
    items.push(
      { label: `Only ${these}`, onClick: by("only") },
      { label: `Exclude ${these}`, onClick: by("exclude") },
    );
    if (ranged)
      items.push(
        { label: n === 1 ? "At least this" : "At least the smallest", hint: "≥", onClick: by("min") },
        { label: n === 1 ? "At most this" : "At most the largest", hint: "≤", onClick: by("max") },
      );
    items.push("-");
  }
  return [
    ...items,
    {
      label: `Insert ${n} row${s} above`,
      disabled: !source,
      onClick: () => cmd("insert_rows", { card: meta.id, pos: plainView ? viewRow : null, count: n }),
    },
    {
      label: `Insert ${n} row${s} below`,
      disabled: !source,
      onClick: () => cmd("insert_rows", { card: meta.id, pos: plainView ? viewRow + n : null, count: n }),
    },
    { label: `Delete ${n} row${s}`, danger: true, disabled: !source, onClick: () => cmd("delete_rows", { card: meta.id, rows: labels }) },
    "-",
    {
      label: "Fill down",
      hint: "Ctrl+D",
      disabled: !source || n < 2,
      onClick: () => cmd("fill_down", { card: meta.id, rows: labels, cols: cols.map((c) => c.id) }),
    },
    { label: "Clear cells", hint: "Del", disabled: !source, onClick: () => cmd("clear_cells", { card: meta.id, rows: labels, cols: cols.filter((c) => !c.formula).map((c) => c.id) }) },
    "-",
    { label: "Plot this table", onClick: () => newPlot(meta.id) },
    { label: "Pivot…", onClick: () => reshape("pivot", meta.id) },
    { label: "Group by…", onClick: () => reshape("group_by", meta.id) },
  ];
}
