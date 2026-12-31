// Principal components: chosen number columns, the method and its settings. The result is a
// table with the components as new columns, and a pairs plot of them with the loadings.
import { useState } from "react";
import { NumberField } from "../components/NumberField";
import { cmd, useStore } from "../store";
import type { TableMeta } from "../types";
import { Dialog } from "./Dialogs";

const close = () => useStore.setState({ dialog: null });
const METHODS = [
  ["classical", "Classical", "Every value counts the same."],
  ["rows", "Robust to outlying rows", "Centre and spread come from the rows that agree best (minimum covariance determinant). Adds each row's distance and whether it is an outlier."],
  ["cells", "Robust to bad cells", "Splits the values into a pattern the columns share and a few bad cells (principal component pursuit), and uses the pattern. Adds the number of bad cells of each row. Works best with many columns."],
] as const;

export function PcaDialog({ card, edit }: { card: string; edit?: string }) {
  const t = useStore((s) => s.board.cards.find((c) => c.id === card)) as TableMeta | undefined;
  const old = useStore((s) => s.board.cards.find((c) => c.id === edit)) as TableMeta | undefined;
  const r = old?.origin.recipe;
  const numeric = t?.columns.filter((c) => c.kind === "int" || c.kind === "float") ?? [];
  const [cols, setCols] = useState<string[]>((r?.cols as string[] | undefined)?.filter((id) => numeric.some((c) => c.id === id)) ?? numeric.map((c) => c.id));
  const [p, setP] = useState({
    method: "classical", components: 3, standardize: true, outlier_pct: 25, flag_pct: 97.5, strength: 1, iterations: 500,
    ...(Object.fromEntries(Object.entries(r ?? {}).filter(([k]) => !["op", "inputs", "cols"].includes(k))) as object),
  });
  const [busy, setBusy] = useState(false);
  if (!t) return null;
  const set = (x: Partial<typeof p>) => setP({ ...p, ...x });
  const go = async () => {
    setBusy(true);
    const params = { ...p, components: Math.min(p.components, cols.length) };
    const out = edit ? await cmd("edit_recipe", { card: edit, params: { cols, ...params } }) : await cmd<{ plot: string }>("pca", { card, cols, ...params });
    setBusy(false);
    if (!out) return;
    if (!edit) useStore.setState({ selected: out.plot });
    close();
  };
  return (
    <Dialog
      title={`PCA · ${t.name}`}
      foot={
        <>
          <span className="muted small" style={{ marginRight: "auto" }}>
            {cols.length < 2 ? "Choose at least two number columns." : "Rows with a missing value in these columns get no components."}
          </span>
          <button className="btn" onClick={close}>
            Cancel
          </button>
          <button className="btn primary" disabled={busy || cols.length < 2} onClick={go}>
            {busy ? "Computing…" : edit ? "Update PCA" : "Run PCA"}
          </button>
        </>
      }
    >
      <div className="field">
        <label>Columns</label>
        <div className="colpick">
          {numeric.map((c) => {
            const on = cols.includes(c.id);
            return (
              <button key={c.id} className={on ? "on" : ""} aria-pressed={on} onClick={() => setCols(on ? cols.filter((x) => x !== c.id) : numeric.filter((x) => x.id === c.id || cols.includes(x.id)).map((x) => x.id))}>
                {c.name}
              </button>
            );
          })}
          {!numeric.length && <span className="muted small">This table has no number columns.</span>}
        </div>
      </div>
      <div className="field">
        <label>Method</label>
        <div className="colpick">
          {METHODS.map(([m, label]) => (
            <button key={m} className={p.method === m ? "on" : ""} aria-pressed={p.method === m} onClick={() => set({ method: m })}>
              {label}
            </button>
          ))}
        </div>
        <div className="muted small">{METHODS.find(([m]) => m === p.method)?.[2]}</div>
      </div>
      <div className="grid2">
        <div className="field">
          <label>Components</label>
          <NumberField value={p.components} min={2} max={8} integer onChange={(v) => set({ components: v })} />
        </div>
        {p.method === "rows" && (
          <>
            <div className="field">
              <label>Outlying rows, at most</label>
              <NumberField value={p.outlier_pct} min={0} max={50} unit="%" onChange={(v) => set({ outlier_pct: v })} />
            </div>
            <div className="field">
              <label>Flag rows farther out than this share of normal data</label>
              <NumberField value={p.flag_pct} min={50} max={99.99} unit="%" onChange={(v) => set({ flag_pct: v })} />
            </div>
          </>
        )}
        {p.method === "cells" && (
          <>
            <div className="field">
              <label>Penalty on bad cells (lower finds more)</label>
              <NumberField value={p.strength} min={0.1} max={10} unit="×" onChange={(v) => set({ strength: v })} />
            </div>
            <div className="field">
              <label>Iterations, at most</label>
              <NumberField value={p.iterations} min={10} max={5000} integer onChange={(v) => set({ iterations: v })} />
            </div>
          </>
        )}
      </div>
      <label className="fb-check">
        <input type="checkbox" checked={p.standardize} onChange={(e) => set({ standardize: e.target.checked })} /> Give every column the same weight (standardize). Turn off only when all
        columns share a unit.
      </label>
    </Dialog>
  );
}
