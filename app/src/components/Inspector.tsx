import { Fragment, ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { NumberField } from "./NumberField";
import { reloadTable, reshape } from "../actions";
import { FormulaInput } from "../formula/FormulaInput";
import { kernel } from "../kernel/client";
import { card as getCard, cmd, useStore } from "../store";
import { DEFAULT_PREFS, usePrefs } from "../prefs";
import type { CalcMeta, PlotMeta, TableMeta, TextMeta } from "../types";
import { I } from "./icons";
import { basename } from "../paths";
import { quoteColumn } from "../formula/lexer";
import { runSimulation, stopRuns } from "../dialogs/Simulation";

function fmt(v: unknown) {
  if (v === null || v === undefined) return "—";
  if (typeof v === "number") return Number.isInteger(v) ? v.toLocaleString() : Number(v.toPrecision(5)).toLocaleString();
  return String(v);
}

function recipeSummary(t: TableMeta) {
  const r = t.origin.recipe!;
  const name = (cid: string, card = r.inputs[0]) => {
    const c = getCard(card) as TableMeta | undefined;
    return c?.columns.find((x) => x.id === cid)?.name ?? cid;
  };
  const list = (k: string) => ((r[k] as string[]) ?? []).map((x) => name(x)).join(", ") || "—";
  switch (r.op) {
    case "pivot":
      return [["rows", list("index")], ["columns", list("columns")], ["values", list("values")], ["aggregation", String(r.agg)]];
    case "melt":
      return [["identifiers", list("id_vars")], ["values", list("value_vars") === "—" ? "all others" : list("value_vars")]];
    case "group_by":
      return [["keys", list("keys")], ["aggregations", ((r.aggs as any[]) ?? []).map((a) => `${a.fn}(${name(a.col)})`).join(", ") || "row count"]];
    case "join":
      return [
        ["type", String(r.how)],
        ["keys", ((r.on as [string, string][]) ?? []).map(([a, b]) => `${name(a)} = ${name(b, r.inputs[1])}`).join(", ")],
      ];
    case "dedupe":
      return [["columns", list("subset") === "—" ? "whole rows" : list("subset")], ["keep", String(r.keep)]];
    case "view":
      return [["filters", String(Object.keys((r.filters as object) ?? {}).length)], ["sort keys", String(((r.sort as unknown[]) ?? []).length)]];
    case "pca":
      return [["columns", list("cols")], ["method", { rows: "robust to outlying rows", cells: "robust to bad cells" }[r.method as string] ?? "classical"], ["standardized", r.standardize === false ? "no" : "yes"]];
    default:
      return [];
  }
}

const cleanAt = (t: TableMeta, col: string, tab?: "tidy" | "similar" | "regroup" | "split" | "merge") =>
  useStore.setState({ dialog: { kind: "clean", card: t.id, col, tab } });

/** What looks wrong in a column, each with the cleaning action that fixes it. */
function Profile({ t, colId }: { t: TableMeta; colId: string }) {
  const [p, setP] = useState<any>(null);
  useEffect(() => {
    kernel.call("column_profile", { card: t.id, col: colId }).then(setP).catch(() => setP(null));
  }, [t.id, t.version, colId]);
  if (!p) return null;
  const name = t.columns.find((c) => c.id === colId)?.name ?? "";
  const items: { text: React.ReactNode; action?: [string, () => void] }[] = [];
  if (p.empty) items.push({ text: `${p.empty.toLocaleString()} empty of ${p.rows.toLocaleString()}` });
  if (p.numbers && p.numbers.share < 1)
    items.push({ text: <>Mostly numbers; {p.numbers.not_count} are not: <span className="mono">{p.numbers.not.join(", ")}</span></> });
  if (p.numbers)
    items.push({
      text: `Numbers stored as text${p.numbers.comma ? ` (${p.numbers.comma} with a decimal comma)` : ""}`,
      action: ["Convert", () => cmd("clean_column", { card: t.id, col: colId, text: `=NUMBER(REPLACE(${quoteColumn(name)}, ",", "."))` })],
    });
  if (p.spaces) items.push({ text: `${p.spaces} with extra spaces`, action: ["Tidy…", () => cleanAt(t, colId, "tidy")] });
  if (p.similar_groups) items.push({ text: `${p.similar_groups} groups of values that differ only in case, accents or spaces`, action: ["Similar values…", () => cleanAt(t, colId, "similar")] });
  if (p.rare && p.unique > 12 && p.rare.small > 3)
    items.push({ text: `${p.unique} categories; ${p.rare.once} appear once`, action: ["Regroup…", () => cleanAt(t, colId, "regroup")] });
  if (p.patterns?.rare?.length)
    items.push({ text: <>Unusual shapes: {p.patterns.rare.map(([k, n]: [string, number]) => <span key={k} className="mono">{JSON.stringify(k)} ({n}) </span>)}</> });
  if (p.lengths) items.push({ text: <>Unusual lengths: <span className="mono">{p.lengths.odd.join(", ")}</span></> });
  if (p.outliers && p.outliers.low + p.outliers.high)
    items.push({
      text: (
        <>
          {p.outliers.low + p.outliers.high} outside the usual range ({fmt(p.outliers.fences[0])} to {fmt(p.outliers.fences[1])}):{" "}
          <span className="mono">{p.outliers.examples.map(fmt).join(", ")}</span>
        </>
      ),
    });
  if (p.uncovered?.values.length)
    items.push({
      text: (
        <>
          {p.uncovered.values.length} not in <span className="tk-board">{p.uncovered.map_name}</span>: <span className="mono">{p.uncovered.values.slice(0, 8).join(", ")}</span>
        </>
      ),
      action: ["Add to mapping", () => cmd("add_to_mapping", { card: p.uncovered.map, values: p.uncovered.values })],
    });
  return (
    <div className="profile">
      <div className="profile-head">
        Profile
        <button className="link-btn" onClick={() => cleanAt(t, colId)}>
          Clean…
        </button>
      </div>
      {items.length === 0 && <div className="muted small">Nothing unusual.</div>}
      {items.map((it, i) => (
        <div key={i} className="profile-item small">
          <span>{it.text}</span>
          {it.action && (
            <button className="link-btn" onClick={it.action[1]}>
              {it.action[0]}
            </button>
          )}
        </div>
      ))}
    </div>
  );
}

/** A Cleaned table's steps: what each changed, switch on or off, reorder, delete. */
function CleanSteps({ t }: { t: TableMeta }) {
  const steps = t.clean ?? [];
  const [edit, setEdit] = useState<number | null>(null);
  const [text, setText] = useState("");
  const src = getCard(t.origin.recipe?.inputs[0]);
  return (
    <div className="insp-sec">
      <h4>Cleaning steps</h4>
      <div className="muted small" style={{ marginBottom: 8 }}>
        Applied in order to a copy of {src?.name ?? "the source"}, which keeps its original values.
      </div>
      {steps.length === 0 && <div className="muted small">No steps yet. Clean a column (header menu › Clean…) to add one.</div>}
      {steps.map((st, i) => (
        <div key={i} className={`clean-step${st.enabled ? "" : " off"}`}>
          <div className="clean-step-head">
            <input type="checkbox" checked={st.enabled} title="Switch this step on or off" onChange={(e) => cmd("edit_clean_step", { card: t.id, index: i, enabled: e.target.checked })} />
            <span className="small">
              {st.kind === "column" ? (
                <>
                  <span className="tk-column mono">[{st.name}]</span> {st.replace ? "replaced" : "added"}
                  {st.changed != null && ` · ${st.changed.toLocaleString()} value${st.changed === 1 ? "" : "s"} changed`}
                </>
              ) : (
                <>
                  {st.what === "near_duplicates" ? "Near-duplicate rows removed" : st.keep === "bad" ? "Only rows breaking a rule" : "Rows breaking a rule removed"}
                  {st.removed != null && ` · ${st.removed.toLocaleString()} row${st.removed === 1 ? "" : "s"}`}
                </>
              )}
            </span>
            <span className="spacer" />
            <button className="btn icon" title="Earlier" disabled={i === 0} onClick={() => cmd("move_clean_step", { card: t.id, index: i, to: i - 1 })}>
              ↑
            </button>
            <button className="btn icon" title="Later" disabled={i === steps.length - 1} onClick={() => cmd("move_clean_step", { card: t.id, index: i, to: i + 1 })}>
              ↓
            </button>
            <button className="btn icon" title="Delete this step" onClick={() => cmd("delete_clean_step", { card: t.id, index: i })}>
              <I.close />
            </button>
          </div>
          {st.kind === "column" &&
            (edit === i ? (
              <FormulaInput
                value={text}
                onChange={setText}
                card={t.id}
                compact
                autoFocus
                submitOnBlur
                onCancel={() => setEdit(null)}
                onSubmit={() => {
                  setEdit(null);
                  if (text !== st.text) cmd("edit_clean_step", { card: t.id, index: i, text });
                }}
              />
            ) : (
              <div
                className="mono small muted"
                style={{ cursor: "text", wordBreak: "break-all" }}
                title="Click to edit"
                onClick={() => {
                  setText(st.text ?? "");
                  setEdit(i);
                }}
              >
                {st.text}
              </div>
            ))}
          {st.error && <div className="fx-msg err">⚠ {st.error}</div>}
        </div>
      ))}
    </div>
  );
}

function ColumnSection({ t, colId }: { t: TableMeta; colId: string }) {
  const c = t.columns.find((x) => x.id === colId);
  const [name, setName] = useState(c?.name ?? "");
  const [stats, setStats] = useState<any>(null);
  const [text, setText] = useState(c?.formula ?? "");
  useEffect(() => setName(c?.name ?? ""), [c?.name]);
  useEffect(() => setText(c?.formula ?? ""), [c?.formula]);
  useEffect(() => {
    kernel.call("column_summary", { card: t.id }).then((s) => setStats(s[colId])).catch(() => setStats(null));
  }, [t.id, t.version, colId]);
  if (!c) return null;
  return (
    <div className="insp-sec">
      <h4>
        Column <span className="tk-column mono" style={{ textTransform: "none", letterSpacing: 0 }}>{c.name}</span>
      </h4>
      <div className="field">
        <label>Name</label>
        <input
          className="input"
          value={name}
          onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => {
            e.stopPropagation();
            if (e.key === "Enter" && name !== c.name) cmd("rename_column", { card: t.id, col: c.id, name });
          }}
          onBlur={() => name !== c.name && cmd("rename_column", { card: t.id, col: c.id, name })}
        />
      </div>
      {!c.formula && !t.derived && (
        <div className="field">
          <label>Type</label>
          <select className="input" value={c.kind} onChange={(e) => cmd("retype_column", { card: t.id, col: c.id, kind: e.target.value })}>
            {["text", "int", "float", "bool", "date"].map((k) => (
              <option key={k}>{k}</option>
            ))}
            {c.kind === "other" && <option>other</option>}
          </select>
        </div>
      )}
      {c.formula && (
        <div className="field">
          <label>Formula</label>
          <FormulaInput value={text} onChange={setText} card={t.id} col={c.id} onSubmit={() => text !== c.formula && cmd("edit_formula_column", { card: t.id, col: c.id, text })} />
          {c.formula_error && <div className="fx-msg err">{c.formula_error}</div>}
        </div>
      )}
      {stats && (
        <>
          <div className="stat-grid">
            <div className="stat">
              <div className="l">type</div>
              <div className="n">{stats.kind}</div>
            </div>
            <div className="stat">
              <div className="l">missing</div>
              <div className="n">{fmt(stats.missing)}</div>
            </div>
            <div className="stat">
              <div className="l">count</div>
              <div className="n">{fmt(stats.count)}</div>
            </div>
            <div className="stat">
              <div className="l">unique</div>
              <div className="n">{fmt(stats.unique)}</div>
            </div>
            {stats.mean !== undefined && (
              <>
                <div className="stat">
                  <div className="l">mean</div>
                  <div className="n">{fmt(stats.mean)}</div>
                </div>
                <div className="stat">
                  <div className="l">std</div>
                  <div className="n">{fmt(stats.std)}</div>
                </div>
              </>
            )}
            {stats.min !== undefined && (
              <>
                <div className="stat">
                  <div className="l">min</div>
                  <div className="n">{fmt(stats.min)}</div>
                </div>
                <div className="stat">
                  <div className="l">max</div>
                  <div className="n">{fmt(stats.max)}</div>
                </div>
              </>
            )}
          </div>
          {stats.hist && (
            <div className="hist" title={stats.hist_labels ? stats.hist_labels.join(", ") : undefined}>
              {stats.hist.map((n: number, i: number) => (
                <div key={i} style={{ height: `${(n / Math.max(...stats.hist, 1)) * 100}%` }} title={stats.hist_labels ? `${stats.hist_labels[i]}: ${n}` : String(n)} />
              ))}
            </div>
          )}
          {stats.top && (
            <div className="topvals">
              {stats.top.map(([k, n]: [string, number]) => (
                <div key={k}>
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span>{k}</span>
                    <span className="muted num">{n.toLocaleString()}</span>
                  </div>
                  <div className="bar" style={{ width: `${(n / stats.count) * 100}%` }} />
                </div>
              ))}
            </div>
          )}
        </>
      )}
      <div style={{ display: "flex", gap: 6, marginTop: 10, flexWrap: "wrap" }}>
        <button className="btn outline" onClick={() => cmd("sort", { card: t.id, keys: [[c.id, true]] })}>
          Sort ↑
        </button>
        <button className="btn outline" onClick={() => cmd("sort", { card: t.id, keys: [[c.id, false]] })}>
          Sort ↓
        </button>
        <button
          className="btn outline"
          onClick={(e) => {
            const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
            useStore.setState({ dialog: { kind: "filter", card: t.id, col: c.id, x: r.left - 300, y: r.top } });
          }}
        >
          <I.filter /> Filter
        </button>
      </div>
      <Profile t={t} colId={c.id} />
    </div>
  );
}

