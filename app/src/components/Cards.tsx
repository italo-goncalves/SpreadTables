import { Handle, NodeResizer, Position, useViewportStore as useFlowStore } from "@xyflow/react";
import { memo, ReactNode, useEffect, useRef, useState } from "react";
import embed, { Result } from "vega-embed";
import { deleteCard, exportTables, newPlot, openSolver, reloadTable, reshape, summaryStats } from "../actions";
import { FormulaInput } from "../formula/FormulaInput";
import { kernel } from "../kernel/client";
import { usePrefs } from "../prefs";
import { card as getCard, cmd, MenuItem, statsOn, toggleStats, trackBusy, useBusy, useStore } from "../store";
import type { CalcMeta, CardMeta, PlotMeta, TableMeta } from "../types";
import { ErrorBoundary } from "./ErrorBoundary";
import { I } from "./icons";
import { nearestLevel } from "../zoom";
import { snapBox } from "../grid";
import { buildSpec } from "./plotspec";
import { FindBar, openFind } from "./FindBar";
import { FormatBar } from "./FormatBar";
import { runSimulation, stopRuns } from "../dialogs/Simulation";
import { TableGrid } from "./TableGrid";

function Title({ c }: { c: CardMeta }) {
  const [edit, setEditState] = useState(false);
  const [v, setV] = useState(c.name);
  const ended = useRef(false);
  useEffect(() => setV(c.name), [c.name]);
  const setEdit = (on: boolean) => {
    ended.current = !on;
    setEditState(on);
  };
  const finish = (keep: boolean) => {
    if (ended.current) return; // Enter, then the blur as the box goes away
    setEdit(false);
    if (keep && v !== c.name) cmd("rename_card", { card: c.id, name: v });
    if (!keep) setV(c.name);
  };
  if (edit)
    return (
      <div className="card-title nodrag">
        <input
          autoFocus
          value={v}
          onChange={(e) => setV(e.target.value)}
          // clicking elsewhere keeps the new name (Escape discards it); switching windows does not end the edit
          onBlur={() => document.hasFocus() && finish(true)}
          onKeyDown={(e) => {
            e.stopPropagation();
            if (e.key === "Enter") finish(true);
            if (e.key === "Escape") finish(false);
          }}
        />
      </div>
    );
  return (
    <div className="card-title" title={`${c.name} — double-click to rename`} onDoubleClick={() => setEdit(true)}>
      {c.name}
    </div>
  );
}

export function Shell({ c, cls, sub, chips, tools, bar, children, menu }: { c: CardMeta; cls: string; sub?: ReactNode; chips?: ReactNode; tools?: ReactNode; bar?: ReactNode; children: ReactNode; menu: () => MenuItem[] }) {
  const selected = useStore((s) => s.selected === c.id || s.group.includes(c.id));
  const lineage = useStore((s) => {
    if (!s.selected || s.selected === c.id) return false;
    return s.board.edges.some((e) => (e.from === s.selected && e.to === c.id) || (e.to === s.selected && e.from === c.id));
  });
  const progress = useStore((s) => s.progress[c.id]);
  const busy = useBusy(c.id);
  return (
    <>
      <NodeResizer
        isVisible
        minWidth={240}
        minHeight={140}
        color="transparent"
        handleClassName="st-resize-handle"
        lineClassName="st-resize-line"
        onResizeEnd={(_, p) => {
          // with snapping on, the card's edges (not only its size) end on grid lines
          const b = usePrefs.getState().snapToGrid ? snapBox({ x: p.x, y: p.y, w: p.width, h: p.height }, 240, 140) : { x: p.x, y: p.y, w: p.width, h: p.height };
          cmd("arrange_size", { card: c.id, x: Math.round(b.x), y: Math.round(b.y), w: Math.round(b.w), h: Math.round(b.h) });
        }}
      />
      <div className="card-grip" aria-hidden />
    <div className={`card ${cls}${selected ? " selected" : ""}${lineage ? " lineage" : ""}`} onMouseDown={() => useStore.getState().selected !== c.id && useStore.setState({ selected: c.id })}>
      <Handle type="target" position={Position.Left} />
      <Handle type="source" position={Position.Right} />
      {(c.dirty || progress) && <div className="shimmer" />}
      {progress && <div className="progress-label">{progress}</div>}
      {busy && !progress && <div className="busy-spinner" role="status" aria-label="Updating" title="Updating…" />}
      <div className="card-head">
        <Title c={c} />
        {sub && <span className="card-sub">{sub}</span>}
        {chips}
        <div className="card-tools nodrag">
          {tools}
          <button
            className="btn icon"
            title="More"
            onClick={(e) => {
              const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
              useStore.setState({ menu: { x: r.right - 200, y: r.bottom + 4, items: menu() } });
            }}
          >
            <I.more />
          </button>
        </div>
      </div>
      {bar}
      <div className="card-body">
        <ErrorBoundary label="card" compact resetKey={c.version}>
          {children}
        </ErrorBoundary>
      </div>
    </div>
    </>
  );
}

