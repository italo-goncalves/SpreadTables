// Dialogs for blank tables, board functions and the solver.
import { useEffect, useMemo, useState } from "react";
import { MarkdownNotes } from "../components/MarkdownNotes";
import { NumberField } from "../components/NumberField";
import { FormulaInput } from "../formula/FormulaInput";
import { kernel } from "../kernel/client";
import { cmd, toast, useStore } from "../store";
import type { CalcMeta, TableMeta, FuncMeta, FuncParam, ParamKind, SolverConstraint, SolverResult, SolverSetup, SolverVar } from "../types";
import { I } from "../components/icons";
import { Dialog } from "./Dialogs";
import { forget, recall, remember, useRemembered } from "../remember";

const close = () => useStore.setState({ dialog: null });

// ---- new blank table ----------------------------------------------------------------------------

const COL_KINDS: [string, string][] = [
  ["float", "decimal"],
  ["int", "whole number"],
  ["text", "text"],
  ["bool", "true / false"],
  ["date", "date"],
];

export function NewTableDialog({ calc = false }: { calc?: boolean }) {
  const key = calc ? "newcalc" : "newtable";
  const [name, setName] = useState(calc ? "calc table" : "table");
  const [rows, setRows] = useRemembered(`${key}.rows`, calc ? 5 : 10);
  const [cols, setCols] = useRemembered<{ name: string; kind: string }[]>(
    `${key}.cols`,
    calc
      ? [
          { name: "item", kind: "text" },
          { name: "value", kind: "float" },
        ]
      : [
          { name: "A", kind: "float" },
          { name: "B", kind: "float" },
          { name: "C", kind: "float" },
        ],
  );
  const [busy, setBusy] = useState(false);
  const setCol = (i: number, p: Partial<{ name: string; kind: string }>) => setCols(cols.map((c, j) => (j === i ? { ...c, ...p } : c)));
  const names = cols.map((c) => c.name.trim().toLowerCase());
  const dup = names.some((n, i) => n && names.indexOf(n) !== i);
  const empty = cols.some((c) => !c.name.trim());
  const tooBig = calc && rows * cols.length > CALC_MAX_CELLS;
  const valid = !!name.trim() && cols.length > 0 && !dup && !empty && rows >= 0 && rows <= 1_000_000 && !tooBig;
  const go = async () => {
    setBusy(true);
    const r = await cmd<{ card: string }>(calc ? "new_calc_table" : "new_table", {
      name,
      rows,
      columns: cols.map((c) => ({ name: c.name.trim(), kind: c.kind })),
    });
    setBusy(false);
    if (r) {
      useStore.setState({ selected: r.card, dialog: null });
    }
  };
  const nextName = () => {
    for (let i = 0; i < 702; i++) {
      const n = i < 26 ? String.fromCharCode(65 + i) : String.fromCharCode(64 + Math.floor(i / 26)) + String.fromCharCode(65 + (i % 26));
      if (!names.includes(n.toLowerCase())) return n;
    }
    return "column";
  };
  return (
    <Dialog
      title={calc ? "New calc table" : "New blank table"}
      foot={
        <>
          <span className="muted small" style={{ marginRight: "auto" }}>
            {dup
              ? "Two columns have the same name."
              : empty
                ? "Every column needs a name."
                : tooBig
                  ? `A calc table holds at most ${CALC_MAX_CELLS.toLocaleString()} cells.`
                  : "Type values in or paste them; types can change later."}
          </span>
          <button className="btn" onClick={close}>
            Cancel
          </button>
          <button className="btn primary" disabled={!valid || busy} onClick={go}>
            Create table
          </button>
        </>
      }
    >
      <div className="grid2">
        <div className="field">
          <label>Name</label>
          <input className="input" autoFocus value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); if (valid) go(); } }} />
        </div>
        <div className="field">
          <label>Rows</label>
          <NumberField value={rows} min={0} max={1000000} integer unit="rows" onChange={setRows} />
        </div>
      </div>
      <div className="field">
        <label>Columns</label>
        <div className="rows-edit">
          {cols.map((c, i) => (
            <div key={i} className="row-edit">
              <input className="input" value={c.name} onChange={(e) => setCol(i, { name: e.target.value })} placeholder="column name" />
              <select className="input" value={c.kind} onChange={(e) => setCol(i, { kind: e.target.value })}>
                {COL_KINDS.map(([k, label]) => (
                  <option key={k} value={k}>
                    {label}
                  </option>
                ))}
              </select>
              <button className="btn icon" title="Remove column" disabled={cols.length === 1} onClick={() => setCols(cols.filter((_, j) => j !== i))}>
                <I.close />
              </button>
            </div>
          ))}
        </div>
        <div>
          <button className="btn" onClick={() => setCols([...cols, { name: nextName(), kind: cols[cols.length - 1]?.kind ?? "float" }])}>
            <I.plus /> Add column
          </button>
        </div>
      </div>
      {calc ? (
        <div className="muted small">
          The first column holds the row names. Type <span className="mono">=…</span> in any other cell to give it its own formula, and refer to a cell
          by its row name: <span className="mono">=[value]@Revenue - [value]@Cost</span>. Where every row follows one rule, a formula column is simpler.
        </div>
      ) : (
        <div className="muted small">
          A one-row table of numbers works as a set of parameters: other tables can use its columns as single values, for example{" "}
          <span className="mono">=[x] * params[k]</span>, and the solver can change them.
        </div>
      )}
    </Dialog>
  );
}

