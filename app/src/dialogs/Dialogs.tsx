import { KeyboardEvent as ReactKeyboardEvent, ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { NumberField } from "../components/NumberField";
import { parseNumber } from "../numbers";
import { FormulaInput } from "../formula/FormulaInput";
import { kernel } from "../kernel/client";
import { usePrefs } from "../prefs";
import { UI_SCALES } from "../zoom";
import { SortPopover } from "../components/SortPopover";
import { call, card as getCard, cmd, reportError, setTheme, tables, toast, trackJob, useStore } from "../store";
import type { FilterSpec, RecoveredBoard, TableMeta } from "../types";
import { I } from "../components/icons";
import { saveScript } from "../actions";
import { FileBrowser } from "./FileBrowser";
import { FunctionHelpDialog } from "../formula/FunctionHelp";
import { CleanDialog, NearDuplicatesDialog } from "./Clean";
import { SampleDialog } from "./Sample";
import { SimulationDialog } from "./Simulation";
import { PcaDialog } from "./Pca";
import { FitDialog } from "./Fit";
import { basename } from "../paths";
import { CopyCalcDialog, FunctionsDialog, NewTableDialog, SolverDialog, ValidationDialog } from "./Tools";
import { forget, keepCol, keepCols, recall, remember, useRemembered } from "../remember";

const FOCUSABLE = 'input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), button:not([disabled]), [href], [tabindex]:not([tabindex="-1"])';
let dialogSeq = 0;

/**
 * The shell every dialog shares. It takes focus when it opens, keeps Tab inside, gives focus back to
 * the control that opened it, closes on Esc, and confirms with Enter by pressing the footer's
 * primary button (not in a text area or on a button, where Enter already means something).
 */
export function Dialog({ title, children, foot, wide, onClose }: { title: ReactNode; children: ReactNode; foot?: ReactNode; wide?: boolean; onClose?: () => void }) {
  const close = onClose ?? (() => useStore.setState({ dialog: null }));
  const box = useRef<HTMLDivElement>(null);
  const downOnScrim = useRef(false);
  const titleId = useMemo(() => `dlg-title-${++dialogSeq}`, []);
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    const el = box.current;
    // a field that asked for autoFocus already has it; otherwise the first field of the body, or the dialog itself
    if (el && !el.contains(document.activeElement)) {
      const first = el.querySelector<HTMLElement>(`.dialog-body :is(${FOCUSABLE})`);
      (first ?? el).focus({ preventScroll: true });
    }
    return () => {
      if (opener?.isConnected) opener.focus({ preventScroll: true });
    };
  }, []);
  const onKeyDown = (e: ReactKeyboardEvent) => {
    // keys typed in a dialog never reach the board's shortcuts
    e.stopPropagation();
    if (e.nativeEvent.isComposing) return;
    if (e.key === "Escape" && !e.defaultPrevented) {
      e.preventDefault();
      close();
    } else if (e.key === "Enter" && !e.shiftKey && !e.ctrlKey && !e.altKey && !e.metaKey && !e.defaultPrevented) {
      const t = e.target as HTMLElement;
      if (t.tagName === "TEXTAREA" || t.tagName === "BUTTON" || t.tagName === "A" || t.tagName === "SELECT") return;
      const primary = box.current?.querySelector<HTMLButtonElement>(".dialog-foot .btn.primary");
      if (primary && !primary.disabled) {
        e.preventDefault();
        primary.click();
      }
    } else if (e.key === "Tab" && box.current) {
      const items = [...box.current.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((x) => x.offsetParent !== null);
      if (!items.length) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (e.shiftKey && (document.activeElement === first || document.activeElement === box.current)) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }
  };
  return (
    // close only on a click that both starts and ends on the scrim: a text selection dragged out of a field must not discard the dialog
    <div
      className="scrim"
      onMouseDown={(e) => (downOnScrim.current = e.target === e.currentTarget)}
      onMouseUp={(e) => {
        if (downOnScrim.current && e.target === e.currentTarget) close();
        downOnScrim.current = false;
      }}
    >
      <div ref={box} className={`dialog${wide ? " wide" : ""}`} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1} onKeyDown={onKeyDown}>
        <div className="dialog-head">
          <h3 id={titleId}>{title}</h3>
          <div className="spacer" />
          <button className="btn icon" onClick={close} title="Close (Esc)" aria-label="Close">
            <I.close />
          </button>
        </div>
        <div className="dialog-body">{children}</div>
        {foot && <div className="dialog-foot">{foot}</div>}
      </div>
    </div>
  );
}

const close = () => useStore.setState({ dialog: null });

function ColPick({ meta, value, onChange, multi = true, filter }: { meta: TableMeta; value: string[]; onChange: (v: string[]) => void; multi?: boolean; filter?: (k: string) => boolean }) {
  return (
    <div className="colpick">
      {meta.columns
        .filter((c) => !filter || filter(c.kind))
        .map((c) => {
          const on = value.includes(c.id);
          return (
            <button
              key={c.id}
              className={on ? "on" : ""}
              onClick={() => onChange(on ? value.filter((x) => x !== c.id) : multi ? [...value, c.id] : [c.id])}
              title={c.kind}
            >
              {c.name}
            </button>
          );
        })}
    </div>
  );
}

function ColSelect({ meta, value, onChange, allowNone, noneLabel = "—" }: { meta: TableMeta; value: string | null; onChange: (v: string | null) => void; allowNone?: boolean; noneLabel?: string }) {
  return (
    <select className="input" value={value ?? ""} onChange={(e) => onChange(e.target.value || null)}>
      {allowNone && <option value="">{noneLabel}</option>}
      {meta.columns.map((c) => (
        <option key={c.id} value={c.id}>
          {c.name}
        </option>
      ))}
    </select>
  );
}

// ---- import ------------------------------------------------------------------------------------