function Chip({ cls, children, title, onClick }: { cls: string; children: ReactNode; title?: string; onClick?: () => void }) {
  return (
    <button className={`chip ${cls} nodrag`} title={title} onClick={onClick}>
      {children}
    </button>
  );
}

export function tableMenu(c: TableMeta): MenuItem[] {
  const st = useStore.getState();
  return [
    { label: "Pivot…", onClick: () => reshape("pivot", c.id) },
    { label: "Melt to long form…", onClick: () => reshape("melt", c.id) },
    { label: "Group by…", onClick: () => reshape("group_by", c.id) },
    { label: "Join with…", onClick: () => reshape("join", c.id) },
    { label: "Stack with…", onClick: () => reshape("concat", c.id) },
    { label: "Transpose…", onClick: () => reshape("transpose", c.id) },
    { label: "Remove duplicates…", onClick: () => reshape("dedupe", c.id) },
    { label: "Remove near-duplicate rows…", onClick: () => useStore.setState({ dialog: { kind: "neardup", card: c.id } }) },
    { label: "Bootstrap resample…", onClick: () => useStore.setState({ dialog: { kind: "sample", source: c.id } }) },
    { label: "Fit distributions…", onClick: () => useStore.setState({ dialog: { kind: "fit", card: c.id } }) },
    { label: "Simulation over these rows…", onClick: () => useStore.setState({ dialog: { kind: "simulation", driver: c.id } }) },
    ...(c.simulation
      ? ([
          { label: "Run simulation", onClick: () => runSimulation(c.id) },
          { label: "Edit simulation…", onClick: () => useStore.setState({ dialog: { kind: "simulation", card: c.id } }) },
        ] as MenuItem[])
      : []),
    ...(c.sample
      ? ([
          { label: "Redraw", hint: "new seed", onClick: () => cmd("redraw", { card: c.id }) },
          { label: "Edit Sample table…", onClick: () => useStore.setState({ dialog: { kind: "sample", card: c.id } }) },
        ] as MenuItem[])
      : []),
    ...(c.columns.some((x) => x.rule)
      ? ([{ label: "Rows breaking validation rules", onClick: () => cmd("clean_rows", { card: c.id, what: "invalid", keep: "bad" }) }] as MenuItem[])
      : []),
    { label: "Summary statistics", onClick: () => summaryStats(c.id) },
    { label: "Current view as new table", disabled: !c.view.sort.length && !Object.keys(c.view.filters).length && !c.view.rows, onClick: () => cmd("apply_view_as_table", { card: c.id }) },
    { label: c.view.rows ? "Edit row filter…" : "Filter rows…", onClick: () => useStore.setState({ dialog: { kind: "rowfilter", card: c.id } }) },
    { label: "Find…", hint: "Ctrl+F", onClick: () => openFind(c.id) },
    "-",
    { label: "Formula column…", onClick: () => useStore.setState({ dialog: { kind: "formula", card: c.id } }) },
    { label: "Conditional format…", onClick: () => useStore.setState({ dialog: { kind: "format", card: c.id } }) },
    { label: "Plot", onClick: () => newPlot(c.id) },
    { label: statsOn(st.showStats, c.id) ? "Hide column statistics" : "Show column statistics", onClick: () => toggleStats(c.id) },
    "-",
    ...(c.derived
      ? ([
          { label: c.frozen ? "Unfreeze (recompute)" : "Freeze", onClick: () => cmd(c.frozen ? "unfreeze" : "freeze", { card: c.id }) },
          { label: "Detach (make editable)", onClick: () => cmd("detach", { card: c.id }) },
          ...(c.origin.recipe?.op === "clean"
            ? []
            : [{ label: "Edit recipe…", onClick: () => reshape(String(c.origin.recipe?.op), c.origin.recipe!.inputs[0], c.id) }]),
        ] as MenuItem[])
      : ([{ label: "Add rows", onClick: () => cmd("insert_rows", { card: c.id, count: 1 }) }] as MenuItem[])),
    ...(c.origin.file && !c.derived ? ([{ label: "Reload from file", onClick: () => reloadTable(c.id) }] as MenuItem[]) : []),
    ...(c.calc ? [] : ([{ label: "Copy as calc table…", onClick: () => useStore.setState({ dialog: { kind: "copycalc", card: c.id } }) }] as MenuItem[])),
    { label: "Duplicate", onClick: () => cmd("duplicate_card", { card: c.id }) },
    { label: "Export…", onClick: () => exportTables([c.id]) },
    "-",
    { label: "Delete", danger: true, onClick: () => deleteCard(c.id) },
  ];
}

