// Sample tables (SPEC 17.6): random draws and bootstrap resamples, with a seed.
import { useState } from "react";
import { FormulaInput } from "../formula/FormulaInput";
import { cmd, useStore } from "../store";
import type { TableMeta } from "../types";
import { I } from "../components/icons";
import { Dialog } from "./Dialogs";

const close = () => useStore.setState({ dialog: null });
const newSeed = () => 1 + Math.floor(Math.random() * 2147483646);

/** New Sample table (with `source`: a bootstrap resample of it), or edit one (`card`). */
export function SampleDialog({ card, source }: { card?: string; source?: string }) {
  const cards = useStore((s) => s.board.cards);
  const t = card ? (cards.find((c) => c.id === card) as TableMeta | undefined) : undefined;
  const info = t?.sample;
  const src = (t ? cards.find((c) => c.id === t.origin.recipe?.inputs[0]) : cards.find((c) => c.id === source)) as TableMeta | undefined;
  const [n, setN] = useState(info?.n ?? (src ? src.nrows : 1000));
  const [seed, setSeed] = useState(info?.seed ?? newSeed());
  const [mode, setMode] = useState(info?.resample?.mode ?? "plain");
  const [by, setBy] = useState(info?.resample?.by ?? src?.columns[0]?.name ?? "");
  const [block, setBlock] = useState(info?.resample?.block ?? 10);
  const [cols, setCols] = useState<{ name: string; text: string }[]>(
    info?.columns.map((c) => ({ name: c.name, text: c.text })) ?? (src ? [] : [{ name: "x", text: "=NORMAL(0, 1)" }]),
  );
  const numeric = [...cols.map((c) => c.name), ...(src?.columns.filter((c) => c.kind === "int" || c.kind === "float").map((c) => c.name) ?? [])];
  const [corrCols, setCorrCols] = useState<string[]>(info?.corr?.cols ?? []);
  const [matrix, setMatrix] = useState<number[][]>(info?.corr?.matrix ?? []);
  const [busy, setBusy] = useState(false);
  const setCol = (i: number, p: Partial<{ name: string; text: string }>) => setCols(cols.map((c, j) => (j === i ? { ...c, ...p } : c)));
  const pickCorr = (name: string) => {
    const next = corrCols.includes(name) ? corrCols.filter((c) => c !== name) : [...corrCols, name];
    setMatrix(next.map((a, i) => next.map((b, j) => (i === j ? 1 : (matrix[corrCols.indexOf(a)]?.[corrCols.indexOf(b)] ?? 0)))));
    setCorrCols(next);
  };
  const setR = (i: number, j: number, v: number) => setMatrix(matrix.map((row, a) => row.map((x, b) => ((a === i && b === j) || (a === j && b === i) ? v : x))));
  const resample = src ? { mode, by: mode === "strata" ? src.columns.find((c) => c.name === by)?.id ?? by : undefined, block } : undefined;
  const go = async () => {
    setBusy(true);
    const columns = cols.filter((c) => c.name.trim() || c.text.trim());
    const corr = corrCols.length >= 2 ? { cols: corrCols, matrix } : undefined;
    let r: unknown;
    if (t) r = await cmd("edit_sample", { card: t.id, n: mode === "strata" ? undefined : n, seed, columns, resample, corr, no_corr: !corr });
    else {
      const out = await cmd<{ card: string }>("new_sample_table", { n: mode === "strata" ? 0 : n, seed, columns, source: src?.id ?? null, resample });
      if (out && corr) await cmd("edit_sample", { card: out.card, corr });
      if (out) useStore.setState({ selected: out.card });
      r = out;
    }
    setBusy(false);
    if (r) close();
  };
  return (
    <Dialog
      wide
      title={t ? `Sample table · ${t.name}` : src ? `Bootstrap resample of ${src.name}` : "New Sample table"}
      foot={
        <>
          <span className="muted small" style={{ marginRight: "auto" }}>
            Draws exist only in Sample tables; the same seed always gives the same numbers.
          </span>
          <button className="btn" onClick={close}>
            Cancel
          </button>
          <button className="btn primary" disabled={busy || (!src && !cols.length)} onClick={go}>
            {t ? "Apply" : "Create"}
          </button>
        </>
      }
    >
      <div className="grid2">
        {src && (
          <div className="field">
            <label>Rows of {src.name}, drawn with replacement</label>
            <select className="input" value={mode} onChange={(e) => setMode(e.target.value as typeof mode)}>
              <option value="plain">any row, any number of times</option>
              <option value="strata">within groups, each group keeping its size</option>
              <option value="block">in runs of consecutive rows (ordered data)</option>
            </select>
          </div>
        )}
        {mode !== "strata" || !src ? (
          <div className="field">
            <label>Rows</label>
            <input className="input num" type="number" min={1} max={1000000} value={n} onChange={(e) => setN(Math.max(1, Math.floor(+e.target.value || 1)))} />
          </div>
        ) : (
          <div className="field">
            <label>Groups from</label>
            <select className="input" value={by} onChange={(e) => setBy(e.target.value)}>
              {src.columns.map((c) => (
                <option key={c.id}>{c.name}</option>
              ))}
            </select>
          </div>
        )}
        {src && mode === "block" && (
          <div className="field">
            <label>Rows per run</label>
            <input className="input num" type="number" min={1} value={block} onChange={(e) => setBlock(Math.max(1, Math.floor(+e.target.value || 1)))} />
          </div>
        )}
        <div className="field">
          <label>Seed</label>
          <div style={{ display: "flex", gap: 6 }}>
            <input className="input num" type="number" value={seed} onChange={(e) => setSeed(Math.floor(+e.target.value || 1))} />
            <button className="btn outline" title="A new seed: new draws" onClick={() => setSeed(newSeed())}>
              New
            </button>
          </div>
        </div>
      </div>
      <div className="field">
        <label>Columns {src && "(added to each resampled row; may use its columns)"}</label>
        {cols.map((c, i) => (
          <div key={i} style={{ display: "grid", gridTemplateColumns: "140px 1fr 28px", gap: 6, marginBottom: 6, alignItems: "start" }}>
            <input className="input" value={c.name} placeholder="name" onChange={(e) => setCol(i, { name: e.target.value })} />
            <FormulaInput compact noCheck value={c.text} onChange={(v) => setCol(i, { text: v })} card={t?.id ?? src?.id ?? null} placeholder="=NORMAL(0, 1)" />
            <button className="btn icon" title="Remove" onClick={() => setCols(cols.filter((_, j) => j !== i))}>
              <I.close />
            </button>
          </div>
        ))}
        {info?.columns.some((c) => c.error) && (
          <div className="fx-msg err">
            {info.columns
              .filter((c) => c.error)
              .map((c) => `${c.name}: ${c.error}`)
              .join(" · ")}
          </div>
        )}
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          <button className="btn outline" onClick={() => setCols([...cols, { name: `x${cols.length + 1}`, text: "=NORMAL(0, 1)" }])}>
            <I.plus /> Add column
          </button>
          <span className="muted small" style={{ alignSelf: "center" }}>
            Draws: NORMAL, LOGNORMAL, UNIFORM, TRIANGULAR, PERT, GAMMA, BETA, POISSON, CHOICE, RESAMPLE… (F1 lists them all)
          </span>
        </div>
      </div>
      <div className="field">
        <label>Rank correlation between columns (optional)</label>
        <div className="similar-values">
          {numeric.map((name) => (
            <button key={name} className={`chip${corrCols.includes(name) ? " flow" : " muted"}`} onClick={() => pickCorr(name)}>
              {name}
            </button>
          ))}
        </div>
        {corrCols.length >= 2 && (
          <table className="corr-grid">
            <tbody>
              <tr>
                <th />
                {corrCols.map((c) => (
                  <th key={c}>{c}</th>
                ))}
              </tr>
              {corrCols.map((a, i) => (
                <tr key={a}>
                  <th>{a}</th>
                  {corrCols.map((b, j) => (
                    <td key={b}>
                      {i === j ? (
                        "1"
                      ) : j > i ? (
                        <input className="input num" type="number" min={-1} max={1} step={0.05} value={matrix[i]?.[j] ?? 0} onChange={(e) => setR(i, j, Math.max(-1, Math.min(1, +e.target.value || 0)))} />
                      ) : (
                        <span className="muted">{matrix[i]?.[j] ?? 0}</span>
                      )}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <div className="muted small">Each column keeps its own distribution; only the order of its values changes (Iman–Conover).</div>
      </div>
    </Dialog>
  );
}
