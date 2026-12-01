// The format bar: a thin strip under a table card's header while some of its columns or
// cells are selected. Number formats (a view setting), the column type and validation.
import { useEffect, useState } from "react";
import { cmd, useStore } from "../store";
import type { ColumnMeta, NumberFormat, TableMeta } from "../types";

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
  return (
    <div className="format-bar nodrag" onMouseDown={(e) => e.stopPropagation()}>
      <span className="fb-label" title={cols.map((c) => c.name).join(", ")}>
        {label}
      </span>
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
    </div>
  );
}