/** A Simulation's state on its card: run it, stop it, or see that its results are out of date. */
function SimChip({ c }: { c: TableMeta }) {
  const running = useStore((s) => !!s.running[c.id]);
  const sim = c.simulation!;
  if (running)
    return (
      <Chip cls="flow" title="Stop after the current run; the runs done are kept" onClick={stopRuns}>
        ■ stop
      </Chip>
    );
  return (
    <Chip
      cls={sim.stale || !sim.last ? "flow" : "muted"}
      title={!sim.last ? "Not run yet" : sim.stale ? "The board changed since the last run" : `${sim.last.runs} runs, ${sim.last.when}`}
      onClick={() => runSimulation(c.id)}
    >
      ▶ {!sim.last ? "run" : sim.stale ? "out of date: run" : sim.last.partial ? `partial (${sim.last.runs}/${sim.last.of}): run` : "run again"}
    </Chip>
  );
}

export const TableNode = memo(({ data }: { data: { id: string } }) => {
  const c = useStore((s) => s.board.cards.find((x) => x.id === data.id)) as TableMeta | undefined;
  usePrefs((p) => p.statsByDefault);
  const stats = useStore((s) => statsOn(s.showStats, data.id));
  if (!c || c.kind !== "table") return null; // the id can name another kind of card right after a board opens
  const nf = Object.keys(c.view.filters).length;
  const src = c.derived ? c.origin.recipe?.inputs.map((i) => getCard(i)?.name).filter(Boolean).join(", ") : null;
  const rows = c.nview !== c.nrows ? `${c.nview.toLocaleString()} of ${c.nrows.toLocaleString()}` : c.nrows.toLocaleString();
  return (
    <Shell
      c={c}
      cls={`table${c.derived ? " derived" : ""}`}
      sub={`${rows} × ${c.columns.length}`}
      menu={() => tableMenu(c)}
      bar={!c.error && <FormatBar t={c} />}
      chips={
        <>
          {c.derived && (
            <Chip cls="flow" title={`Derived from ${src}. Click to select the source.`} onClick={() => useStore.setState({ selected: c.origin.recipe?.inputs[0] })}>
              {String(c.origin.recipe?.op).replace("_", " ")} ← {src}
            </Chip>
          )}
          {c.frozen && <Chip cls="muted">frozen</Chip>}
          {c.simulation && <SimChip c={c} />}
          {c.sample && (
            <Chip cls="flow" title={`Random draws, seed ${c.sample.seed}. Click to draw again with a new seed.`} onClick={() => cmd("redraw", { card: c.id })}>
              ⟳ redraw
            </Chip>
          )}
          {c.view.linked && (
            <Chip cls="flow" title={`Filtered by a selection in ${c.view.linked.name}. Click to clear it.`} onClick={() => cmd("linked_filter", { plot: c.view.linked!.plot, select: null })}>
              linked: {c.view.linked.name} ×
            </Chip>
          )}
          {c.clean?.some((s) => s.error) && (
            <Chip cls="err" title="A cleaning step no longer applies; see the inspector">
              step warning
            </Chip>
          )}
          {c.calc && (
            <Chip cls="muted" title="A calc table: any cell can have its own formula, and formulas reach cells by row name, as in [value]@Revenue.">
              calc table
            </Chip>
          )}
          {nf > 0 && (
            <Chip cls="flow" title="Clear the column filters" onClick={() => cmd("clear_filter", { card: c.id })}>
              {nf} filter{nf > 1 ? "s" : ""} ×
            </Chip>
          )}
          {c.view.rows && (
            <Chip
              cls={c.view.rows.error ? "err" : "flow"}
              title={c.view.rows.error ? `Row filter error (hides nothing): ${c.view.rows.error}` : `Row filter ${c.view.rows.text}. Click to edit.`}
              onClick={() => useStore.setState({ dialog: { kind: "rowfilter", card: c.id } })}
            >
              <span className="chip-text mono">rows: {c.view.rows.text.replace(/^=\s*/, "")}</span>
              <span
                role="button"
                aria-label="Remove the row filter"
                title="Remove the row filter"
                onClick={(e) => {
                  e.stopPropagation();
                  cmd("row_filter", { card: c.id, text: null });
                }}
              >
                ×
              </span>
            </Chip>
          )}
          {c.error && <Chip cls="err">error</Chip>}
        </>
      }
      tools={
        <>
          <button className={`btn icon${stats ? " flow" : ""}`} title="Column statistics" onClick={() => toggleStats(c.id)}>
            <I.stats />
          </button>
          <button className="btn icon" title="Pivot" onClick={() => reshape("pivot", c.id)}>
            <I.pivot />
          </button>
          <button className="btn icon" title="Plot" onClick={() => newPlot(c.id)}>
            <I.plot />
          </button>
        </>
      }
    >
      {c.error ? <div className="card-error">{c.error}</div> : c.columns.length ? <TableGrid meta={c} /> : null}
      {!c.error && c.columns.length > 0 && <FindBar cardId={c.id} />}
    </Shell>
  );
});