function Changes({ t }: { t: TableMeta }) {
  const [list, setList] = useState<any[]>([]);
  useEffect(() => {
    kernel.call("changes", { card: t.id }).then(setList).catch(() => setList([]));
  }, [t.id, t.version, t.edits]);
  if (!list.length) return null;
  return (
    <div className="insp-sec">
      <h4>Changes ({list.length})</h4>
      {[...list].reverse().slice(0, 60).map((c) => (
        <div className="change" key={c.n}>
          <span>{c.description}</span>
          {c.revertable ? (
            <button className="btn" style={{ height: 20, fontSize: 11 }} onClick={() => cmd("revert_edit", { card: t.id, n: c.n })}>
              revert
            </button>
          ) : (
            <span />
          )}
          <code className="mono">{c.code}</code>
        </div>
      ))}
    </div>
  );
}

function rowLabel(name: unknown, pos?: string) {
  return name === null || name === undefined ? pos ?? "unnamed row" : String(name);
}

/** A calc table: the selected cell's own formula, suggestions and every cell formula. */
function CalcTableSection({ t }: { t: TableMeta }) {
  const calc = t.calc!;
  const sel = useStore((s) => s.selection);
  const one = sel && sel.card === t.id && sel.rows.length === 1 && sel.cols.length === 1 ? { row: sel.rows[0], col: sel.cols[0] } : null;
  const own = one ? calc.cells.find((c) => c.row === one.row && c.col === one.col) : undefined;
  const [text, setText] = useState(own?.text ?? "=");
  const [adding, setAdding] = useState(false);
  useEffect(() => {
    setText(own?.text ?? "=");
    setAdding(false);
  }, [own?.text, one?.row, one?.col]);
  const colName = (id: string) => t.columns.find((c) => c.id === id)?.name ?? "?";
  const isRowNames = one?.col === calc.rownames;
  const colErr = one ? calc.errors.find((e) => e.row === one.row && e.col === one.col)?.error : undefined;
  return (
    <div className="insp-sec">
      <h4>Calc table</h4>
      <div className="muted small" style={{ marginBottom: 8 }}>
        Rows are named in <span className="tk-column mono">[{colName(calc.rownames)}]</span>. Type <span className="mono">=…</span> in a cell to give it its own formula; other formulas reach it as{" "}
        <span className="mono">[column]@row</span>.
      </div>
      {one && !isRowNames && (
        <div style={{ marginBottom: 10 }}>
          <div className="small" style={{ marginBottom: 4 }}>
            Selected cell <span className="tk-column mono">[{colName(one.col)}]</span>
            {own?.rowname !== undefined && own?.rowname !== null && <span className="mono">@{String(own.rowname)}</span>}
          </div>
          {own && !own.text ? (
            <div className="small">
              Fixed value <span className="mono">{fmt(own.value)}</span> over the column&apos;s formula.
            </div>
          ) : !own && !adding ? (
            <button className="btn outline" onClick={() => setAdding(true)}>
              <I.plus /> Give this cell its own formula
            </button>
          ) : (
            <FormulaInput
              value={text}
              onChange={setText}
              card={t.id}
              col={one.col}
              onSubmit={() => text !== (own?.text ?? "=") && cmd("set_cell_formula", { card: t.id, row: one.row, col: one.col, text })}
            />
          )}
          {(own?.error || colErr) && <div className="fx-msg err">{own?.error ?? colErr}</div>}
          {own && (
            <button className="btn outline" style={{ marginTop: 6 }} onClick={() => cmd("set_cell_formula", { card: t.id, row: one.row, col: one.col, text: null })}>
              {t.columns.find((c) => c.id === one.col)?.formula ? "Use the column's formula" : "Remove the cell's formula"}
            </button>
          )}
        </div>
      )}
      {calc.suggest.map((g) => (
        <div key={g.col + g.text} className="fx-msg" style={{ marginBottom: 8 }}>
          {g.count} cells of <span className="tk-column mono">[{colName(g.col)}]</span> share <span className="mono">{g.text}</span>.
          <button className="btn outline" style={{ marginTop: 6 }} onClick={() => cmd("promote_cell_formulas", { card: t.id, col: g.col, text: g.text })}>
            Make it the column&apos;s formula
          </button>
        </div>
      ))}
      {calc.cells.length === 0 && <div className="muted small">No cell has its own formula yet.</div>}
      {calc.cells.slice(0, 60).map((c) => (
        <div key={`${c.row}|${c.col}`} style={{ marginBottom: 6 }}>
          <span className="tk-column mono small">[{colName(c.col)}]</span>
          <span className="mono small">@{rowLabel(c.rowname)}</span>{" "}
          <span className="mono small muted" style={{ wordBreak: "break-all" }}>
            {c.text ?? `= ${fmt(c.value)} (fixed)`}
          </span>
          {c.error && <div className="fx-msg err">{c.error}</div>}
        </div>
      ))}
      {calc.cells.length > 60 && <div className="muted small">and {calc.cells.length - 60} more.</div>}
      {calc.errors.length > 0 && (
        <div className="fx-msg err">
          {calc.errors.length} cell{calc.errors.length > 1 ? "s" : ""} filled by a column formula ha{calc.errors.length > 1 ? "ve" : "s"} an error, first{" "}
          <span className="mono">
            [{colName(calc.errors[0].col)}]@{rowLabel(calc.errors[0].rowname)}
          </span>
          : {calc.errors[0].error}
        </div>
      )}
    </div>
  );
}