const CALC_MAX_CELLS = 10_000;

// ---- copy as calc table ------------------------------------------------------------------------

export function CopyCalcDialog({ card }: { card: string }) {
  const t = useStore((s) => s.board.cards.find((c) => c.id === card)) as TableMeta | undefined;
  const firstText = t?.columns.find((c) => c.kind === "text") ?? t?.columns[0];
  const [rownames, setRownames] = useState(firstText?.id ?? "");
  const [name, setName] = useState(t ? `${t.name} calc` : "calc table");
  const [busy, setBusy] = useState(false);
  if (!t) return null;
  const cells = t.nrows * t.columns.length;
  const tooBig = cells > CALC_MAX_CELLS;
  const go = async () => {
    setBusy(true);
    const r = await cmd<{ card: string }>("copy_as_calc_table", { card, rownames, name });
    setBusy(false);
    if (r) useStore.setState({ selected: r.card, dialog: null });
  };
  return (
    <Dialog
      title={`Copy ${t.name} as calc table`}
      foot={
        <>
          <span className="muted small" style={{ marginRight: "auto" }}>
            {tooBig ? `${cells.toLocaleString()} cells: a calc table holds at most ${CALC_MAX_CELLS.toLocaleString()}.` : "Copies the values once; the copy is not linked to this table."}
          </span>
          <button className="btn" onClick={close}>
            Cancel
          </button>
          <button className="btn primary" disabled={busy || tooBig || !name.trim()} onClick={go}>
            Copy
          </button>
        </>
      }
    >
      <div className="grid2">
        <div className="field">
          <label>Name</label>
          <input className="input" autoFocus value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); if (!tooBig) go(); } }} />
        </div>
        <div className="field">
          <label>Row names from</label>
          <select className="input" value={rownames} onChange={(e) => setRownames(e.target.value)}>
            {t.columns.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div className="muted small">Each row needs its own name in that column: formulas find rows by it, as in <span className="mono">=[value]@Revenue</span>.</div>
    </Dialog>
  );
}

// ---- board functions -------------------------------------------------------------------------------

const PARAM_KINDS: [ParamKind, string][] = [
  ["number", "number"],
  ["text", "text"],
  ["bool", "true / false"],
  ["date", "date"],
  ["any", "any"],
];

interface Draft {
  id: string | null;
  name: string;
  doc: string;
  notes: string;
  params: FuncParam[];
  text: string;
}

const blankDraft = (): Draft => ({ id: null, name: "", doc: "", notes: "", params: [{ name: "x", kind: "number" }], text: "=" });

/** A new function: the one left unsaved earlier in this session, if any. */
const newDraft = (): Draft => ({ ...blankDraft(), ...recall<Draft>("functions.new") });

function draftOf(f: FuncMeta): Draft {
  return { id: f.id, name: f.name, doc: f.doc, notes: f.notes ?? "", params: f.params.map((p) => ({ ...p })), text: f.text };
}