export function ImportDialog({ path, into }: { path: string; into?: string }) {
  const target = useStore((s) => s.board.cards.find((c) => c.id === into))?.name;
  const [info, setInfo] = useState<any>(null);
  const [sheet, setSheet] = useState<string | null>(null);
  const [delim, setDelim] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    kernel
      .call("inspect_file", { path })
      .then((r) => {
        setInfo(r);
        // the detected values, unless a choice for this file is remembered (per file:
        // another file's delimiter is no guide)
        const mine = recall<{ sheet?: string; delim?: string }>(`import|${path}`) ?? {};
        const sh = mine.sheet && r.sheets?.includes(mine.sheet) ? mine.sheet : r.sheet ?? null;
        setSheet(sh);
        setDelim(mine.delim ?? r.delimiter ?? null);
        setName(r.format === "excel" && r.sheets?.length > 1 ? `${r.name} ${sh}` : r.name);
      })
      .catch((e) => {
        reportError(e);
        close();
      });
  }, [path]);
  const go = async () => {
    setBusy(true);
    const options: Record<string, unknown> = {};
    if (info.format === "excel") options.sheet = sheet;
    else Object.assign(options, { delimiter: delim, encoding: info.encoding });
    try {
      const r = await trackJob("Importing", kernel.call("import_file", { path, options, name: name || null, into: into ?? null }));
      close();
      useStore.setState({ selected: r.card });
      if (r.changes?.length) toast("info", `Imported with ${r.changes.length} column name fix${r.changes.length > 1 ? "es" : ""}; see the inspector.`);
    } catch (e) {
      reportError(e);
      setBusy(false);
    }
  };
  // while the file is read, leaving the dialog stops the import: no table turns up later
  const leave = () => {
    if (busy) kernel.stop();
    close();
  };
  return (
    <Dialog
      wide
      title={into ? `Fill “${target}” from ${basename(path)}` : `Import ${basename(path)}`}
      onClose={leave}
      foot={
        <>
          <span className="muted small" style={{ marginRight: "auto" }}>
            {info ? `${(info.size / 1024).toFixed(info.size > 1e6 ? 0 : 1)} KB` : "Reading…"}
          </span>
          {busy ? (
            <button className="btn" onClick={() => kernel.stop()} title="Stop reading the file; no table is added">
              Stop import
            </button>
          ) : (
            <button className="btn" onClick={close}>
              Cancel
            </button>
          )}
          <button className="btn primary" disabled={!info || busy} onClick={go}>
            {busy ? "Importing…" : "Import"}
          </button>
        </>
      }
    >
      {info && (
        <>
          <div className="grid2">
            <div className="field">
              <label>Card name</label>
              {into ? <input className="input" value={target ?? ""} disabled title="The file fills this empty table, which keeps its name" /> : <input className="input" value={name} onChange={(e) => setName(e.target.value)} />}
            </div>
            {info.format === "excel" ? (
              <div className="field">
                <label>Sheet</label>
                <select
                  className="input"
                  value={sheet ?? ""}
                  onChange={(e) => {
                    // keep the suggested card name in step with the sheet, unless the user typed one
                    if (name === `${info.name} ${sheet}` || name === info.name) setName(`${info.name} ${e.target.value}`);
                    setSheet(e.target.value);
                    remember(`import|${path}`, { ...recall<object>(`import|${path}`), sheet: e.target.value });
                  }}
                >
                  {info.sheets.map((s: string) => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
              </div>
            ) : (
              <div className="field">
                <label>Delimiter · encoding {info.encoding}</label>
                <select className="input" value={delim ?? ","} onChange={(e) => {
                    setDelim(e.target.value);
                    remember(`import|${path}`, { ...recall<object>(`import|${path}`), delim: e.target.value });
                  }}>
                  <option value=",">Comma ,</option>
                  <option value=";">Semicolon ;</option>
                  <option value={"\t"}>Tab</option>
                  <option value="|">Pipe |</option>
                </select>
              </div>
            )}
          </div>
          {info.changes?.length > 0 && (
            <div className="notice">
              Some column names will be fixed so they work in formulas and code:
              <ul>
                {info.changes.slice(0, 8).map((c: string) => (
                  <li key={c}>{c}</li>
                ))}
              </ul>
            </div>
          )}
          <div className="preview-wrap">
            <table className="preview-table num">
              <thead>
                <tr>
                  {info.columns.map((c: string) => (
                    <th key={c}>{c}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {info.preview[0]?.map((_: unknown, r: number) => (
                  <tr key={r}>
                    {info.preview.map((col: (string | null)[], i: number) => (
                      <td key={i}>{col[r] ?? ""}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="muted small" style={{ marginTop: 8 }}>
            Preview of the first rows. Sheet selection only applies to Excel files.
          </div>
        </>
      )}
    </Dialog>
  );
}

// ---- reshape ------------------------------------------------------------------------------------

const OP_TITLES: Record<string, string> = {
  pivot: "Pivot",
  melt: "Melt to long form",
  group_by: "Group by",
  join: "Join",
  concat: "Stack tables",
  transpose: "Transpose",
  dedupe: "Remove duplicates",
};

export function ReshapeDialog({ op, cardId, edit }: { op: string; cardId: string; edit?: string }) {
  const board = useStore((s) => s.board);
  const meta = board.cards.find((c) => c.id === cardId) as TableMeta | undefined;
  const existing = edit ? (board.cards.find((c) => c.id === edit) as TableMeta | undefined)?.origin.recipe : undefined;
  const r = (k: string, d: any) => (existing && existing[k] !== undefined && existing[k] !== null ? existing[k] : d);
  const hello = useStore((s) => s.hello);
  // remembered for the session when creating; editing a recipe starts from the recipe.
  // Options per operation; column choices per source card.
  const fresh = !!edit;
  const cols = { card: cardId, fresh, clean: keepCols(meta) };
  const opt = { fresh };
  const [index, setIndex] = useRemembered<string[]>(`${op}.index`, r("index", []), cols);
  const [columns, setColumns] = useRemembered<string[]>(`${op}.columns`, r("columns", []), cols);
  const [values, setValues] = useRemembered<string[]>(`${op}.values`, r("values", []), cols);
  const [agg, setAgg] = useRemembered<string>(`${op}.agg`, r("agg", "mean"), opt);
  const [idVars, setIdVars] = useRemembered<string[]>(`${op}.id_vars`, r("id_vars", []), cols);
  const [valueVars, setValueVars] = useRemembered<string[]>(`${op}.value_vars`, r("value_vars", []), cols);
  const [varName, setVarName] = useRemembered<string>(`${op}.var_name`, r("var_name", "variable"), opt);
  const [valueName, setValueName] = useRemembered<string>(`${op}.value_name`, r("value_name", "value"), opt);
  const [keys, setKeys] = useRemembered<string[]>(`${op}.keys`, r("keys", []), cols);
  const [bins, setBins] = useRemembered<Record<string, BinSpec | null>>(`${op}.bins`, r("bins", {}), { card: cardId, fresh });
  const [aggs, setAggs] = useRemembered<{ col: string; fn: string; name?: string }[]>(`${op}.aggs`, r("aggs", []), {
    card: cardId,
    fresh,
    clean: (v) => v.filter((a) => keepCol(meta)(a.col) !== undefined),
  });
  const [right, setRight] = useRemembered<string | null>(`${op}.right`, () => {
    if (existing?.inputs?.[1]) return existing.inputs[1];
    const others = tables().filter((t) => t.id !== cardId);
    const names = new Set((meta?.columns ?? []).map((c) => c.name.toLowerCase()));
    // prefer a table that shares a column name (a likely key)
    return (others.find((t) => t.columns.some((c) => names.has(c.name.toLowerCase()))) ?? others[0])?.id ?? null;
  }, { card: cardId, fresh, clean: (v) => (v && tables().some((t) => t.id === v) ? v : undefined) });
  const [on, setOn] = useRemembered<[string, string][]>(`${op}.on`, r("on", []), {
    card: cardId,
    fresh,
    clean: (v) => {
      const rm = tables().find((t) => t.id === right);
      return v.filter(([a, b]) => keepCol(meta)(a) !== undefined && keepCol(rm)(b) !== undefined);
    },
  });
  const [how, setHow] = useRemembered<string>(`${op}.how`, r("how", "inner"), opt);
  const [stack, setStack] = useRemembered<string[]>(`${op}.stack`, existing?.inputs ?? [cardId], {
    card: cardId,
    fresh,
    clean: (v) => v.filter((id) => tables().some((t) => t.id === id)),
  });
  const [header, setHeader] = useRemembered<string | null>(`${op}.header`, r("header", null), { card: cardId, fresh, clean: keepCol(meta) });
  const [subset, setSubset] = useRemembered<string[]>(`${op}.subset`, r("subset", []), cols);
  const [keep, setKeep] = useRemembered<string>(`${op}.keep`, r("keep", "first"), opt);
  const [preview, setPreview] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const rightMeta = board.cards.find((c) => c.id === right) as TableMeta | undefined;

  // sensible join keys: same names
  useEffect(() => {
    if (op !== "join" || !meta || !rightMeta || on.length || existing) return;
    const pairs: [string, string][] = [];
    for (const c of meta.columns) {
      const m = rightMeta.columns.find((x) => x.name.toLowerCase() === c.name.toLowerCase());
      if (m) pairs.push([c.id, m.id]);
    }
    setOn(pairs.slice(0, 1).length ? pairs.slice(0, 1) : [[meta.columns[0].id, rightMeta.columns[0].id]]);
  }, [right]);

  useEffect(() => {
    if (op === "join" && right && on.length) {
      kernel.call("join_preview", { left: cardId, right, on }).then(setPreview).catch(() => setPreview(null));
    }
    if (op === "dedupe") {
      kernel.call("command", { name: "count_duplicates", params: { card: cardId, cols: subset.length ? subset : null } }).then(setPreview).catch(() => setPreview(null));
    }
  }, [op, right, JSON.stringify(on), JSON.stringify(subset)]);

  if (!meta) return null;
  const aggList = (hello?.aggs ?? []).filter((a) => a !== "none");
  const AGGS = ["mean", "sum", "count", "size", "median", "min", "max", "nunique", "std", "var", "first", "last"];

  const params = (): [string, Record<string, unknown>] => {
    switch (op) {
      case "pivot":
        return ["pivot", { card: cardId, index, columns, values, agg, bins: pickBins(bins, [...index, ...columns]) }];
      case "melt":
        return ["melt", { card: cardId, id_vars: idVars, value_vars: valueVars, var_name: varName, value_name: valueName }];
      case "group_by":
        return ["group_by", { card: cardId, keys, aggs, bins: pickBins(bins, keys) }];
      case "join":
        return ["join", { left: cardId, right, on, how }];
      case "concat":
        return ["concat", { cards: stack }];
      case "transpose":
        return ["transpose", { card: cardId, header }];
      case "dedupe":
        return ["dedupe", { card: cardId, subset, keep }];
    }
    return [op, {}];
  };

  const go = async () => {
    setBusy(true);
    const [name, p] = params();
    if (edit) {
      const { card: _c, left: _l, right: _r, cards: _cs, ...rest } = p as any;
      void _c;
      void _l;
      void _r;
      void _cs;
      const res = await cmd("edit_recipe", { card: edit, params: rest });
      setBusy(false);
      if (res) close();
      return;
    }
    const res = await cmd<{ card: string }>(name, p);
    setBusy(false);
    if (res) {
      close();
      useStore.setState({ selected: res.card });
    }
  };

  const twice = index.find((x) => columns.includes(x));
  // what is still missing before the operation can run (the button stays disabled)
  const missing =
    op === "pivot" ? (twice ? `“${meta.columns.find((c) => c.id === twice)?.name}” is in both the rows and the columns; use it in only one of them.` : !columns.length ? "Choose the columns whose values become new columns." : !values.length ? "Choose at least one value column." : null)
    : op === "group_by" ? (!keys.length ? "Choose at least one column to group by." : null)
    : op === "join" ? (!right ? "Choose the right table." : !on.length ? "Add at least one pair of key columns." : null)
    : op === "concat" ? (stack.length < 2 ? "Choose at least two tables." : null)
    : null;

  let body: ReactNode = null;
  if (op === "pivot")
    body = (
      <>
        <div className="field">
          <label>Rows (index) — one row per distinct combination</label>
          <ColPick meta={meta} value={index} onChange={setIndex} />
        </div>
        <div className="field">
          <label>Columns — their values become new columns</label>
          <ColPick meta={meta} value={columns} onChange={setColumns} />
        </div>
        <BinPick meta={meta} keys={[...index, ...columns]} bins={bins} setBins={setBins} />
        <div className="field">
          <label>Values</label>
          <ColPick meta={meta} value={values} onChange={setValues} />
        </div>
        <div className="field" style={{ maxWidth: 200 }}>
          <label>Aggregation</label>
          <select className="input" value={agg} onChange={(e) => setAgg(e.target.value)}>
            {AGGS.map((a) => (
              <option key={a}>{a}</option>
            ))}
          </select>
        </div>
      </>
    );
  if (op === "melt")
    body = (
      <>
        <div className="field">
          <label>Identifier columns (kept on every row)</label>
          <ColPick meta={meta} value={idVars} onChange={setIdVars} />
        </div>
        <div className="field">
          <label>Value columns (unpivoted; none selected = all others)</label>
          <ColPick meta={meta} value={valueVars} onChange={setValueVars} />
        </div>
        <div className="grid2">
          <div className="field">
            <label>Name of the variable column</label>
            <input className="input" value={varName} onChange={(e) => setVarName(e.target.value)} />
          </div>
          <div className="field">
            <label>Name of the value column</label>
            <input className="input" value={valueName} onChange={(e) => setValueName(e.target.value)} />
          </div>
        </div>
      </>
    );
  if (op === "group_by")
    body = (
      <>
        <div className="field">
          <label>Group by</label>
          <ColPick meta={meta} value={keys} onChange={setKeys} />
        </div>
        <BinPick meta={meta} keys={keys} bins={bins} setBins={setBins} />
        <div className="field">
          <label>Aggregations</label>
          {aggs.map((a, i) => (
            <div key={i} style={{ display: "grid", gridTemplateColumns: "1fr 120px 1fr 28px", gap: 6, marginBottom: 6 }}>
              <ColSelect meta={meta} value={a.col} onChange={(v) => setAggs(aggs.map((x, j) => (j === i ? { ...x, col: v! } : x)))} />
              <select className="input" value={a.fn} onChange={(e) => setAggs(aggs.map((x, j) => (j === i ? { ...x, fn: e.target.value } : x)))}>
                {AGGS.map((f) => (
                  <option key={f}>{f}</option>
                ))}
              </select>
              <input className="input" placeholder="result name (optional)" value={a.name ?? ""} onChange={(e) => setAggs(aggs.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} />
              <button className="btn icon" title="Remove this summary" aria-label="Remove summary" onClick={() => setAggs(aggs.filter((_, j) => j !== i))}>
                <I.close />
              </button>
            </div>
          ))}
          <button
            className="btn outline"
            style={{ alignSelf: "flex-start" }}
            onClick={() => setAggs([...aggs, { col: (meta.columns.find((c) => (c.kind === "float" || c.kind === "int") && !keys.includes(c.id)) ?? meta.columns[0]).id, fn: "mean" }])}
          >
            <I.plus /> Add aggregation
          </button>
          <div className="muted small">With no aggregation, the result counts rows per group.</div>
        </div>
      </>
    );
  if (op === "join")
    body = (
      <>
        <div className="grid2">
          <div className="field">
            <label>Left table</label>
            <input className="input" disabled value={meta.name} />
          </div>
          <div className="field">
            <label>Right table</label>
            <select
              className="input"
              value={right ?? ""}
              onChange={(e) => {
                setRight(e.target.value);
                setOn([]);
              }}
            >
              {tables().map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          </div>
        </div>
        {rightMeta && (
          <div className="field">
            <label>Key columns (left = right)</label>
            {on.map((p, i) => (
              <div key={i} style={{ display: "grid", gridTemplateColumns: "1fr 20px 1fr 28px", gap: 6, marginBottom: 6, alignItems: "center" }}>
                <ColSelect meta={meta} value={p[0]} onChange={(v) => setOn(on.map((x, j) => (j === i ? [v!, x[1]] : x)))} />
                <span className="muted" style={{ textAlign: "center" }}>
                  =
                </span>
                <ColSelect meta={rightMeta} value={p[1]} onChange={(v) => setOn(on.map((x, j) => (j === i ? [x[0], v!] : x)))} />
                <button className="btn icon" title="Remove this key pair" aria-label="Remove key pair" onClick={() => setOn(on.filter((_, j) => j !== i))}>
                  <I.close />
                </button>
              </div>
            ))}
            <button className="btn outline" style={{ alignSelf: "flex-start" }} onClick={() => setOn([...on, [meta.columns[0].id, rightMeta.columns[0].id]])}>
              <I.plus /> Add key pair
            </button>
          </div>
        )}
        <div className="field" style={{ maxWidth: 240 }}>
          <label>Join type</label>
          <div className="tabs">
            {["inner", "left", "right", "outer"].map((h) => (
              <button key={h} className={how === h ? "on" : ""} onClick={() => setHow(h)}>
                {h}
              </button>
            ))}
          </div>
        </div>
        {preview && (
          <div className="notice">
            {preview.distinct_keys_matched.toLocaleString()} key value{preview.distinct_keys_matched === 1 ? "" : "s"} match. {preview.left_matched.toLocaleString()} of {preview.left_rows.toLocaleString()} left rows and{" "}
            {preview.right_matched.toLocaleString()} of {preview.right_rows.toLocaleString()} right rows have a partner.
          </div>
        )}
      </>
    );
  if (op === "concat")
    body = (
      <div className="field">
        <label>Tables to stack, in order (columns are matched by name)</label>
        <div className="colpick">
          {tables().map((t) => {
            const isOn = stack.includes(t.id);
            return (
              <button key={t.id} className={isOn ? "on" : ""} onClick={() => setStack(isOn ? stack.filter((x) => x !== t.id) : [...stack, t.id])}>
                {t.name}
              </button>
            );
          })}
        </div>
      </div>
    );
  if (op === "transpose")
    body = (
      <div className="field">
        <label>Column whose values become the new column names</label>
        <ColSelect meta={meta} value={header} onChange={setHeader} allowNone noneLabel="(none: use row numbers)" />
      </div>
    );
  if (op === "dedupe")
    body = (
      <>
        <div className="field">
          <label>Compare these columns (none selected = whole rows)</label>
          <ColPick meta={meta} value={subset} onChange={setSubset} />
        </div>
        <div className="field" style={{ maxWidth: 300 }}>
          <label>Keep</label>
          <div className="tabs">
            {[
              ["first", "first"],
              ["last", "last"],
              ["none", "no copies"],
            ].map(([k, l]) => (
              <button key={k} className={keep === k ? "on" : ""} onClick={() => setKeep(k)}>
                {l}
              </button>
            ))}
          </div>
        </div>
        {preview?.extra_copies !== undefined && (
          <div className="notice">
            {preview.extra_copies.toLocaleString()} duplicate row{preview.extra_copies === 1 ? "" : "s"} will be removed from {preview.rows.toLocaleString()}.
          </div>
        )}
      </>
    );
  void aggList;
  return (
    <Dialog
      wide
      title={
        <>
          {edit ? "Edit " : ""}
          {OP_TITLES[op] ?? op} <span className="muted">· {meta.name}</span>
        </>
      }
      foot={
        <>
          <span className="small" style={{ marginRight: "auto", color: missing ? "var(--st-orange)" : "var(--st-muted)" }}>
            {missing ?? (edit ? "The derived table recomputes with the new settings." : "Creates a new table, linked to its source and kept up to date.")}
          </span>
          <button className="btn" onClick={close}>
            Cancel
          </button>
          <button className="btn primary" disabled={busy || !!missing} onClick={go}>
            {edit ? "Apply" : "Create table"}
          </button>
        </>
      }
    >
      {body}
    </Dialog>
  );
}

// ---- formula column ------------------------------------------------------------------------------

export function FormulaDialog({ cardId, col }: { cardId: string; col?: string }) {
  const meta = getCard(cardId) as TableMeta;
  const existing = col ? meta.columns.find((c) => c.id === col) : undefined;
  // a new column's unsent name and formula are remembered per card until it is added
  const draft = { card: cardId, fresh: !!existing };
  const [name, setName] = useRemembered("formula.name", existing?.name ?? "", draft);
  const [text, setText] = useRemembered("formula.text", existing?.formula ?? "=", draft);
  const [ok, setOk] = useState(false);
  const go = async () => {
    const r = existing
      ? await cmd("edit_formula_column", { card: cardId, col, text, name: name !== existing.name ? name : null })
      : await cmd("add_formula_column", { card: cardId, name, text });
    if (r) {
      if (!existing) {
        forget("formula.name", cardId);
        forget("formula.text", cardId);
      }
      close();
    }
  };
  return (
    <Dialog
      wide
      title={existing ? `Edit formula · ${existing.name}` : `New formula column · ${meta.name}`}
      foot={
        <>
          <button className="btn" onClick={close}>
            Cancel
          </button>
          <button className="btn primary" disabled={!name.trim() || !ok} onClick={go}>
            {existing ? "Save" : "Add column"}
          </button>
        </>
      }
    >
      <div className="field">
        <label>Column name</label>
        <input className="input" autoFocus={!existing} value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. km per litre" />
      </div>
      <div className="field">
        <label>Formula</label>
        <FormulaInput value={text} onChange={setText} card={cardId} col={col} autoFocus={!!existing} onSubmit={() => ok && name.trim() && go()} onCancel={close} onCheck={setOk} />
      </div>
      <div className="muted small" style={{ lineHeight: 1.6 }}>
        Columns in <span className="tk-column mono">[brackets]</span>, other tables and calc values by name{" "}
        <span className="tk-board mono">{"{in braces}"}</span> when they have spaces, functions in <span className="tk-func mono">UPPERCASE</span>, keywords{" "}
        <span className="tk-keyword mono">and or not in</span>. Example: <span className="mono">=IF([mpg] &gt; MEAN([mpg]), "above", "below")</span>
      </div>
    </Dialog>
  );
}

// ---- row filter ----------------------------------------------------------------------------------

export function RowFilterDialog({ cardId }: { cardId: string }) {
  const meta = useStore((s) => s.board.cards.find((c) => c.id === cardId)) as TableMeta | undefined;
  const current = meta?.view.rows;
  // an unapplied formula is remembered per card; an existing filter opens as it is
  const [text, setText] = useRemembered("rowfilter.text", current?.text ?? "=", { card: cardId, fresh: !!current });
  const [ok, setOk] = useState(false);
  if (!meta) return null;
  const empty = !text.trim().replace(/^=/, "").trim();
  const apply = async (t: string | null) => {
    const r = await cmd("row_filter", { card: cardId, text: t });
    if (r) {
      forget("rowfilter.text", cardId);
      close();
    }
  };
  return (
    <Dialog
      wide
      title={
        <>
          Filter rows <span className="muted">· {meta.name}</span>
        </>
      }
      foot={
        <>
          {current && (
            <button className="btn" style={{ marginRight: "auto" }} onClick={() => apply(null)}>
              Remove row filter
            </button>
          )}
          <button className="btn" onClick={close}>
            Cancel
          </button>
          <button className="btn primary" disabled={empty || !ok} onClick={() => apply(text)}>
            Apply
          </button>
        </>
      }
    >
      {current?.error && <div className="notice err">This row filter has an error and hides nothing: {current.error}</div>}
      <div className="field">
        <label>Show the rows where this is true</label>
        <FormulaInput value={text} onChange={setText} card={cardId} autoFocus onSubmit={() => ok && !empty && apply(text)} onCancel={close} onCheck={setOk} />
      </div>
      <div className="muted small" style={{ lineHeight: 1.6 }}>
        Combine conditions with <span className="tk-keyword mono">and</span> / <span className="tk-keyword mono">or</span>; aggregates use the whole column. Example:{" "}
        <span className="mono">=[mpg] &gt; MEAN([mpg]) or [origin] = "japan"</span>. Column filters still apply: a row is shown only when it passes them all.
      </div>
    </Dialog>
  );
}

// ---- conditional format -----------------------------------------------------------------------

const RULES = [
  ["scale", "Colour scale"],
  ["bars", "Data bars"],
  ["threshold", "Highlight cells"],
  ["topn", "Top / bottom"],
  ["duplicates", "Duplicates"],
  ["formula", "Formula"],
] as const;

export function FormatDialog({ cardId, col }: { cardId: string; col?: string }) {
  const meta = getCard(cardId) as TableMeta;
  // options per dialog; the column, value and formula per card (opened from a column: that column)
  const [kind, setKind] = useRemembered<string>("format.kind", "scale");
  const [target, setTarget] = useRemembered<string | null>(
    "format.col",
    col ?? meta.columns.find((c) => c.kind === "float" || c.kind === "int")?.id ?? meta.columns[0].id,
    { card: cardId, fresh: !!col, clean: keepCol(meta) },
  );
  const [color, setColor] = useRemembered("format.color", "#ff9a3d");
  const [op, setOp] = useRemembered("format.op", ">");
  const [value, setValue] = useRemembered("format.value", "", { card: cardId });
  const [n, setN] = useRemembered("format.n", 10);
  const [bottom, setBottom] = useRemembered("format.bottom", false);
  const [text, setText] = useRemembered("format.text", "=", { card: cardId });
  const [unique, setUnique] = useRemembered("format.unique", false);
  const [scale, setScale] = useRemembered("format.scale", ["#f8696b", "#ffeb84", "#63be7b"]);
  const formatMissing =
    kind === "formula" ? (text.trim().replace(/^=/, "").trim() ? null : "Write a condition, for example =[x] > 5.")
    : kind === "threshold" ? (value.trim() === "" ? "Enter a value to compare with." : null)
    : null;
  const go = async () => {
    const num = parseNumber(value);
    const rule: Record<string, unknown> = { kind, col: kind === "formula" && !target ? null : target, color };
    if (kind === "scale") rule.colors = scale;
    if (kind === "threshold") Object.assign(rule, { op, value: num !== null && op !== "contains" ? num : value });
    if (kind === "topn") Object.assign(rule, { n, bottom });
    if (kind === "duplicates") rule.unique = unique;
    if (kind === "formula") rule.text = text;
    const r = await cmd("add_conditional_format", { card: cardId, rule });
    if (r) close();
  };
  return (
    <Dialog
      wide
      title={`Conditional format · ${meta.name}`}
      foot={
        <>
          {formatMissing && (
            <span className="small" style={{ marginRight: "auto", color: "var(--st-orange)" }}>
              {formatMissing}
            </span>
          )}
          <button className="btn" onClick={close}>
            Cancel
          </button>
          <button className="btn primary" disabled={!!formatMissing} onClick={go}>
            Add rule
          </button>
        </>
      }
    >
      <div className="field">
        <div className="tabs">
          {RULES.map(([k, l]) => (
            <button key={k} className={kind === k ? "on" : ""} onClick={() => setKind(k)}>
              {l}
            </button>
          ))}
        </div>
      </div>
      <div className="grid2">
        <div className="field">
          <label>{kind === "formula" || kind === "duplicates" ? "Column (— = whole row)" : "Column"}</label>
          <ColSelect meta={meta} value={target} onChange={setTarget} allowNone={kind === "formula" || kind === "duplicates"} />
        </div>
        {kind !== "scale" && (
          <div className="field">
            <label>Colour</label>
            <input className="input" type="color" value={color} onChange={(e) => setColor(e.target.value)} style={{ padding: 2 }} />
          </div>
        )}
        {kind === "scale" && (
          <div className="field">
            <label>Low · middle · high</label>
            <div style={{ display: "flex", gap: 6 }}>
              {scale.map((c, i) => (
                <input key={i} className="input" type="color" value={c} onChange={(e) => setScale(scale.map((x, j) => (j === i ? e.target.value : x)))} style={{ padding: 2 }} />
              ))}
            </div>
          </div>
        )}
      </div>
      {kind === "threshold" && (
        <div className="grid2">
          <div className="field">
            <label>Condition</label>
            <select className="input" value={op} onChange={(e) => setOp(e.target.value)}>
              {[">", ">=", "<", "<=", "=", "<>", "contains"].map((o) => (
                <option key={o}>{o}</option>
              ))}
            </select>
          </div>
          <div className="field">
            <label>Value</label>
            <input className="input" value={value} onChange={(e) => setValue(e.target.value)} />
          </div>
        </div>
      )}
      {kind === "topn" && (
        <div className="grid2">
          <div className="field">
            <label>How many</label>
            <NumberField value={n} min={1} integer onChange={setN} />
          </div>
          <div className="field">
            <label>Which end</label>
            <div className="tabs">
              <button className={!bottom ? "on" : ""} onClick={() => setBottom(false)}>
                top
              </button>
              <button className={bottom ? "on" : ""} onClick={() => setBottom(true)}>
                bottom
              </button>
            </div>
          </div>
        </div>
      )}
      {kind === "duplicates" && (
        <div className="field" style={{ maxWidth: 260 }}>
          <div className="tabs">
            <button className={!unique ? "on" : ""} onClick={() => setUnique(false)}>
              duplicates
            </button>
            <button className={unique ? "on" : ""} onClick={() => setUnique(true)}>
              unique values
            </button>
          </div>
        </div>
      )}
      {kind === "formula" && (
        <div className="field">
          <label>Highlight where this is true</label>
          <FormulaInput value={text} onChange={setText} card={cardId} onCancel={close} />
        </div>
      )}
    </Dialog>
  );
}

// ---- bins for group-by and pivot keys ---------------------------------------------------------------

type BinSpec = { width?: number; count?: number; period?: string };

function pickBins(bins: Record<string, BinSpec | null>, keys: string[]) {
  const out: Record<string, BinSpec> = {};
  for (const k of keys) if (bins[k]) out[k] = bins[k]!;
  return out;
}

/** For each number or date key: every value, ranges, or periods. */
function BinPick({ meta, keys, bins, setBins }: { meta: TableMeta; keys: string[]; bins: Record<string, BinSpec | null>; setBins: (b: Record<string, BinSpec | null>) => void }) {
  const binnable = keys.map((k) => meta.columns.find((c) => c.id === k)).filter((c) => c && ["int", "float", "date"].includes(c.kind)) as TableMeta["columns"];
  if (!binnable.length) return null;
  const set = (id: string, b: BinSpec | null) => setBins({ ...bins, [id]: b });
  return (
    <div className="field">
      <label>Group numbers in ranges, dates in periods</label>
      {binnable.map((c) => {
        const b = bins[c.id] ?? null;
        const mode = !b ? "each" : b.period ? b.period : b.width ? "width" : "count";
        return (
          <div key={c.id} style={{ display: "grid", gridTemplateColumns: "1fr 1fr 110px", gap: 6, marginBottom: 6, alignItems: "center" }}>
            <span className="tk-column mono small">[{c.name}]</span>
            <select
              className="input"
              value={mode}
              onChange={(e) => {
                const v = e.target.value;
                set(c.id, v === "each" ? null : v === "width" ? { width: b?.width ?? 10 } : v === "count" ? { count: b?.count ?? 10 } : { period: v });
              }}
            >
              <option value="each">each value</option>
              {c.kind !== "date" ? (
                <>
                  <option value="width">ranges of a width</option>
                  <option value="count">about N equal ranges</option>
                </>
              ) : (
                ["day", "week", "month", "quarter", "year"].map((p) => (
                  <option key={p} value={p}>
                    by {p}
                  </option>
                ))
              )}
            </select>
            {mode === "width" && (
              <NumberField value={b!.width ?? 1} min={1e-9} title="Range width" onChange={(v) => set(c.id, { width: v })} />
            )}
            {mode === "count" && (
              <NumberField value={b!.count ?? 10} min={1} max={200} integer title="About how many ranges" onChange={(v) => set(c.id, { count: v })} />
            )}
          </div>
        );
      })}
    </div>
  );
}

// ---- filter popover ------------------------------------------------------------------------------

export function FilterPopover({ cardId, col, x, y }: { cardId: string; col: string; x: number; y: number }) {
  const meta = getCard(cardId) as TableMeta;
  const cm = meta.columns.find((c) => c.id === col)!;
  const current = meta.view.filters[col];
  const [data, setData] = useState<any>(null);
  const numeric = cm.kind === "int" || cm.kind === "float";
  const [tab, setTabState] = useState<string>(() => {
    if (current) return current.kind === "null" || current.kind === "notnull" ? "values" : current.kind;
    const last = recall<string>("filter.tab");
    return last && (last !== "range" || numeric) ? last : numeric ? "range" : "values";
  });
  const setTab = (t: string) => {
    setTabState(t);
    remember("filter.tab", t);
  };
  const [regex, setRegex] = useRemembered("filter.regex", current?.kind === "text" ? !!current.regex : false, { fresh: current?.kind === "text" });
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [q, setQ] = useState(current?.q ?? "");
  const [search, setSearch] = useState("");
  const [lo, setLo] = useState<string>(current?.min != null ? String(current.min) : "");
  const [hi, setHi] = useState<string>(current?.max != null ? String(current.max) : "");
  const loBad = lo.trim() !== "" && parseNumber(lo) === null;
  const hiBad = hi.trim() !== "" && parseNumber(hi) === null;
  useEffect(() => {
    kernel.call("unique_values", { card: cardId, col }).then((d) => {
      setData(d);
      const all = new Set<string>(d.values.map((v: any) => JSON.stringify(v.value)));
      if (current?.kind === "values") setChecked(new Set(current.values!.map((v) => JSON.stringify(v))));
      else setChecked(all);
    });
  }, []);
  const apply = async (spec: FilterSpec | null) => {
    await cmd("filter", { card: cardId, col, spec });
    close();
  };
  const left = Math.min(x, window.innerWidth - 300);
  const top = Math.min(y, window.innerHeight - 420);
  const vals = (data?.values ?? []).filter((v: any) => !search || String(v.label ?? "(empty)").toLowerCase().includes(search.toLowerCase()));
  return (
    <div className="scrim" style={{ background: "transparent", display: "block" }} onMouseDown={(e) => e.target === e.currentTarget && close()}>
      <div className="popover" style={{ left, top }} onKeyDown={(e) => e.stopPropagation()}>
        <div style={{ fontWeight: 600, marginBottom: 8 }}>
          Filter <span className="tk-column">{cm.name}</span>
        </div>
        <div className="tabs">
          {["values", ...(numeric ? ["range"] : []), "text"].map((t) => (
            <button key={t} className={tab === t ? "on" : ""} onClick={() => setTab(t)}>
              {t}
            </button>
          ))}
        </div>
        {tab === "values" && (
          <>
            <input className="input" style={{ marginTop: 8 }} placeholder="Search values" value={search} onChange={(e) => setSearch(e.target.value)} />
            <div className="vals">
              {!data && <div className="muted">Loading…</div>}
              {vals.map((v: any) => {
                const k = JSON.stringify(v.value);
                return (
                  <label key={k}>
                    <input
                      type="checkbox"
                      checked={checked.has(k)}
                      onChange={() => {
                        const s = new Set(checked);
                        if (s.has(k)) s.delete(k);
                        else s.add(k);
                        setChecked(s);
                      }}
                    />
                    <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{v.label ?? <i className="muted">(empty)</i>}</span>
                    <span className="c">{v.count.toLocaleString()}</span>
                  </label>
                );
              })}
              {data && data.total > data.values.length && <div className="muted small">Showing {data.values.length} of {data.total} values.</div>}
            </div>
            <div style={{ display: "flex", gap: 6, marginBottom: 8 }}>
              <button className="btn outline" onClick={() => setChecked(new Set(data.values.map((v: any) => JSON.stringify(v.value))))}>
                All
              </button>
              <button className="btn outline" onClick={() => setChecked(new Set())}>
                None
              </button>
            </div>
          </>
        )}
        {tab === "range" && (
          <div className="grid2" style={{ marginTop: 8, marginBottom: 8 }}>
            <div className="field">
              <label>At least {data?.min !== undefined && <span className="muted">(min {data.min})</span>}</label>
              <input className="input num" inputMode="decimal" value={lo} aria-invalid={loBad || undefined} onChange={(e) => setLo(e.target.value)} />
              {loBad && <span className="field-error">Not a number. Type digits, like 2,5 or 2.5.</span>}
            </div>
            <div className="field">
              <label>At most {data?.max !== undefined && <span className="muted">(max {data.max})</span>}</label>
              <input className="input num" inputMode="decimal" value={hi} aria-invalid={hiBad || undefined} onChange={(e) => setHi(e.target.value)} />
              {hiBad && <span className="field-error">Not a number. Type digits, like 2,5 or 2.5.</span>}
            </div>
          </div>
        )}
        {tab === "text" && (
          <div className="field" style={{ marginTop: 8 }}>
            <label>{regex ? "Matches the regular expression (case-insensitive)" : "Contains (case-insensitive)"}</label>
            <input className="input" autoFocus value={q} onChange={(e) => setQ(e.target.value)} />
            <label className="small" style={{ display: "flex", gap: 6, alignItems: "center", marginTop: 6 }}>
              <input type="checkbox" checked={regex} onChange={(e) => setRegex(e.target.checked)} /> Regular expression
            </label>
          </div>
        )}
        <div style={{ display: "flex", gap: 6, justifyContent: "flex-end" }}>
          <button className="btn" onClick={() => apply(null)} disabled={!current} title={current ? undefined : "No filter on this column yet"}>
            Clear filter
          </button>
          <button
            className="btn primary"
            disabled={tab === "range" && (loBad || hiBad)}
            title={tab === "range" && (loBad || hiBad) ? "Fix the number above first" : undefined}
            onClick={() => {
              if (tab === "values") {
                const all = data.values.length === checked.size && data.total === data.values.length;
                apply(all ? null : { kind: "values", values: [...checked].map((k) => JSON.parse(k)) });
              } else if (tab === "range") apply({ kind: "range", min: parseNumber(lo), max: parseNumber(hi) });
              else apply(q ? { kind: "text", q, regex } : null);
            }}
          >
            Apply filter
          </button>
        </div>
      </div>
    </div>
  );
}

export function ScriptDialog({ text }: { text: string }) {
  return (
    <Dialog
      wide
      title="Board as a pandas script"
      foot={
        <>
          <button
            className="btn"
            onClick={() => {
              navigator.clipboard.writeText(text);
              toast("ok", "Copied");
            }}
          >
            Copy
          </button>
          <button
            className="btn primary"
            onClick={() => {
              close();
              saveScript();
            }}
          >
            Save as .py…
          </button>
        </>
      }
    >
      <pre className="code-block mono" style={{ maxHeight: "60vh" }}>
        {text}
      </pre>
    </Dialog>
  );
}

export function ConfirmDialog({ title, body, ok, onOk }: { title: string; body: string; ok: string; onOk: () => void }) {
  return (
    <Dialog
      title={title}
      foot={
        <>
          <button className="btn" onClick={close}>
            Cancel
          </button>
          <button
            className="btn primary"
            autoFocus
            onClick={() => {
              onOk();
              close();
            }}
          >
            {ok}
          </button>
        </>
      }
    >
      {body}
    </Dialog>
  );
}

/** Unsaved boards of a run that ended badly. Closing it decides nothing: the copies stay. */
function RecoverDialog({ boards, onChoose }: { boards: RecoveredBoard[]; onChoose: (c: "restore" | "discard") => void }) {
  const choose = (c: "restore" | "discard") => {
    onChoose(c);
    close();
  };
  const many = boards.length > 1;
  return (
    <Dialog
      title={many ? "Restore unsaved boards?" : "Restore the unsaved board?"}
      foot={
        <>
          <button className="btn danger" style={{ marginRight: "auto" }} onClick={() => choose("discard")}>
            Discard…
          </button>
          <button className="btn" onClick={close}>
            Decide later
          </button>
          <button className="btn primary" autoFocus onClick={() => choose("restore")}>
            {many ? `Restore ${boards.length} boards` : "Restore board"}
          </button>
        </>
      }
    >
      <p style={{ margin: "0 0 12px" }}>SpreadTables closed before {many ? "these boards were" : "this board was"} saved. Changes from the last few seconds may be missing.</p>
      <ul className="recover-list">
        {boards.map((b, i) => (
          <li key={i}>
            <b>{b.name}</b>
            <span className="muted">
              {b.cards === null ? "This copy is damaged and cannot be opened." : `${b.cards} card${b.cards === 1 ? "" : "s"}, kept ${new Date(b.time!).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}`}
            </span>
            {b.path && <span className="muted">{b.path}</span>}
            {b.newer && <span>The file was saved again after this copy, so the copy opens as an untitled board.</span>}
          </li>
        ))}
      </ul>
    </Dialog>
  );
}

export function PromptDialog({ title, label, value, ok, onOk }: { title: string; label: string; value: string; ok: string; onOk: (v: string) => void }) {
  const [v, setV] = useState(value);
  const go = () => {
    if (!v.trim()) return;
    close();
    onOk(v);
  };
  return (
    <Dialog
      title={title}
      foot={
        <>
          <button className="btn" onClick={close}>
            Cancel
          </button>
          <button className="btn primary" onClick={go}>
            {ok}
          </button>
        </>
      }
    >
      <div className="field">
        <label>{label}</label>
        <input className="input" autoFocus value={v} onChange={(e) => setV(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); go(); } }} onFocus={(e) => e.target.select()} />
      </div>
    </Dialog>
  );
}

export function ConsoleDialog() {
  const [code, setCode] = useRemembered("console.code", "");
  const [log, setLog] = useRemembered<{ kind: string; text: string }[]>("console.log", []);
  const names = useMemo(() => tables().map((t) => t.name), []);
  const run = async () => {
    if (!code.trim()) return;
    const c = code;
    setCode("");
    setLog((l) => [...l, { kind: "in", text: ">>> " + c }]);
    const r = await call("run_code", { code: c });
    if (!r) return;
    setLog((l) => [
      ...l,
      ...(r.stdout ? [{ kind: "out", text: r.stdout }] : []),
      ...(r.value ? [{ kind: "out", text: r.value }] : []),
      ...(r.error ? [{ kind: "err", text: r.error }] : []),
    ]);
  };
  return (
    <Dialog wide title="Python console (the board's IPython kernel)">
      <div className="muted small" style={{ marginBottom: 8 }}>
        Tables are variables named after their cards (snake_case): {names.join(", ") || "none yet"}. Changes made here do not flow back to the board.
      </div>
      <div className="console-out mono">
        {log.map((l, i) => (
          <div key={i} className={l.kind}>
            {l.text}
          </div>
        ))}
      </div>
      <textarea
        className="input mono"
        style={{ marginTop: 8, height: 64 }}
        value={code}
        autoFocus
        placeholder="mpg.describe()   (Enter runs, Shift+Enter for a new line)"
        onChange={(e) => setCode(e.target.value)}
        onKeyDown={(e) => {
          e.stopPropagation();
          if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            run();
          }
        }}
      />
    </Dialog>
  );
}

function Slider({ label, value, min, max, step, unit, onChange, hint }: { label: string; value: number; min: number; max: number; step: number; unit?: string; onChange: (v: number) => void; hint?: string }) {
  return (
    <div className="pref-row">
      <div>
        <div>{label}</div>
        {hint && <div className="muted small">{hint}</div>}
      </div>
      <div className="pref-ctl">
        <input type="range" min={min} max={max} step={step} value={value} onChange={(e) => onChange(Number(e.target.value))} />
        <span className="num pref-val">
          {value}
          {unit}
        </span>
      </div>
    </div>
  );
}

function Toggle({ label, value, onChange, hint }: { label: string; value: boolean; onChange: (v: boolean) => void; hint?: string }) {
  return (
    <label className="pref-row" style={{ cursor: "pointer" }}>
      <div>
        <div>{label}</div>
        {hint && <div className="muted small">{hint}</div>}
      </div>
      <div className="pref-ctl">
        <input type="checkbox" checked={value} onChange={(e) => onChange(e.target.checked)} />
      </div>
    </label>
  );
}

export function PrefsDialog() {
  const p = usePrefs();
  const theme = useStore((s) => s.theme);
  return (
    <Dialog
      title="Preferences"
      foot={
        <>
          <button className="btn" style={{ marginRight: "auto" }} onClick={() => p.reset()}>
            Restore defaults
          </button>
          <button className="btn primary" onClick={close}>
            Done
          </button>
        </>
      }
    >
      <div className="pref-sec">Appearance</div>
      <div className="pref-row">
        <div>Theme</div>
        <div className="pref-ctl">
          <div className="tabs" style={{ width: 180 }}>
            {(["dark", "light"] as const).map((t) => (
              <button key={t} className={theme === t ? "on" : ""} onClick={() => setTheme(t)}>
                {t}
              </button>
            ))}
          </div>
        </div>
      </div>
      <div className="pref-row">
        <div>
          <div>Interface size</div>
          <div className="muted small">Text and layout of the whole app, tables included.</div>
        </div>
        <div className="pref-ctl">
          <div className="tabs">
            {UI_SCALES.map((s) => (
              <button key={s} className={p.uiScale === s ? "on" : ""} onClick={() => p.setPref("uiScale", s)}>
                {Math.round(s * 100)}%
              </button>
            ))}
          </div>
        </div>
      </div>
      <div className="pref-sec">Tables</div>
      <Slider label="Significant digits" hint="How decimals are shown; the data keeps full precision." value={p.digits} min={3} max={12} step={1} onChange={(v) => p.setPref("digits", v)} />
      <Toggle label="Column statistics on new tables" hint="Histograms and counts in the headers." value={p.statsByDefault} onChange={(v) => p.setPref("statsByDefault", v)} />
      <div className="pref-sec">Board</div>
      <Toggle label="Show the minimap" value={p.minimap} onChange={(v) => p.setPref("minimap", v)} />
      <Toggle label="Snap cards to the grid" hint="When moving or resizing cards." value={p.snapToGrid} onChange={(v) => p.setPref("snapToGrid", v)} />
      <Slider label="Zoom speed" hint="Ctrl + wheel or pinch zooms the board only." value={p.zoomSpeed} min={0.5} max={2} step={0.1} unit="×" onChange={(v) => p.setPref("zoomSpeed", v)} />
    </Dialog>
  );
}

export function Dialogs() {
  const d = useStore((s) => s.dialog);
  if (!d) return null;
  switch (d.kind) {
    case "import":
      return <ImportDialog key={d.path} path={d.path} into={d.into} />;
    case "reshape":
      return <ReshapeDialog op={d.op} cardId={d.card} edit={d.edit} />;
    case "formula":
      return <FormulaDialog cardId={d.card} col={d.col} />;
    case "format":
      return <FormatDialog cardId={d.card} col={d.col} />;
    case "filter":
      return <FilterPopover cardId={d.card} col={d.col} x={d.x} y={d.y} />;
    case "sort":
      return <SortPopover cardId={d.card} cols={d.cols} x={d.x} y={d.y} />;
    case "rowfilter":
      return <RowFilterDialog cardId={d.card} />;
    case "files":
      return <FileBrowser d={d} />;
    case "script":
      return <ScriptDialog text={d.text} />;
    case "confirm":
      return <ConfirmDialog {...d} />;
    case "recover":
      return <RecoverDialog {...d} />;
    case "prompt":
      return <PromptDialog {...d} />;
    case "console":
      return <ConsoleDialog />;
    case "prefs":
      return <PrefsDialog />;
    case "newtable":
      return <NewTableDialog calc={!!d.calc} />;
    case "copycalc":
      return <CopyCalcDialog card={d.card} />;
    case "clean":
      return <CleanDialog card={d.card} col={d.col} tab={d.tab} />;
    case "pca":
      return <PcaDialog card={d.card} edit={d.edit} />;
    case "fit":
      return <FitDialog card={d.card} col={d.col} />;
    case "simulation":
      return <SimulationDialog card={d.card} driver={d.driver} />;
    case "sample":
      return <SampleDialog card={d.card} source={d.source} />;
    case "neardup":
      return <NearDuplicatesDialog card={d.card} />;
    case "validation":
      return <ValidationDialog card={d.card} cols={d.cols} />;
    case "fnhelp":
      return <FunctionHelpDialog focus={d.focus} back={d.back} />;
    case "functions":
      return <FunctionsDialog initial={d.fn ?? null} />;
    case "solver":
      return <SolverDialog objective={d.objective} solver={d.solver} />;
    default:
      return null;
  }
}