function TableInspector({ t }: { t: TableMeta }) {
  const selCol = useStore((s) => s.selectedCol);
  const src = t.derived ? t.origin.recipe!.inputs.map((i) => getCard(i)?.name).join(" + ") : null;
  return (
    <>
      <div className="insp-head">
        <h3>{t.name}</h3>
        <div className="sub">
          {t.derived ? (
            <>
              <span style={{ color: "var(--st-orange)" }}>{String(t.origin.recipe?.op).replace("_", " ")}</span> of {src}
              {t.frozen && " · frozen"}
            </>
          ) : t.origin.file ? (
            <>
              <span title={t.origin.file}>source · {basename(t.origin.file)}</span>{" "}
              <button className="link-btn" title="Read the file again; edits that still fit are kept" onClick={() => reloadTable(t.id)}>
                Reload
              </button>
            </>
          ) : (
            "source table"
          )}
          {" · "}
          {t.nrows.toLocaleString()} rows × {t.columns.length} columns
        </div>
      </div>
      {selCol?.card === t.id && <ColumnSection t={t} colId={selCol.col} />}
      {t.calc && <CalcTableSection t={t} />}
      {t.origin.recipe?.op === "clean" && <CleanSteps t={t} />}
      {t.simulation && (
        <div className="insp-sec">
          <h4>
            Simulation
            <button className="btn outline" onClick={() => useStore.setState({ dialog: { kind: "simulation", card: t.id } })}>
              Edit
            </button>
          </h4>
          <div className="small muted" style={{ marginBottom: 6 }}>
            One run per row of {getCard(t.origin.recipe?.inputs[0])?.name}; sets{" "}
            {t.simulation.set.map((s) => (s.kind === "cell" ? `${getCard(s.card)?.name}[${(getCard(s.card) as TableMeta | undefined)?.columns.find((c) => c.id === s.col)?.name}] from ${s.from}` : `a resample of ${getCard(s.card)?.name}`)).join(", ")}
            ; records {t.simulation.outputs.join(", ")}
            {t.simulation.solver && ", after running the solver"}.
          </div>
          {t.simulation.last ? (
            <div className={`small${t.simulation.stale ? " fx-msg err" : ""}`}>
              {t.simulation.stale && "⚠ The board changed since this run. "}
              {t.simulation.last.runs.toLocaleString()} of {t.simulation.last.of.toLocaleString()} runs{t.simulation.last.partial && " (stopped)"}, {t.simulation.last.seconds} s, {t.simulation.last.when}.
            </div>
          ) : (
            <div className="small muted">Not run yet.</div>
          )}
          <div style={{ display: "flex", gap: 6, marginTop: 8 }}>
            <button className="btn primary" onClick={() => runSimulation(t.id)}>
              ▶ Run
            </button>
            <button className="btn outline" onClick={stopRuns} title="Stop after the current run; the runs done are kept">
              ■ Stop
            </button>
          </div>
        </div>
      )}
      {t.sample && (
        <div className="insp-sec">
          <h4>
            Sample table
            <button className="btn outline" onClick={() => useStore.setState({ dialog: { kind: "sample", card: t.id } })}>
              Edit
            </button>
          </h4>
          <div className="small muted" style={{ marginBottom: 6 }}>
            {t.sample.resample
              ? `A bootstrap resample (${t.sample.resample.mode === "strata" ? `within groups of ${t.sample.resample.by}` : t.sample.resample.mode === "block" ? `runs of ${t.sample.resample.block} rows` : "any row"})`
              : `${t.sample.n.toLocaleString()} rows of draws`}
            , seed {t.sample.seed}
            {t.sample.corr && `, rank correlation between ${t.sample.corr.cols.join(", ")}`}.
          </div>
          {t.sample.columns.map((c) => (
            <div key={c.name} className="small" style={{ marginBottom: 4 }}>
              <span className="tk-column mono">[{c.name}]</span> <span className="mono muted">{c.text}</span>
              {c.error && <div className="fx-msg err">{c.error}</div>}
            </div>
          ))}
          <button className="btn outline" style={{ marginTop: 6 }} onClick={() => cmd("redraw", { card: t.id })}>
            ⟳ Redraw with a new seed
          </button>
        </div>
      )}
      {t.derived && (
        <div className="insp-sec">
          <h4>
            Recipe
            {t.origin.recipe?.op !== "clean" && (
              <button className="btn outline" onClick={() => reshape(String(t.origin.recipe!.op), t.origin.recipe!.inputs[0], t.id)}>
                Edit
              </button>
            )}
          </h4>
          <div className="kv">
            {recipeSummary(t).map(([k, v]) => (
              <Fragment key={k}>
                <span className="k">{k}</span>
                <span className="v" title={v}>
                  {v}
                </span>
              </Fragment>
            ))}
          </div>
          <div style={{ display: "flex", gap: 6, marginTop: 10 }}>
            <button className="btn outline" onClick={() => cmd(t.frozen ? "unfreeze" : "freeze", { card: t.id })}>
              <I.snow /> {t.frozen ? "Unfreeze" : "Freeze"}
            </button>
            <button className="btn outline" onClick={() => cmd("detach", { card: t.id })}>
              <I.unlink /> Detach
            </button>
          </div>
        </div>
      )}
      <div className="insp-sec">
        <h4>
          Formula columns
          <button className="btn outline" onClick={() => useStore.setState({ dialog: { kind: "formula", card: t.id } })}>
            <I.plus /> Add
          </button>
        </h4>
        {t.columns.filter((c) => c.formula).length === 0 && <div className="muted small">None yet. A formula column is computed from the other columns and recomputes on every change.</div>}
        {t.columns
          .filter((c) => c.formula)
          .map((c) => (
            <div key={c.id} style={{ marginBottom: 8, cursor: "pointer" }} onClick={() => useStore.setState({ dialog: { kind: "formula", card: t.id, col: c.id } })}>
              <div className="tk-column" style={{ display: "inline-block", padding: "0 4px", fontWeight: 600 }}>
                {c.name}
              </div>
              <div className="mono small muted" style={{ wordBreak: "break-all" }}>
                {c.formula}
              </div>
              {c.formula_error && <div className="fx-msg err">{c.formula_error}</div>}
            </div>
          ))}
      </div>
      <div className="insp-sec">
        <h4>
          Conditional formats
          <button className="btn outline" onClick={() => useStore.setState({ dialog: { kind: "format", card: t.id } })}>
            <I.plus /> Add
          </button>
        </h4>
        {t.view.formats.length === 0 && <div className="muted small">No rules.</div>}
        {t.view.formats.map((r) => (
          <div className="rule" key={r.id}>
            <span className="swatch" style={{ background: r.kind === "scale" ? `linear-gradient(90deg, ${(r.colors ?? ["#f8696b", "#ffeb84", "#63be7b"]).join(",")})` : r.color }} />
            <span>
              {r.kind} · {r.col ? t.columns.find((c) => c.id === r.col)?.name ?? "?" : "whole row"}
              {r.kind === "threshold" && ` ${r.op} ${String(r.value)}`}
              {r.kind === "topn" && ` ${r.bottom ? "bottom" : "top"} ${r.n}`}
              {r.kind === "formula" && <span className="mono"> {r.text}</span>}
            </span>
            <button className="btn icon" style={{ marginLeft: "auto" }} title="Remove this format (Ctrl Z brings it back)" aria-label="Remove format" onClick={() => cmd("remove_conditional_format", { card: t.id, rule: r.id })}>
              <I.close />
            </button>
          </div>
        ))}
      </div>
      {t.import_changes.length > 0 && (
        <div className="insp-sec">
          <h4>Names fixed on import</h4>
          {t.import_changes.map((c) => (
            <div key={c} className="small muted">
              {c}
            </div>
          ))}
        </div>
      )}
      {!t.derived && <Changes t={t} />}
    </>
  );
}