export function FunctionsDialog({ initial }: { initial: string | null }) {
  const board = useStore((s) => s.board);
  const fns = useMemo(() => board.functions ?? [], [board]);
  const [draft, setDraft] = useState<Draft>(() => {
    const f = fns.find((x) => x.id === initial) ?? (initial === null && fns.length ? fns[0] : undefined);
    return f ? draftOf(f) : newDraft();
  });
  useEffect(() => {
    if (draft.id === null) remember("functions.new", draft);
  }, [draft]);
  const [ok, setOk] = useState(false);
  const [busy, setBusy] = useState(false);
  const saved = draft.id ? fns.find((f) => f.id === draft.id) : undefined;
  const dirty = !saved || JSON.stringify(draftOf(saved)) !== JSON.stringify(draft);
  const set = (p: Partial<Draft>) => setDraft((d) => ({ ...d, ...p }));
  const setParam = (i: number, p: Partial<FuncParam>) => set({ params: draft.params.map((x, j) => (j === i ? { ...x, ...p } : x)) });
  const pnames = draft.params.map((p) => p.name.trim().toLowerCase());
  const badParams = pnames.some((n, i) => !n || pnames.indexOf(n) !== i);
  const nameOk = /^[\p{L}_][\p{L}\p{N}_]*$/u.test(draft.name.trim());
  const canSave = nameOk && !badParams && ok && dirty && !busy;

  const pick = (f: FuncMeta | null) => {
    setDraft(f ? draftOf(f) : newDraft());
  };
  const save = async () => {
    setBusy(true);
    const params = draft.params.map((p) => ({ id: p.id, name: p.name.trim(), kind: p.kind }));
    const r = draft.id
      ? await cmd<{ name: string }>("edit_function", { function: draft.id, name: draft.name, params, text: draft.text, doc: draft.doc, notes: draft.notes })
      : await cmd<{ function: string; name: string }>("define_function", { name: draft.name, params, text: draft.text, doc: draft.doc, notes: draft.notes });
    setBusy(false);
    if (r) {
      toast("ok", `${r.name} saved`);
      if (!draft.id) forget("functions.new");
      const id = draft.id ?? (r as any).function;
      // pick up canonical text and variable ids once the board updates
      setTimeout(() => {
        const f = (useStore.getState().board.functions ?? []).find((x) => x.id === id);
        if (f) setDraft(draftOf(f));
      }, 120);
    }
  };
  const remove = async () => {
    if (!draft.id) return;
    const r = await cmd("delete_function", { function: draft.id });
    if (r) pick(null);
  };
  const usage = `${(draft.name || "NAME").toUpperCase()}(${draft.params.map((p) => (p.name ? `[${p.name}]` : "…")).join(", ")})`;

  return (
    <Dialog
      wide
      title="Board functions"
      foot={
        <>
          {draft.id && (
            <button className="btn danger" style={{ marginRight: "auto" }} disabled={!!saved?.users.length} title={saved?.users.length ? "Used by formulas" : undefined} onClick={remove}>
              <I.trash /> Delete
            </button>
          )}
          <button className="btn" onClick={close}>
            Close
          </button>
          <button className="btn primary" disabled={!canSave} onClick={save}>
            {draft.id ? "Save changes" : "Create function"}
          </button>
        </>
      }
    >
      <div className="fn-layout">
        <div className="fn-list">
          {fns.map((f) => (
            <button key={f.id} className={draft.id === f.id ? "on" : ""} onClick={() => pick(f)}>
              <span className="tk-func mono">{f.name}</span>
              <span className="muted small mono">({f.params.map((p) => p.name).join(", ")})</span>
            </button>
          ))}
          <button className={!draft.id ? "on" : ""} onClick={() => pick(null)}>
            <I.plus /> New function
          </button>
        </div>
        <div className="fn-edit">
          <div className="grid2">
            <div className="field">
              <label>Name (used in UPPERCASE)</label>
              <input className="input mono" autoFocus={!draft.id} value={draft.name} onChange={(e) => set({ name: e.target.value })} placeholder="e.g. FIRST_ORDER" />
            </div>
            <div className="field">
              <label>Short description (one line, shown in tooltips)</label>
              <input className="input" value={draft.doc} onChange={(e) => set({ doc: e.target.value })} placeholder="optional" />
            </div>
          </div>
          {!nameOk && draft.name.trim() !== "" && <div className="fx-msg err">One word: letters, digits and _, starting with a letter.</div>}
          <div className="field">
            <label>Variables, in the order they are given</label>
            <div className="rows-edit">
              {draft.params.map((p, i) => (
                <div key={p.id ?? `new${i}`} className="row-edit">
                  <input className="input mono" value={p.name} onChange={(e) => setParam(i, { name: e.target.value })} placeholder="name" />
                  <select className="input" value={p.kind} onChange={(e) => setParam(i, { kind: e.target.value as ParamKind })}>
                    {PARAM_KINDS.map(([k, label]) => (
                      <option key={k} value={k}>
                        {label}
                      </option>
                    ))}
                  </select>
                  <button
                    className="btn icon"
                    title="Move up"
                    disabled={i === 0}
                    onClick={() => {
                      const ps = [...draft.params];
                      [ps[i - 1], ps[i]] = [ps[i], ps[i - 1]];
                      set({ params: ps });
                    }}
                  >
                    ↑
                  </button>
                  <button className="btn icon" title="Remove variable" onClick={() => set({ params: draft.params.filter((_, j) => j !== i) })}>
                    <I.close />
                  </button>
                </div>
              ))}
            </div>
            <div>
              <button className="btn" onClick={() => set({ params: [...draft.params, { name: "", kind: "number" }] })}>
                <I.plus /> Add variable
              </button>
            </div>
            {badParams && draft.params.length > 0 && <div className="fx-msg err">Every variable needs its own name.</div>}
          </div>
          <div className="field">
            <label>Formula, using the variables in [brackets]</label>
            <FormulaInput value={draft.text} onChange={(t) => set({ text: t })} fn={{ params: draft.params, id: draft.id, name: draft.name.trim() || "F" }} onCheck={setOk} onSubmit={() => canSave && save()} />
          </div>
          <div className="muted small" style={{ lineHeight: 1.7 }}>
            Use it in any formula as <span className="mono">{usage}</span>: table columns, values or other expressions fill the variables. A column of a one-row
            table counts as a single value, so parameters can live in their own small table.
            {saved && (
              <>
                <br />
                {saved.users.length ? `Used by ${saved.users.join(", ")}.` : "Not used yet."}
              </>
            )}
          </div>
          <div className="field" style={{ marginTop: 12 }}>
            <label>Long description: what it computes, its variables, units, sources (Markdown)</label>
            <MarkdownNotes
              label="Long description"
              value={draft.notes}
              onChange={(notes) => set({ notes })}
              placeholder="Double-click to write a longer description in Markdown. It shows in Formula functions (F1) when this function is clicked."
            />
          </div>
        </div>
      </div>
    </Dialog>
  );
}

