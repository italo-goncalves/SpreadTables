// Fitting distributions (SPEC 17.8): chosen columns against chosen families in one step.
import { useState } from "react";
import { cmd, useStore } from "../store";
import type { TableMeta } from "../types";
import { Dialog } from "./Dialogs";

const close = () => useStore.setState({ dialog: null });
const CONTINUOUS = ["normal", "lognormal", "gamma", "weibull", "exponential", "uniform", "triangular", "beta"];
const DISCRETE = ["poisson", "negbinomial", "geometric", "bernoulli"];

export function FitDialog({ card, col }: { card: string; col?: string }) {
  const t = useStore((s) => s.board.cards.find((c) => c.id === card)) as TableMeta | undefined;
  const numeric = t?.columns.filter((c) => c.kind === "int" || c.kind === "float") ?? [];
  const [cols, setCols] = useState<string[]>(col ? [col] : numeric.slice(0, 1).map((c) => c.id));
  const wholeOnly = cols.length > 0 && cols.every((id) => t?.columns.find((c) => c.id === id)?.kind === "int");
  const [fams, setFams] = useState<string[]>(wholeOnly ? ["poisson", "negbinomial", "normal"] : ["normal", "lognormal", "gamma", "weibull"]);
  const [by, setBy] = useState("");
  const [busy, setBusy] = useState(false);
  if (!t) return null;
  const toggle = (list: string[], set: (v: string[]) => void, v: string) => set(list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);
  const go = async () => {
    setBusy(true);
    const r = await cmd<{ card: string }>("fit_distributions", { card, cols, families: fams, by: by || null });
    setBusy(false);
    if (r) {
      useStore.setState({ selected: r.card });
      close();
    }
  };
  return (
    <Dialog
      title={`Fit distributions · ${t.name}`}
      foot={
        <>
          <span className="muted small" style={{ marginRight: "auto" }}>
            Maximum likelihood; a fit table ranked by AIC, a density plot and a Q–Q plot.
          </span>
          <button className="btn" onClick={close}>
            Cancel
          </button>
          <button className="btn primary" disabled={busy || !cols.length || !fams.length} onClick={go}>
            Fit
          </button>
        </>
      }
    >
      <div className="field">
        <label>Columns</label>
        <div className="similar-values">
          {numeric.map((c) => (
            <button key={c.id} className={`chip${cols.includes(c.id) ? " flow" : " muted"}`} onClick={() => toggle(cols, setCols, c.id)}>
              {c.name}
            </button>
          ))}
          {!numeric.length && <span className="muted small">This table has no number columns.</span>}
        </div>
      </div>
      <div className="field">
        <label>Distributions (continuous)</label>
        <div className="similar-values">
          {CONTINUOUS.map((f) => (
            <button key={f} className={`chip${fams.includes(f) ? " flow" : " muted"}`} onClick={() => toggle(fams, setFams, f)}>
              {f}
            </button>
          ))}
        </div>
      </div>
      <div className="field">
        <label>Distributions (counts: whole numbers)</label>
        <div className="similar-values">
          {DISCRETE.map((f) => (
            <button key={f} className={`chip${fams.includes(f) ? " flow" : " muted"}`} onClick={() => toggle(fams, setFams, f)}>
              {f}
            </button>
          ))}
        </div>
      </div>
      <div className="field">
        <label>One fit per group of (optional)</label>
        <select className="input" value={by} onChange={(e) => setBy(e.target.value)}>
          <option value="">no groups</option>
          {t.columns.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
      </div>
      <div className="muted small">A family that cannot describe the values (a lognormal of negative numbers, say) is listed with the reason. Each fitted row's menu copies its draw into a Sample table.</div>
    </Dialog>
  );
}