// ---- plots ---------------------------------------------------------------------------------

export const PlotNode = memo(({ data }: { data: { id: string } }) => {
  const c = useStore((s) => s.board.cards.find((x) => x.id === data.id)) as PlotMeta | undefined;
  const input = useStore((s) => s.board.cards.find((x) => x.id === c?.input)) as TableMeta | undefined;
  const theme = useStore((s) => s.theme);
  const selCol = useStore((s) => s.selectedCol);
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<Result | null>(null);
  const hostCols = useRef<string[]>([]);
  const [note, setNote] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const inputVersion = input?.version;
  const usesSelected = !!(c && selCol && selCol.card === c.input && [c.spec.x, c.spec.color, c.spec.size, ...c.spec.y].includes(selCol.col));

  useEffect(() => {
    if (!c || !host.current) return;
    let cancelled = false;
    trackBusy([c.id], kernel.call("plot_data", { card: c.id }))
      .then(async (d) => {
        if (cancelled || !host.current) return;
        setErr(null);
        const notes = [
          d.sampled ? `sample of ${d.sampled.shown.toLocaleString()} of ${d.sampled.of.toLocaleString()} points` : null,
          d.fields?.log_dropped ? `${d.fields.log_dropped.toLocaleString()} values ≤ 0 left off the log axis` : null,
        ].filter(Boolean);
        setNote(notes.length ? notes.join(" · ") : null);
        const spec = buildSpec(d, c.spec, theme);
        view.current?.finalize();
        const r = await embed(host.current, spec as any, { actions: false, renderer: "canvas", tooltip: { theme: theme } });
        view.current = r;
        if (import.meta.env.DEV) ((window as any).__vega ??= {})[c.id] = r.view;
        // lineage: hovering the plot highlights the columns it uses; hovering one series
        // (mark or legend entry) narrows the highlight to that series' column
        const all = [c.spec.x, ...(c.spec.y || []), c.spec.color, c.spec.size].filter(Boolean) as string[];
        hostCols.current = all;
        // a box dragged over points or lines, or a bar clicked: a Linked filter on the plot's table
        const f = d.fields;
        let timer: ReturnType<typeof setTimeout> | undefined;
        const link = (select: Record<string, unknown> | null) => {
          clearTimeout(timer);
          timer = setTimeout(() => cmd("linked_filter", { plot: c.id, select }), 250);
        };
        if ((spec as any).params?.some((x: any) => x.name === "brush")) {
          r.view.addSignalListener("brush", (_n: string, v: any) => {
            const sel: Record<string, unknown> = {};
            if (v?.x && f.x?.col) sel[f.x.col] = { range: v.x };
            if (v?.y && f.y?.col) sel[f.y.col] = { range: v.y };
            link(Object.keys(sel).length ? sel : null);
          });
        }
        if (d.mark === "bar" || d.binned) {
          r.view.addEventListener("click", (_e: any, item: any) => {
            const dt = item?.datum;
            if (!dt || !f.x?.col) return link(null);
            if (d.binned && dt.x0 !== undefined) return link({ [f.x.col]: { range: [dt.x0, dt.x1] } });
            if (dt.x !== undefined) link({ [f.x.col]: { values: [dt.x] } });
          });
        }
        if ((spec as any).params?.some((x: any) => x.name === "hl")) {
          try {
            r.view.addSignalListener("hl", (_n: string, v: any) => {
              const raw = v?.series ?? v?.vlPoint?.or?.[0]?.series;
              const name = Array.isArray(raw) ? raw[0] : raw;
              const s = d.series.find((x: any) => x.name === name);
              if (c.input) useStore.setState({ highlight: { card: c.input, cols: s ? [s.col, c.spec.x].filter(Boolean) as string[] : all } });
            });
          } catch {
            /* no selection in this spec */
          }
        }
      })
      .catch((e) => !cancelled && setErr(e.message));
    return () => {
      cancelled = true;
    };
  }, [c?.version, c?.id, JSON.stringify(c?.spec), inputVersion, theme, c?.w, c?.h]);

  useEffect(() => () => view.current?.finalize(), []);
  // a new zoom level redraws the canvas at the resolution it is shown at (zoom.ts)
  const zoomLevel = useFlowStore((s) => nearestLevel(s.transform[2]));
  useEffect(() => {
    // Vega sizes its canvas only when the plot's size changes, so build a new renderer
    // (a private method: the canvas is created again at the current pixel ratio)
    const v = view.current?.view as any;
    if (v?._resetRenderer) {
      v._resetRenderer();
      v.runAsync();
    }
  }, [zoomLevel]);
  if (!c || c.kind !== "plot") return null;
  const tools = (
    <button className="btn icon" title="Plot settings" onClick={() => useStore.setState({ selected: c.id })}>
      <I.brush />
    </button>
  );
  return (
    <Shell
      c={c}
      cls={`plot${usesSelected ? " lineage" : ""}`}
      chips={input && <Chip cls="flow" onClick={() => useStore.setState({ selected: input.id })}>{c.spec.mark} ← {input.name}</Chip>}
      tools={tools}
      menu={() => [
        { label: "Plot settings", onClick: () => useStore.setState({ selected: c.id }) },
        { label: "Duplicate", onClick: () => cmd("duplicate_card", { card: c.id }) },
        "-",
        { label: "Delete", danger: true, onClick: () => deleteCard(c.id) },
      ]}
    >
      <div
        className="plot-body nodrag nowheel"
        onMouseEnter={() => c.input && useStore.setState({ highlight: { card: c.input, cols: hostCols.current } })}
        onMouseLeave={() => useStore.setState({ highlight: null })}
      >
        {/* the drawing area stays while an error shows, so the plot can draw again once the error goes (say an undone column delete) */}
        {err && <div className="card-error">{err}</div>}
        <div ref={host} style={{ width: "100%", height: "100%", display: err ? "none" : undefined }} />
      </div>
      {note && <div className="plot-note">{note}</div>}
    </Shell>
  );
});