// ---- solver --------------------------------------------------------------------------------------

interface Candidate {
  card: string;
  name: string;
  blank: boolean;
  rows: number;
  columns: { id: string; name: string; kind: string; preview: unknown[] }[];
}

const METHODS: [SolverSetup["method"], string, string][] = [
  ["auto", "Automatic", "Gradient search (L-BFGS-B, or SLSQP with constraints), falling back to Powell if it gets stuck."],
  ["lbfgsb", "Gradient (L-BFGS-B)", "Fast for smooth objectives; respects the bounds."],
  ["neldermead", "Simplex (Nelder–Mead)", "No derivatives; robust for a few variables."],
  ["powell", "Powell", "No derivatives; respects the bounds."],
  ["slsqp", "SLSQP", "Gradient search with the constraints below."],
  ["evolution", "Evolutionary", "Global search inside the bounds (every variable needs both); slower."],
];

const num = (s: string): number | null => {
  if (s.trim() === "") return null;
  const v = Number(s.replace(",", "."));
  return Number.isFinite(v) ? v : null;
};
const fmt = (v: number | null | undefined) => (v === null || v === undefined ? "—" : Number(v.toPrecision(6)).toString());

function emptySetup(objective?: { card: string; value: string }): SolverSetup {
  return { name: "", objective: objective ?? { card: "", value: "" }, goal: "min", target: null, variables: [], constraints: [], method: "auto", max_seconds: 60 };
}