const DEFAULT_MARKS = ["point", "line", "bar", "area", "histogram", "box", "heatmap", "pairs"];
const NUMBER = ["int", "float"];

function PlotInspector({ p }: { p: PlotMeta }) {
  const t = getCard(p.input) as TableMeta | undefined;
  // select stable values from the store and derive here (a selector that builds a new
  // array each time makes React re-render forever)
  const cards = useStore((s) => s.board.cards);
  const tables = useMemo(() => cards.filter((c): c is TableMeta => c.kind === "table"), [cards]);
  const helloMarks = useStore((s) => s.hello?.marks);
  const marks = helloMarks ?? DEFAULT_MARKS;
  const set = (spec: Partial<PlotMeta["spec"]>) => cmd("edit_plot", { card: p.id, spec });
  const isNum = (id: string | null) => !!id && NUMBER.includes(t?.columns.find((c) => c.id === id)?.kind ?? "");
  const sel = (v: string | null, on: (v: string | null) => void, none = true) => (
    <select className="input" value={v ?? ""} onChange={(e) => on(e.target.value || null)}>
      {none && <option value="">—</option>}
      {t?.columns.map((c) => (
        <option key={c.id} value={c.id}>
          {c.name}
        </option>
      ))}
    </select>
  );
  const toggles = (cols: TableMeta["columns"], on: string[], change: (v: string[]) => void) => (
    <div className="colpick">
      {cols.map((c) => (
        <button key={c.id} className={on.includes(c.id) ? "on" : ""} aria-pressed={on.includes(c.id)} onClick={() => change(on.includes(c.id) ? on.filter((x) => x !== c.id) : [...on, c.id])}>
          {c.name}
        </button>
      ))}
    </div>
  );
  if (p.spec.mark === "pca")
    return (
      <>
        <div className="insp-head">
          <h3>{p.name}</h3>
          <div className="sub">components of {t?.name ?? "—"}</div>
        </div>
        <div className="insp-sec">
          <div className="field">
            <label>colour</label>
            {sel(p.spec.color, (v) => set({ color: v }))}
          </div>
          <label className="fb-check">
            <input type="checkbox" checked={p.spec.arrows !== false} onChange={(e) => set({ arrows: e.target.checked })} /> Loadings as arrows
          </label>
          <div className="muted small" style={{ margin: "8px 0" }}>
            An arrow shows how strongly a column goes with each component. In each panel all arrows are stretched by the same factor, so compare their directions and relative lengths, not their ends with the axis.
          </div>
          {t?.origin.recipe && (
            <button className="btn outline" onClick={() => reshape("pca", t.origin.recipe!.inputs[0], t.id)}>
              PCA settings…
            </button>
          )}
        </div>
      </>
    );
  if (p.spec.mark === "fit" || p.spec.mark === "qq") {
    // a fit table's plot: which fitted column, and which view
    const src = getCard(t?.origin.recipe?.inputs[0]) as TableMeta | undefined;
    const fitted = ((t?.origin.recipe?.cols as string[] | undefined) ?? []).map((id) => src?.columns.find((c) => c.id === id)?.name).filter(Boolean) as string[];
    const spec = p.spec as PlotMeta["spec"] & { fitcol?: string };
    return (
      <div className="insp-sec">
        <h4>Fitted distributions</h4>
        <div className="field">
          <label>Column</label>
          <select className="input" value={spec.fitcol ?? fitted[0] ?? ""} onChange={(e) => set({ fitcol: e.target.value } as any)}>
            {fitted.map((n) => (
              <option key={n}>{n}</option>
            ))}
          </select>
        </div>
        <div className="field">
          <label>Show</label>
          <select className="input" value={p.spec.mark} onChange={(e) => set({ mark: e.target.value })}>
            <option value="fit">histogram with the best three densities</option>
            <option value="qq">Q–Q plot of the best family</option>
          </select>
        </div>
        {t?.origin.recipe?.by ? <div className="muted small">With groups, the plot shows the first group.</div> : null}
      </div>
    );
  }
  const mark = p.spec.mark;
  const pairs = mark === "pairs";
  const numeric = t?.columns.filter((c) => NUMBER.includes(c.kind)) ?? [];
  const vars = p.spec.vars?.length ? p.spec.vars : numeric.slice(0, 4).map((c) => c.id); // as the kernel chooses
  const noLogX = !isNum(p.spec.x) ? "x is not a number column" : mark === "bar" || (mark === "box" && p.spec.y.length) ? "x holds categories in this plot" : undefined;
  const counts = mark === "histogram" || (["bar", "line", "area"].includes(mark) && (p.spec.agg === "count" || !p.spec.y.length));
  const noLogY = counts || p.spec.y.some(isNum) ? undefined : "choose a number column for y";
  return (
    <>
      <div className="insp-head">
        <h3>{p.name}</h3>
        <div className="sub">plot of {t?.name ?? "—"}</div>
      </div>
      <div className="insp-sec">
        <div className="field">
          <label>Table</label>
          <select className="input" value={p.input ?? ""} onChange={(e) => cmd("set_plot_input", { card: p.id, input: e.target.value })}>
            {tables.map((x) => (
              <option key={x.id} value={x.id}>
                {x.name}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label>Mark</label>
          <div className="colpick">
            {marks.map((m) => (
              <button key={m} className={p.spec.mark === m ? "on" : ""} onClick={() => set({ mark: m })}>
                {m}
              </button>
            ))}
          </div>
        </div>
        {pairs && (
          <>
            <div className="field">
              <label>columns (2 to 8)</label>
              {toggles(numeric, vars, (v) => set({ vars: v }))}
            </div>
            <div className="field">
              <label>logarithmic axis (values ≤ 0 are left off)</label>
              {toggles(numeric.filter((c) => vars.includes(c.id)), p.spec.logs ?? [], (v) => set({ logs: v }))}
            </div>
          </>
        )}
        {!pairs && (
          <div className="field">
            <label>x</label>
            {/* a column is x or y, not both: choosing a y column as x swaps the two */}
            {sel(p.spec.x, (v) => set({ x: v, y: p.spec.y.flatMap((id) => (id !== v ? [id] : p.spec.x && !p.spec.y.includes(p.spec.x) ? [p.spec.x] : [])) }), false)}
          </div>
        )}
        {!pairs && p.spec.mark !== "histogram" && (
          <div className="field">
            <label>y {p.spec.mark !== "heatmap" && "(several = one series each)"}</label>
            <div className="colpick">
              {t?.columns.map((c) => {
                const on = p.spec.y.includes(c.id);
                const isX = c.id === p.spec.x;
                return (
                  <button key={c.id} className={on ? "on" : ""} disabled={isX && !on} title={isX ? "Already on the x axis" : undefined} onClick={() => set({ y: on ? p.spec.y.filter((x) => x !== c.id) : [...p.spec.y, c.id] })}>
                    {c.name}
                  </button>
                );
              })}
            </div>
          </div>
        )}
        {p.spec.mark === "line" && p.spec.y.length > 1 && (
          <div className="field">
            <label>show as points only (measured data, for example)</label>
            <div className="colpick">
              {p.spec.y.map((id) => {
                const c = t?.columns.find((x) => x.id === id);
                if (!c) return null;
                const pts = p.spec.points ?? [];
                const on = pts.includes(id);
                return (
                  <button key={id} className={on ? "on" : ""} onClick={() => set({ points: on ? pts.filter((x) => x !== id) : [...pts, id] })}>
                    {c.name}
                  </button>
                );
              })}
            </div>
          </div>
        )}
        <div className="grid2">
          <div className="field">
            <label>colour</label>
            {sel(p.spec.color, (v) => set({ color: v }))}
          </div>
          {p.spec.mark === "point" && (
            <div className="field">
              <label>size</label>
              {sel(p.spec.size, (v) => set({ size: v }))}
            </div>
          )}
        </div>
        {["bar", "line", "area"].includes(p.spec.mark) && (
          <div className="field">
            <label>aggregate y</label>
            <select className="input" value={p.spec.agg} onChange={(e) => set({ agg: e.target.value })}>
              {["none", "sum", "mean", "median", "min", "max", "count"].map((a) => (
                <option key={a}>{a}</option>
              ))}
            </select>
          </div>
        )}
        {!pairs && (
          <div className="field">
            <label>logarithmic axes (values ≤ 0 are left off)</label>
            <div className="colpick">
              <button className={p.spec.xlog ? "on" : ""} aria-pressed={!!p.spec.xlog} disabled={!!noLogX} title={noLogX} onClick={() => set({ xlog: !p.spec.xlog })}>
                log x
              </button>
              <button className={p.spec.ylog ? "on" : ""} aria-pressed={!!p.spec.ylog} disabled={!!noLogY} title={noLogY} onClick={() => set({ ylog: !p.spec.ylog })}>
                log y
              </button>
            </div>
          </div>
        )}
        {!pairs && (
          <div className="field">
            <label>panels, one per value of a column</label>
            <div className="facet-pick">
              <span className="small">across</span>
              {sel(p.spec.facet_col ?? null, (v) => set({ facet_col: v, facet_wrap: null }))}
              <span className="small">down</span>
              {sel(p.spec.facet_row ?? null, (v) => set({ facet_row: v, facet_wrap: null }))}
              <span className="small">wrapped</span>
              {sel(p.spec.facet_wrap ?? null, (v) => set({ facet_wrap: v, facet_col: null, facet_row: null }))}
            </div>
          </div>
        )}
        {p.spec.mark === "histogram" && (
          <div className="field">
            <label>bins</label>
            <NumberField value={p.spec.bins} min={2} max={200} integer onChange={(v) => set({ bins: v })} />
          </div>
        )}
        <div className="muted small">Hover a series to see the columns it comes from highlighted in the table.</div>
      </div>
    </>
  );
}

function TextInspector({ c }: { c: TextMeta }) {
  const [text, setText] = useState(c.text);
  useEffect(() => setText(c.text), [c.text]);
  const save = () => text !== c.text && cmd("edit_text", { card: c.id, text });
  return (
    <>
      <div className="insp-head">
        <h3>{c.name}</h3>
        <div className="sub">text · Markdown</div>
      </div>
      <div className="insp-sec">
        <div className="field">
          <label>Text</label>
          <textarea className="input text-source" value={text} spellCheck onChange={(e) => setText(e.target.value)} onBlur={save}
            onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) save(); }} />
        </div>
        <div className="muted small" style={{ lineHeight: 1.6 }}>
          Headings <code>#</code>, lists <code>*</code>, <code>**bold**</code>, <code>*italic*</code>, <code>`code`</code>, tables and links.
          Double-click the card on the board to edit it there. Ctrl Enter saves.
        </div>
      </div>
    </>
  );
}

