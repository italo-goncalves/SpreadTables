// The format bar: a thin strip under a table card's header while some of its columns or
// cells are selected. Every action of the column menu (sort, filter, rename, insert, …),
// number formats (a view setting), the column type and validation. Each acts on the whole
// columns of the selection, even when only one cell is selected. The strip wraps onto a
// second line when the card is narrow, so no button is ever hidden.
import { MouseEvent, useEffect, useState } from "react";
import { countDuplicates } from "../actions";
import { cmd, DialogState, useStore } from "../store";
import type { ColumnMeta, NumberFormat, TableMeta } from "../types";
import { I } from "./icons";
import { prompt } from "./menus";

const KINDS: [string, string][] = [
  ["float", "decimal"],
  ["int", "whole"],
  ["text", "text"],
  ["bool", "true/false"],
  ["date", "date"],
];

/** The columns of this card the user has selected (cells or a header), in table order. */
function useSelectedCols(t: TableMeta): ColumnMeta[] {
  const sel = useStore((s) => s.selection);
  const head = useStore((s) => s.selectedCol);
  const ids = sel?.card === t.id && sel.cols.length ? sel.cols : head?.card === t.id ? [head.col] : [];
  return t.columns.filter((c) => ids.includes(c.id));
}

export function FormatBar({ t }: { t: TableMeta }) {
  const cols = useSelectedCols(t);
  const [unit, setUnit] = useState("");
  const first = cols[0];
  const fmt: NumberFormat = (first && t.view.numfmt?.[first.id]) || {};
  useEffect(() => setUnit(fmt.unit ?? ""), [first?.id, fmt.unit]);
  if (!cols.length) return null;
  const numeric = cols.every((c) => c.kind === "int" || c.kind === "float");
  const ids = cols.map((c) => c.id);
  const set = (patch: Partial<NumberFormat>) => {
    const next = { ...fmt, ...patch };
    for (const k of Object.keys(next) as (keyof NumberFormat)[]) if (next[k] === undefined || next[k] === false || next[k] === "") delete next[k];
    cmd("set_number_format", { card: t.id, cols: ids, fmt: Object.keys(next).length ? next : null });
  };
  const dec = fmt.decimals;
  const plain = !t.derived && cols.every((c) => !c.formula);
  const kinds = new Set(cols.map((c) => c.kind));
  const ruled = cols.some((c) => c.rule);
  const label = cols.length === 1 ? first.name : `${cols.length} columns`;
  const one = cols.length === 1;
  const oneWhy = one ? undefined : "Select one column for this";
  const sorted = t.view.sort.length > 0;
  const filtered = cols.filter((c) => t.view.filters[c.id]);
  const idx = t.columns.findIndex((c) => c.id === first.id);
  const lastIdx = t.columns.findIndex((c) => c.id === cols[cols.length - 1].id);
  const deletable = cols.filter((c) => !t.derived || c.formula);
  const sortDone = (asc: boolean) => cmd("sort", { card: t.id, keys: ids.map((id) => [id, asc]) });
  // boxes that open next to the button that asked for them
  const near = (e: MouseEvent, make: (x: number, y: number) => DialogState) => {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    useStore.setState({ dialog: make(r.left, r.bottom + 4) });
  };
  const insert = (pos: number) =>
    prompt("Insert column", "Column name", "", "Insert", (v) => cmd("insert_column", { card: t.id, name: v, pos }));
  const fitCol = cols.find((c) => c.kind === "int" || c.kind === "float");
  return (
    <div className="format-bar nodrag" onMouseDown={(e) => e.stopPropagation()}>
      <span className="fb-label" title={cols.map((c) => c.name).join(", ")}>
        {label}
      </span>
      <button className="btn icon" title={one ? "Sort ascending (A→Z, 1→9)" : "Sort ascending by these columns, in table order"} aria-label="Sort ascending" onClick={() => sortDone(true)}>
        <I.sortAsc />
      </button>
      <button className="btn icon" title={one ? "Sort descending (Z→A, 9→1)" : "Sort descending by these columns, in table order"} aria-label="Sort descending" onClick={() => sortDone(false)}>
        <I.sortDesc />
      </button>
      <button
        className="btn icon"
        title="Sort by several columns…"
        aria-label="Sort by several columns"
        onClick={(e) => near(e, (x, y) => ({ kind: "sort", card: t.id, cols: ids, x, y }))}
      >
        <I.sortMany />
      </button>
      <button className="btn icon" title={sorted ? "Clear sort" : "This table is not sorted"} aria-label="Clear sort" disabled={!sorted} onClick={() => cmd("clear_sort", { card: t.id })}>
        <I.sortOff />
      </button>
      <span className="sep" />
      <button
        className={`btn icon${filtered.length ? " on" : ""}`}
        title={oneWhy ?? (filtered.length ? "Change the filter…" : "Filter…")}
        aria-label="Filter"
        disabled={!one}
        onClick={(e) => near(e, (x, y) => ({ kind: "filter", card: t.id, col: first.id, x, y }))}
      >
        <I.filter />
      </button>
      <button
        className="btn icon"
        title={filtered.length ? "Clear filter" : "No filter on this column"}
        aria-label="Clear filter"
        disabled={!filtered.length}
        onClick={() => filtered.forEach((c) => cmd("filter", { card: t.id, col: c.id, spec: null }))}
      >
        <I.filterOff />
      </button>
      <span className="sep" />
      {numeric && (
        <>
          <button className="btn icon" title="Fewer decimals" disabled={dec === 0} onClick={() => set({ decimals: Math.max(0, (dec ?? 3) - 1) })}>
            .0←
          </button>
          <button className="btn icon" title="More decimals" disabled={dec === 12} onClick={() => set({ decimals: Math.min(12, (dec ?? 1) + 1) })}>
            .00→
          </button>
          <button className={`btn icon${fmt.percent ? " on" : ""}`} title="Percent (×100)" aria-pressed={!!fmt.percent} onClick={() => set({ percent: !fmt.percent })}>
            %
          </button>
          <button className={`btn icon${fmt.thousands ? " on" : ""}`} title="Thousands separator" aria-pressed={!!fmt.thousands} onClick={() => set({ thousands: !fmt.thousands })}>
            1,000
          </button>
          <button className={`btn icon${fmt.sci ? " on" : ""}`} title="Scientific notation" aria-pressed={!!fmt.sci} onClick={() => set({ sci: !fmt.sci })}>
            1e3
          </button>
          <input
            className="input fb-unit"
            placeholder="unit"
            title="A unit shown after each number"
            value={unit}
            onChange={(e) => setUnit(e.target.value)}
            onKeyDown={(e) => {
              e.stopPropagation();
              if (e.key === "Enter") set({ unit });
            }}
            onBlur={() => unit !== (fmt.unit ?? "") && set({ unit })}
          />
          {Object.keys(fmt).length > 0 && (
            <button className="btn" title="Show these numbers as before" onClick={() => cmd("set_number_format", { card: t.id, cols: ids, fmt: null })}>
              Default
            </button>
          )}
          <span className="sep" />
        </>
      )}
      {plain && (
        <>
          <select
            className="input fb-kind"
            title="Column type"
            value={kinds.size === 1 ? first.kind : ""}
            onChange={(e) => ids.forEach((id) => cmd("retype_column", { card: t.id, col: id, kind: e.target.value }))}
          >
            {kinds.size !== 1 && <option value="">mixed</option>}
            {KINDS.map(([k, l]) => (
              <option key={k} value={k}>
                {l}
              </option>
            ))}
          </select>
          <button
            className={`btn${ruled ? " on" : ""}`}
            title="What these columns may hold: allowed values, a range, required"
            onClick={() => useStore.setState({ dialog: { kind: "validation", card: t.id, cols: ids } })}
          >
            {ruled ? "Validation ✓" : "Validation…"}
          </button>
        </>
      )}
      <span className="sep" />
      <button
        className="btn icon"
        title={oneWhy ?? "Rename…"}
        aria-label="Rename column"
        disabled={!one}
        onClick={() => prompt("Rename column", "Column name", first.name, "Rename", (v) => cmd("rename_column", { card: t.id, col: first.id, name: v }))}
      >
        <I.rename />
      </button>
      {one && first.formula && (
        <button className="btn icon" title="Edit formula…" aria-label="Edit formula" onClick={() => useStore.setState({ dialog: { kind: "formula", card: t.id, col: first.id } })}>
          <I.fx />
        </button>
      )}
      <button
        className="btn icon"
        title={t.derived ? "Columns of a derived table come from its recipe" : "Insert column left"}
        aria-label="Insert column left"
        disabled={t.derived}
        onClick={() => insert(idx)}
      >
        <I.colLeft />
      </button>
      <button
        className="btn icon"
        title={t.derived ? "Columns of a derived table come from its recipe" : "Insert column right"}
        aria-label="Insert column right"
        disabled={t.derived}
        onClick={() => insert(lastIdx + 1)}
      >
        <I.colRight />
      </button>
      <button className="btn" title="New column computed by a formula" onClick={() => useStore.setState({ dialog: { kind: "formula", card: t.id } })}>
        <I.plus /> ƒ column
      </button>
      <span className="sep" />
      <button className="btn icon" title="Conditional format…" aria-label="Conditional format" onClick={() => useStore.setState({ dialog: { kind: "format", card: t.id, col: first.id } })}>
        <I.palette />
      </button>
      <button className="btn icon" title={one ? "Count duplicates in this column" : "Count rows that repeat in these columns"} aria-label="Count duplicates" onClick={() => countDuplicates(t.id, ids)}>
        <I.dupes />
      </button>
      <button className="btn icon" title={oneWhy ?? "Clean…"} aria-label="Clean" disabled={!one} onClick={() => useStore.setState({ dialog: { kind: "clean", card: t.id, col: first.id } })}>
        <I.clean />
      </button>
      <button
        className="btn icon"
        title={fitCol ? "Fit distributions…" : "Fitting needs a number column"}
        aria-label="Fit distributions"
        disabled={!fitCol}
        onClick={() => fitCol && useStore.setState({ dialog: { kind: "fit", card: t.id, col: fitCol.id } })}
      >
        <I.curve />
      </button>
      <button
        className="btn icon"
        title={oneWhy ?? "Statistics in the side panel"}
        aria-label="Statistics"
        disabled={!one}
        onClick={() => useStore.setState({ selected: t.id, selectedCol: { card: t.id, col: first.id } })}
      >
        <I.stats />
      </button>
      <span className="sep" />
      <button
        className="btn icon danger"
        title={deletable.length ? (one ? "Delete column (Ctrl Z brings it back)" : `Delete ${deletable.length} columns (Ctrl Z brings them back)`) : "Columns of a derived table come from its recipe; detach it to delete them"}
        aria-label="Delete column"
        disabled={!deletable.length}
        onClick={() => cmd("delete_columns", { card: t.id, cols: deletable.map((c) => c.id) })}
      >
        <I.trash />
      </button>
    </div>
  );
}