function NumInput({ value, onChange, placeholder }: { value: number | null; onChange: (v: number | null) => void; placeholder?: string }) {
  const [text, setText] = useState(value === null ? "" : String(value));
  useEffect(() => {
    if (num(text) !== value) setText(value === null ? "" : String(value));
  }, [value]);
  return (
    <input
      className={`input num${text.trim() && num(text) === null ? " bad" : ""}`}
      value={text}
      placeholder={placeholder}
      onChange={(e) => {
        setText(e.target.value);
        onChange(num(e.target.value));
      }}
    />
  );
}

export function SolverDialog({ objective, solver }: { objective?: { card: string; value: string }; solver?: string }) {
  const board = useStore((s) => s.board);
  const progress = useStore((s) => s.progress);
  const solvers = useMemo(() => board.solvers ?? [], [board]);
  const calcs = useMemo(() => board.cards.filter((c): c is CalcMeta => c.kind === "calc"), [board]);
  const values = useMemo(() => calcs.flatMap((c) => c.values.map((v) => ({ card: c.id, cardName: c.name, ...v }))), [calcs]);
  const [setup, setSetup] = useState<SolverSetup>(() => {
    const s = solvers.find((x) => x.id === solver) ?? (objective ? solvers.find((x) => x.objective.card === objective.card && x.objective.value === objective.value) : undefined);
    if (s) return JSON.parse(JSON.stringify(s));
    if (!objective && solvers.length) return JSON.parse(JSON.stringify(solvers[0]));
    const draft = recall<SolverSetup>("solver.new");
    const ok = (o: { card: string; value: string }) => values.some((v) => v.card === o.card && v.id === o.value);
    if (draft && ok(draft.objective) && (!objective || (draft.objective.card === objective.card && draft.objective.value === objective.value)))
      return JSON.parse(JSON.stringify(draft));
    const first = values[0];
    return emptySetup(objective ?? (first ? { card: first.card, value: first.id } : undefined));
  });
  useEffect(() => {
    if (setup.id) forget("solver.new");
    else remember("solver.new", setup);
  }, [setup]);
  const [cands, setCands] = useState<Candidate[] | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<SolverResult | null>(setup.last ?? null);
  const set = (p: Partial<SolverSetup>) => setSetup((s) => ({ ...s, ...p }));
  const objKey = `${setup.objective.card}|${setup.objective.value}`;
  const objVal = values.find((v) => v.card === setup.objective.card && v.id === setup.objective.value);
  const objCard = calcs.find((c) => c.id === setup.objective.card);
  const pickObjective = (card: string, value: string) => {
    setSetup({ ...emptySetup({ card, value }), method: setup.method, max_seconds: setup.max_seconds });
    setResult(null);
  };

  // tables the objective depends on
  useEffect(() => {
    if (!setup.objective.card) {
      setCands([]);
      return;
    }
    let live = true;
    kernel
      .call<Candidate[]>("solver_candidates", { card: setup.objective.card, value: setup.objective.value })
      .then((c) => {
        if (!live) return;
        setCands(c);
        // a fresh setup starts with the one-row blank tables (parameters) selected
        setSetup((s) => {
          if (s.variables.length || s.id) return s;
          const vars: SolverVar[] = c.filter((t) => t.blank && t.rows === 1).flatMap((t) => t.columns.filter((x) => x.kind === "float").map((x) => ({ card: t.card, col: x.id, lo: null, hi: null })));
          return { ...s, variables: vars };
        });
      })
      .catch(() => live && setCands([]));
    return () => {
      live = false;
    };
  }, [objKey, refresh]);

  const varOf = (card: string, col: string) => setup.variables.find((v) => v.card === card && v.col === col);
  const toggleVar = (card: string, col: string) =>
    set({ variables: varOf(card, col) ? setup.variables.filter((v) => !(v.card === card && v.col === col)) : [...setup.variables, { card, col, lo: null, hi: null }] });
  const setVar = (card: string, col: string, p: Partial<SolverVar>) => set({ variables: setup.variables.map((v) => (v.card === card && v.col === col ? { ...v, ...p } : v)) });
  const setCons = (i: number, p: Partial<SolverConstraint>) => set({ constraints: setup.constraints.map((k, j) => (j === i ? { ...k, ...p } : k)) });
  const nCells = setup.variables.reduce((n, v) => n + (cands?.find((t) => t.card === v.card)?.rows ?? 0), 0);
  const ready = !!objVal && setup.variables.length > 0 && (setup.goal !== "target" || setup.target !== null) && setup.constraints.every((k) => k.card && k.rhs !== null);
  const loadSaved = (id: string) => {
    const s = solvers.find((x) => x.id === id);
    const next = s ? JSON.parse(JSON.stringify(s)) : emptySetup(setup.objective);
    setSetup(next);
    setResult(next.last ?? null);
  };
  const payload = () => ({ ...setup, name: setup.name.trim() || objVal?.name || "solver" });
  const save = async () => {
    const r = await cmd<{ solver: string }>("save_solver", { setup: payload(), solver: setup.id ?? null });
    if (r) {
      set({ id: r.solver, name: payload().name });
      toast("ok", "Solver setup saved with the board");
    }
    return r?.solver;
  };
  const run = async () => {
    setBusy(true);
    setResult(null);
    const id = setup.id ? await save() : undefined;
    const r = await cmd<SolverResult>("run_solver", id ? { solver: id } : { setup: payload() });
    setBusy(false);
    if (r) setResult(r);
    setRefresh((n) => n + 1);
  };
  const remove = async () => {
    if (!setup.id) return;
    const r = await cmd("delete_solver", { solver: setup.id });
    if (r) {
      setSetup(emptySetup(setup.objective));
      setResult(null);
    }
  };
  const prog = setup.objective.card ? progress[setup.objective.card] : undefined;
  const method = METHODS.find((m) => m[0] === setup.method)!;

  return (
    <Dialog
      wide
      title="Solver"
      foot={
        <>
          {setup.id && (
            <button className="btn danger" onClick={remove} disabled={busy}>
              <I.trash /> Delete setup
            </button>
          )}
          <span className="muted small" style={{ marginRight: "auto" }}>
            {busy ? prog ?? "Solving…" : nCells ? `${nCells} cell${nCells === 1 ? "" : "s"} to change` : "Choose the cells to change"}
          </span>
          {busy ? (
            <button className="btn" onClick={() => kernel.stop()} title="End the search at the next try; the best values found so far are kept">
              Stop solving
            </button>
          ) : (
            <button className="btn" onClick={close}>
              Close
            </button>
          )}
          <button className="btn" onClick={save} disabled={!ready || busy}>
            {setup.id ? "Save setup" : "Save with board"}
          </button>
          <button className="btn primary" onClick={run} disabled={!ready || busy}>
            <I.target /> {busy ? "Solving…" : "Solve"}
          </button>
        </>
      }
    >
      {solvers.length > 0 && (
        <div className="field">
          <label>Saved setups</label>
          <select className="input" value={setup.id ?? ""} onChange={(e) => loadSaved(e.target.value)}>
            <option value="">New setup</option>
            {solvers.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </div>
      )}
      <div className="grid2">
        <div className="field">
          <label htmlFor="solver-obj-card">Objective: a calc card, then one of its values</label>
          <div className="obj-pick">
            <select
              id="solver-obj-card"
              className="input"
              aria-label="Calc card of the objective"
              value={objCard ? objCard.id : ""}
              onChange={(e) => {
                // a calc card picked: its first value is the objective until another is chosen
                const c = calcs.find((x) => x.id === e.target.value);
                pickObjective(c?.id ?? "", c?.values[0]?.id ?? "");
              }}
            >
              {!objCard && <option value="">{calcs.length ? "Choose a calc card" : "No calc cards"}</option>}
              {calcs.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
            <select
              className="input"
              aria-label="Objective value"
              disabled={!objCard || !objCard.values.length}
              title={!objCard ? "Choose a calc card first" : !objCard.values.length ? "This calc card has no values" : undefined}
              value={objVal ? objKey : ""}
              onChange={(e) => pickObjective(objCard!.id, e.target.value.split("|")[1])}
            >
              {!objVal && <option value="">{objCard && !objCard.values.length ? "No values" : "Choose a value"}</option>}
              {objCard?.values.map((v) => (
                <option key={v.id} value={`${objCard.id}|${v.id}`}>
                  {v.name}
                </option>
              ))}
            </select>
          </div>
          {objVal && (
            <div className="muted small mono" title={objVal.text}>
              now {objVal.error ? "error" : fmt(typeof objVal.value === "number" ? objVal.value : null)} · {objVal.text}
            </div>
          )}
        </div>
        <div className="field">
          <label>Goal</label>
          <div className="tabs">
            {(
              [
                ["min", "Minimise"],
                ["max", "Maximise"],
                ["target", "Reach value"],
              ] as const
            ).map(([g, label]) => (
              <button key={g} className={setup.goal === g ? "on" : ""} onClick={() => set({ goal: g })}>
                {label}
              </button>
            ))}
          </div>
          {setup.goal === "target" && <NumInput value={setup.target} onChange={(v) => set({ target: v })} placeholder="target value" />}
        </div>
      </div>

      <div className="field">
        <label>Cells to change: every row of the ticked columns, optionally within bounds</label>
        {cands === null ? (
          <div className="muted small">Looking for the tables this value depends on…</div>
        ) : cands.length === 0 ? (
          <div className="muted small">
            {objVal ? `“${objVal.name}” does not depend on any table you can type into. Create a blank table of parameters (Board › New blank table) and use it in the formulas.` : "Choose an objective."}
          </div>
        ) : (
          <div className="solver-vars">
            {cands.map((t) => (
              <div key={t.card} className="solver-table">
                <div className="solver-thead">
                  <I.table /> <b>{t.name}</b>
                  <span className="muted small">
                    {t.rows} row{t.rows === 1 ? "" : "s"}
                    {t.blank ? " · blank table" : ""}
                  </span>
                </div>
                {t.columns.length === 0 && <div className="muted small">No number columns.</div>}
                {t.columns.map((c) => {
                  const v = varOf(t.card, c.id);
                  return (
                    <div key={c.id} className={`solver-col${v ? " on" : ""}`}>
                      <label className="solver-check">
                        <input type="checkbox" checked={!!v} onChange={() => toggleVar(t.card, c.id)} />
                        <span className="tk-column mono">{c.name}</span>
                        <span className="muted small num">{c.preview.map((x) => (typeof x === "number" ? fmt(x) : x === null ? "—" : String(x))).join(", ")}{t.rows > 3 ? ", …" : ""}</span>
                      </label>
                      {v && (
                        <div className="solver-bounds">
                          <NumInput value={v.lo} onChange={(lo) => setVar(t.card, c.id, { lo })} placeholder="min" />
                          <span className="muted">≤ value ≤</span>
                          <NumInput value={v.hi} onChange={(hi) => setVar(t.card, c.id, { hi })} placeholder="max" />
                        </div>
                      )}
                      {v && c.kind === "int" && <div className="fx-msg err">Whole numbers: change the type to decimal first.</div>}
                    </div>
                  );
                })}
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="field">
        <label>Constraints on other calc values</label>
        <div className="rows-edit">
          {setup.constraints.map((k, i) => (
            <div key={i} className="row-edit">
              <select className="input" value={`${k.card}|${k.value}`} onChange={(e) => { const [card, value] = e.target.value.split("|"); setCons(i, { card, value }); }}>
                {calcs.map((c) => (
                  <optgroup key={c.id} label={c.name}>
                    {c.values.map((v) => (
                      <option key={v.id} value={`${c.id}|${v.id}`}>
                        {v.name}
                      </option>
                    ))}
                  </optgroup>
                ))}
              </select>
              <select className="input" style={{ width: 70 }} value={k.op} onChange={(e) => setCons(i, { op: e.target.value as SolverConstraint["op"] })}>
                <option value="<=">≤</option>
                <option value=">=">≥</option>
                <option value="=">=</option>
              </select>
              <NumInput value={k.rhs} onChange={(rhs) => setCons(i, { rhs })} placeholder="limit" />
              <button className="btn icon" title="Remove constraint" onClick={() => set({ constraints: setup.constraints.filter((_, j) => j !== i) })}>
                <I.close />
              </button>
            </div>
          ))}
        </div>
        <div>
          <button className="btn" disabled={!values.length} onClick={() => set({ constraints: [...setup.constraints, { card: values[0].card, value: values[0].id, op: "<=", rhs: null }] })}>
            <I.plus /> Add constraint
          </button>
        </div>
      </div>

      <div className="grid2">
        <div className="field">
          <label>Method</label>
          <select className="input" value={setup.method} onChange={(e) => set({ method: e.target.value as SolverSetup["method"] })}>
            {METHODS.map(([m, label]) => (
              <option key={m} value={m}>
                {label}
              </option>
            ))}
          </select>
          <div className="muted small">{method[2]}</div>
        </div>
        <div className="grid2">
          <div className="field">
            <label>Time limit (s)</label>
            <NumInput value={setup.max_seconds} onChange={(v) => set({ max_seconds: v ?? 60 })} />
          </div>
          <div className="field">
            <label>Setup name</label>
            <input className="input" value={setup.name} placeholder={objVal?.name ?? ""} onChange={(e) => set({ name: e.target.value })} />
          </div>
        </div>
      </div>

      {result && (
        <div className={`solver-result ${result.status}`}>
          <div>
            <b>{result.status === "ok" ? "Solved" : result.status === "stopped" ? "Stopped" : "Finished with a warning"}</b>
            {": "}
            {objVal?.name ?? result.objective} {fmt(result.before)} → <b>{fmt(result.after)}</b>
            <span className="muted small">
              {" "}
              · {result.evaluations} tries · {result.seconds} s
            </span>
          </div>
          {result.message && <div className="muted small">{result.message}</div>}
          {result.changed?.map((t) => (
            <div key={t.card} className="small mono">
              {t.name}:{" "}
              {Object.entries(t.columns)
                .map(([n, vs]) => `${n} = ${vs.length > 4 ? vs.slice(0, 4).map(fmt).join(", ") + ", …" : vs.map(fmt).join(", ")}`)
                .join(" · ")}
            </div>
          ))}
          {result.changed && <div className="muted small">The new values are in the tables; Undo (Ctrl+Z) brings back the old ones.</div>}
        </div>
      )}
    </Dialog>
  );
}

// ---- validation rule ---------------------------------------------------------------------------

export function ValidationDialog({ card, cols }: { card: string; cols: string[] }) {
  const t = useStore((s) => s.board.cards.find((c) => c.id === card)) as TableMeta | undefined;
  const picked = t?.columns.filter((c) => cols.includes(c.id)) ?? [];
  const rule = picked[0]?.rule ?? {};
  const [values, setValues] = useState((rule.values ?? []).map(String).join("\n"));
  const [min, setMin] = useState(rule.min != null ? String(rule.min) : "");
  const [max, setMax] = useState(rule.max != null ? String(rule.max) : "");
  const [required, setRequired] = useState(!!rule.required);
  const [busy, setBusy] = useState(false);
  if (!t || !picked.length) return null;
  const ranged = picked.every((c) => c.kind === "int" || c.kind === "float" || c.kind === "date");
  const list = values
    .split(/\n|,/)
    .map((v) => v.trim())
    .filter(Boolean);
  const save = async (clear = false) => {
    setBusy(true);
    const r = await cmd("set_validation", {
      card,
      cols,
      rule: clear ? null : { values: list.length ? list : null, min: ranged ? min : null, max: ranged ? max : null, required },
    });
    setBusy(false);
    if (r) close();
  };
  return (
    <Dialog
      title={`Validation · ${picked.length === 1 ? picked[0].name : `${picked.length} columns`}`}
      foot={
        <>
          <span className="muted small" style={{ marginRight: "auto" }}>
            Typing and pasting are checked; a value that breaks the rule is refused.
          </span>
          <button className="btn" disabled={busy} onClick={() => save(true)}>
            No rule
          </button>
          <button className="btn primary" disabled={busy} onClick={() => save()}>
            Apply
          </button>
        </>
      }
    >
      <div className="field">
        <label>Allowed values (one per line or separated by commas; empty: any)</label>
        <textarea className="input" rows={4} value={values} onChange={(e) => setValues(e.target.value)} />
      </div>
      {ranged && (
        <div className="grid2">
          <div className="field">
            <label>Minimum</label>
            <input className="input" value={min} onChange={(e) => setMin(e.target.value)} />
          </div>
          <div className="field">
            <label>Maximum</label>
            <input className="input" value={max} onChange={(e) => setMax(e.target.value)} />
          </div>
        </div>
      )}
      <label className="small" style={{ display: "flex", gap: 6, alignItems: "center", marginTop: 6 }}>
        <input type="checkbox" checked={required} onChange={(e) => setRequired(e.target.checked)} /> Required (cells cannot be left empty)
      </label>
    </Dialog>
  );
}