function CalcInspector({ c }: { c: CalcMeta }) {
  return (
    <>
      <div className="insp-head">
        <h3>{c.name}</h3>
        <div className="sub">calc card · {c.values.length} named values</div>
      </div>
      <div className="insp-sec">
        <div className="muted small" style={{ lineHeight: 1.6 }}>
          Values are referred to by name in any formula on the board. Names with spaces or symbols are written in braces, for example{" "}
          <span className="tk-board mono">{"{mean mpg}"}</span>. Double-click a formula to edit it, or a name to rename it.
        </div>
      </div>
      <div className="insp-sec">
        {c.values.map((v) => (
          <div key={v.id} style={{ marginBottom: 8 }}>
            <span className="tk-board" style={{ padding: "0 4px", fontWeight: 600 }}>
              {v.name}
            </span>{" "}
            = <b className="num">{v.error ? "error" : fmt(v.value)}</b>
            <div className="mono small muted">{v.text}</div>
            {v.error && <div className="fx-msg err">{v.error}</div>}
          </div>
        ))}
      </div>
    </>
  );
}

const PANEL_MIN = 260;
const PANEL_MAX = 1600; // CSS also holds it to 60% of the window

/** The side panel, with a handle on its left edge to change its width: drag it, use the
 *  arrow keys on it, or double-click it for the default width. The width is remembered. */