// ---- calc ------------------------------------------------------------------------------------

function fmtValue(v: unknown) {
  if (v === null || v === undefined) return "—";
  if (typeof v === "number") {
    if (Number.isInteger(v)) return v.toLocaleString();
    const a = Math.abs(v);
    return a >= 1000 ? v.toLocaleString(undefined, { maximumFractionDigits: 2 }) : Number(v.toPrecision(6)).toString();
  }
  if (typeof v === "boolean") return v ? "true" : "false";
  return String(v);
}

function CalcRow({ c, v }: { c: CalcMeta; v: CalcMeta["values"][number] }) {
  const [edit, setEditState] = useState(false);
  const ended = useRef(false);
  const setEdit = (on: boolean) => {
    if (on) ended.current = false;
    setEditState(on);
  };
  const [text, setText] = useState(v.text);
  useEffect(() => setText(v.text), [v.text]);
  return (
    <div
      className="calc-row"
      onContextMenu={(e) => {
        e.preventDefault();
        e.stopPropagation();
        useStore.setState({
          menu: {
            x: e.clientX,
            y: e.clientY,
            items: [
              { label: "Edit formula", onClick: () => setEdit(true) },
              {
                label: "Rename…",
                onClick: () =>
                  useStore.setState({
                    dialog: { kind: "prompt", title: "Rename value", label: "Name", value: v.name, ok: "Rename", onOk: (n) => cmd("edit_calc_value", { card: c.id, value: v.id, name: n }) },
                  }),
              },
              { label: "Solve for this value…", onClick: () => openSolver({ card: c.id, value: v.id }) },
              { label: "Show as number tile", onClick: () => cmd("pin_value", { card: c.id, value: v.id }) },
              "-",
              { label: "Delete value", danger: true, onClick: () => cmd("delete_calc_value", { card: c.id, value: v.id }) },
            ],
          },
        });
      }}
    >
      <div
        className="calc-name"
        title={`${v.name} — double-click to rename`}
        onDoubleClick={() =>
          useStore.setState({
            dialog: { kind: "prompt", title: "Rename value", label: "Name", value: v.name, ok: "Rename", onOk: (n) => cmd("edit_calc_value", { card: c.id, value: v.id, name: n }) },
          })
        }
      >
        {v.name}
      </div>
      <div className="nodrag" onDoubleClick={() => setEdit(true)}>
        {edit ? (
          <FormulaInput
            compact
            autoFocus
            value={text}
            onChange={setText}
            card={null}
            onCancel={() => {
              ended.current = true;
              setEdit(false);
              setText(v.text);
            }}
            onSubmit={async () => {
              if (ended.current) return; // Enter, then the blur as the box goes away
              ended.current = true;
              setEdit(false);
              if (text !== v.text) await cmd("edit_calc_value", { card: c.id, value: v.id, text });
            }}
            submitOnBlur
          />
        ) : (
          <div className="mono small muted" style={{ cursor: "text", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={v.text}>
            {v.text}
          </div>
        )}
      </div>
      <div className={`calc-value${v.error ? " err" : ""}`} title={v.error ?? undefined}>
        {v.error ? "error" : fmtValue(v.value)}
      </div>
    </div>
  );
}

export const CalcNode = memo(({ data }: { data: { id: string } }) => {
  const c = useStore((s) => s.board.cards.find((x) => x.id === data.id)) as CalcMeta | undefined;
  const [name, setName] = useState("");
  const [text, setText] = useState("");
  if (!c || c.kind !== "calc") return null;
  const add = async () => {
    if (!name.trim() || !text.trim()) return;
    const r = await cmd("add_calc_value", { card: c.id, name, text });
    if (r) {
      setName("");
      setText("");
    }
  };
  return (
    <Shell
      c={c}
      cls="calc"
      sub={`${c.values.length} value${c.values.length === 1 ? "" : "s"}`}
      menu={() => [
        ...c.values.map((v) => ({ label: `Solve for ${v.name}…`, onClick: () => openSolver({ card: c.id, value: v.id }) })),
        "-",
        { label: "Duplicate", onClick: () => cmd("duplicate_card", { card: c.id }) },
        "-",
        ...c.values.map((v) => ({ label: `Delete ${v.name}`, danger: true, onClick: () => cmd("delete_calc_value", { card: c.id, value: v.id }) })),
        { label: "Delete card", danger: true, onClick: () => deleteCard(c.id) },
      ]}
    >
      <div className="calc-list nowheel">
        {c.values.map((v) => (
          <CalcRow key={v.id} c={c} v={v} />
        ))}
        <div className="calc-add nodrag">
          <input className="input" style={{ width: "34%" }} placeholder="name" value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.stopPropagation()} />
          <div style={{ flex: 1 }}>
            <FormulaInput compact value={text} onChange={setText} card={null} placeholder="=SUM(table[column])" onSubmit={add} />
          </div>
          <button className="btn icon outline" title="Add value" onClick={add}>
            <I.plus />
          </button>
        </div>
      </div>
    </Shell>
  );
});
