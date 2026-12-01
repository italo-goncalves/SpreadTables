// Simulations (SPEC 17.7): run part of the board once per row of a Driver table.
import { useState } from "react";
import { cmd, useStore } from "../store";
import type { CalcMeta, SimInput, TableMeta } from "../types";
import { I } from "../components/icons";
import { kernel } from "../kernel/client";
import { Dialog } from "./Dialogs";

const close = () => useStore.setState({ dialog: null });

/** Run a Simulation; Stop asks the kernel to stop between runs (the runs done are kept). */
export async function runSimulation(id: string) {
  useStore.setState((s) => ({ running: { ...s.running, [id]: true } }));
  await cmd("run_simulation", { card: id });
  useStore.setState((s) => {
    const r = { ...s.running };
    delete r[id];
    return { running: r };
  });
}

export function stopRuns() {
  kernel.call("stop", {}).catch(() => {});
}

export function SimulationDialog({ card, driver: first }: { card?: string; driver?: string }) {
  const cards = useStore((s) => s.board.cards);
  const solvers = useStore((s) => s.board.solvers ?? []);
  const t = card ? (cards.find((c) => c.id === card) as TableMeta | undefined) : undefined;
  const info = t?.simulation;
  const tables = cards.filter((c): c is TableMeta => c.kind === "table");
  const sources = tables.filter((c) => !c.derived);
  const calcs = cards.filter((c): c is CalcMeta => c.kind === "calc");
  const [driver, setDriver] = useState(t?.origin.recipe?.inputs[0] ?? first ?? tables.find((x) => x.sample)?.id ?? tables[0]?.id ?? "");
  const [sets, setSets] = useState<SimInput[]>(info?.set ?? []);
  const [record, setRecord] = useState<{ card: string; value: string }[]>(info?.record.map((r) => ({ card: r.card, value: r.value })) ?? []);
  const [solver, setSolver] = useState<string>(info?.solver ?? "");
  const [busy, setBusy] = useState(false);
  const drv = tables.find((x) => x.id === driver);
  const set = (i: number, p: Partial<SimInput>) => setSets(sets.map((x, j) => (j === i ? ({ ...x, ...p } as SimInput) : x)));
  const picked = (c: string, v: string) => record.some((r) => r.card === c && r.value === v);
  const go = async () => {
    setBusy(true);
    const payload = { set: sets, record, solver: solver || null };
    const r = t
      ? await cmd("edit_simulation", { card: t.id, ...payload, no_solver: !solver })
      : await cmd<{ card: string }>("new_simulation", { driver, ...payload });
    setBusy(false);
    if (r) {
      if (!t) useStore.setState({ selected: (r as { card: string }).card });
      close();
    }
  };
  return (
    <Dialog
      wide
      title={t ? `Simulation · ${t.name}` : "New Simulation"}
      foot={
        <>
          <span className="muted small" style={{ marginRight: "auto" }}>
            One run per row of the driver table; it runs when you press Run, and the exported script repeats it as a function.
          </span>
          <button className="btn" onClick={close}>
            Cancel
          </button>
          <button className="btn primary" disabled={busy || !driver || !sets.length || !record.length} onClick={go}>
            {t ? "Apply" : "Create"}
          </button>
        </>
      }
    >
      <div className="field">
        <label>Driver table: one run per row</label>
        <select className="input" value={driver} disabled={!!t} onChange={(e) => setDriver(e.target.value)}>
          {tables.map((x) => (
            <option key={x.id} value={x.id}>
              {x.name} ({x.nrows.toLocaleString()} rows)
            </option>
          ))}
        </select>
        <div className="muted small">A Sample table of draws (Monte Carlo), a grid of parameter values (a sweep), or a column of replicate numbers (bootstrap).</div>
      </div>
      <div className="field">
        <label>On each run, set</label>
        {sets.map((s, i) => {
          const tab = sources.find((x) => x.id === s.card);
          return (
            <div key={i} className="sim-input">
              <select className="input" value={s.kind} onChange={(e) => set(i, e.target.value === "cell" ? { kind: "cell" } : ({ kind: "resample", seed: 1 } as Partial<SimInput>))}>
                <option value="cell">a column of</option>
                <option value="resample">a resample of</option>
              </select>
              <select className="input" value={s.card} onChange={(e) => set(i, { card: e.target.value })}>
                {sources.map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.name}
                  </option>
                ))}
              </select>
              {s.kind === "cell" ? (
                <>
                  <select className="input" value={s.col} onChange={(e) => set(i, { col: e.target.value })}>
                    {(tab?.columns ?? []).filter((c) => !c.formula).map((c) => (
                      <option key={c.id} value={c.id}>
                        [{c.name}] {tab && tab.nrows > 1 ? "(first row)" : ""}
                      </option>
                    ))}
                  </select>
                  <span className="muted small">from</span>
                  <select className="input" value={s.from} onChange={(e) => set(i, { from: e.target.value })}>
                    {(drv?.columns ?? []).map((c) => (
                      <option key={c.id}>{c.name}</option>
                    ))}
                  </select>
                </>
              ) : (
                <>
                  <select className="input" value={s.mode ?? (s.block ? "block" : s.by ? "strata" : "plain")} onChange={(e) => set(i, { mode: e.target.value, block: e.target.value === "block" ? s.block ?? 10 : null })}>
                    <option value="plain">any row</option>
                    <option value="strata">within groups</option>
                    <option value="block">runs of rows</option>
                  </select>
                  {(s.mode === "strata") && (
                    <select className="input" value={s.by ?? ""} onChange={(e) => set(i, { by: e.target.value })}>
                      {(tab?.columns ?? []).map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.name}
                        </option>
                      ))}
                    </select>
                  )}
                  {(s.mode === "block" || (!s.mode && s.block)) && (
                    <input className="input num" type="number" min={1} value={s.block ?? 10} title="Rows per run" onChange={(e) => set(i, { block: Math.max(1, Math.floor(+e.target.value || 1)) })} />
                  )}
                  <span className="muted small">seed</span>
                  <input className="input num" type="number" value={s.seed ?? 1} onChange={(e) => set(i, { seed: Math.floor(+e.target.value || 1) })} />
                </>
              )}
              <button className="btn icon" title="Remove" onClick={() => setSets(sets.filter((_, j) => j !== i))}>
                <I.close />
              </button>
            </div>
          );
        })}
        <button
          className="btn outline"
          style={{ alignSelf: "flex-start" }}
          disabled={!sources.length}
          onClick={() => {
            const tab = sources.find((x) => x.nrows === 1) ?? sources[0];
            setSets([...sets, { kind: "cell", card: tab.id, col: tab.columns.find((c) => !c.formula)?.id ?? "", from: drv?.columns[0]?.name ?? "" }]);
          }}
        >
          <I.plus /> Add input
        </button>
      </div>
      <div className="field">
        <label>Record these calc values</label>
        <div className="similar-values">
          {calcs.flatMap((c) =>
            c.values.map((v) => (
              <button
                key={c.id + v.id}
                className={`chip${picked(c.id, v.id) ? " flow" : " muted"}`}
                onClick={() => setRecord(picked(c.id, v.id) ? record.filter((r) => !(r.card === c.id && r.value === v.id)) : [...record, { card: c.id, value: v.id }])}
              >
                {v.name}
              </button>
            )),
          )}
          {!calcs.length && <span className="muted small">Add a calc card with the values to record first.</span>}
        </div>
      </div>
      <div className="field">
        <label>Before recording, run the solver</label>
        <select className="input" value={solver} onChange={(e) => setSolver(e.target.value)}>
          <option value="">no</option>
          {solvers.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
        <div className="muted small">For example a model fitted again to each bootstrap resample. The exported script notes where the solver ran but does not run it.</div>
      </div>
    </Dialog>
  );
}