function SidePanel({ children, onKeyDown }: { children: ReactNode; onKeyDown?: (e: React.KeyboardEvent) => void }) {
  const width = usePrefs((s) => s.inspectorWidth);
  const setPref = usePrefs((s) => s.setPref);
  const panel = useRef<HTMLElement>(null);
  const clamp = (w: number) => Math.round(Math.min(PANEL_MAX, Math.max(PANEL_MIN, w)));
  const startDrag = (e: React.PointerEvent<HTMLDivElement>) => {
    const el = panel.current;
    if (!el || e.button !== 0) return;
    e.preventDefault();
    const handle = e.currentTarget;
    handle.setPointerCapture(e.pointerId);
    // pointer positions are in screen pixels; the panel's width is in CSS pixels
    const scale = el.getBoundingClientRect().width / el.offsetWidth || 1;
    const x0 = e.clientX;
    const w0 = el.offsetWidth;
    let w = w0;
    document.body.classList.add("resizing-panel");
    // the width goes straight to the element while dragging; the preference is saved once
    const move = (ev: PointerEvent) => {
      w = clamp(w0 + (x0 - ev.clientX) / scale);
      el.style.width = `${w}px`;
    };
    const up = () => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", up);
      handle.removeEventListener("pointercancel", up);
      document.body.classList.remove("resizing-panel");
      setPref("inspectorWidth", Math.min(w, el.offsetWidth));
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", up);
    handle.addEventListener("pointercancel", up);
  };
  const onHandleKey = (e: React.KeyboardEvent) => {
    const step = e.shiftKey ? 64 : 16;
    const now = panel.current?.offsetWidth ?? width;
    if (e.key === "ArrowLeft") setPref("inspectorWidth", clamp(now + step));
    else if (e.key === "ArrowRight") setPref("inspectorWidth", clamp(now - step));
    else if (e.key === "Home") setPref("inspectorWidth", DEFAULT_PREFS.inspectorWidth);
    else return;
    e.preventDefault();
    e.stopPropagation();
  };
  return (
    <aside className="inspector" ref={panel} style={{ width }} onKeyDown={onKeyDown}>
      <div
        className="insp-resize"
        role="separator"
        aria-orientation="vertical"
        aria-label="Side panel width"
        aria-valuenow={width}
        aria-valuemin={PANEL_MIN}
        aria-valuemax={PANEL_MAX}
        tabIndex={0}
        title="Drag to resize. Double-click for the default width."
        onPointerDown={startDrag}
        onDoubleClick={() => setPref("inspectorWidth", DEFAULT_PREFS.inspectorWidth)}
        onKeyDown={onHandleKey}
      />
      <div className="insp-body">{children}</div>
    </aside>
  );
}

export function Inspector() {
  const selected = useStore((s) => s.selected);
  const c = useStore((s) => s.board.cards.find((x) => x.id === s.selected));
  const board = useStore((s) => s.board);
  if (!selected || !c) {
    const nt = board.cards.filter((x) => x.kind === "table").length;
    return (
      <SidePanel>
        <div className="insp-head">
          <h3>Board</h3>
          <div className="sub">
            {nt} table{nt === 1 ? "" : "s"} · {board.cards.length - nt} other card{board.cards.length - nt === 1 ? "" : "s"} · {board.edges.length} link{board.edges.length === 1 ? "" : "s"}
          </div>
        </div>
        <div className="insp-sec small" style={{ lineHeight: 1.8 }}>
          <h4>Shortcuts</h4>
          <div className="kv">
            <span className="k">Ctrl K</span>
            <span>Command palette</span>
            <span className="k">Ctrl I</span>
            <span>Import a file</span>
            <span className="k">Ctrl Z / Y</span>
            <span>Undo / redo</span>
            <span className="k">Ctrl S</span>
            <span>Save the board</span>
            <span className="k">Ctrl D</span>
            <span>Fill down</span>
            <span className="k">Shift click</span>
            <span>Pick several cards to move together</span>
            <span className="k">Shift F</span>
            <span>Fit the board</span>
            <span className="k">Ctrl scroll</span>
            <span>Zoom</span>
            <span className="k">Delete</span>
            <span>Delete the selected card</span>
          </div>
        </div>
        <div className="insp-sec small muted" style={{ lineHeight: 1.6 }}>
          Select a card to see its recipe, formulas, formats and change log. Click a column header to inspect the column.
        </div>
      </SidePanel>
    );
  }
  return (
    <SidePanel onKeyDown={(e) => e.stopPropagation()}>
      {c.kind === "table" && <TableInspector t={c} />}
      {c.kind === "plot" && <PlotInspector p={c} />}
      {c.kind === "calc" && <CalcInspector c={c} />}
      {c.kind === "text" && <TextInspector c={c} />}
      {c.error && (
        <div className="insp-sec">
          <h4>Error</h4>
          <div className="fx-msg err">{c.error}</div>
        </div>
      )}
    </SidePanel>
  );
}
