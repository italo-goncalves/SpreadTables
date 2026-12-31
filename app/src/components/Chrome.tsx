import { useViewport } from "@xyflow/react";
import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  countDuplicates,
  exportTables,
  importFile,
  newBoard,
  newCalc,
  newPlot,
  newTable,
  newCalcTable,
  newTextCard,
  closeTab,
  cycleTab,
  openBoard,
  openFunctions,
  switchTab,
  openSolver,
  reshape,
  reloadTable,
  restartKernel,
  saveBoard,
  saveScript,
  showScript,
  summaryStats,
} from "../actions";
import { isTauri, kernel } from "../kernel/client";
import { stepUiScale, usePrefs } from "../prefs";
import { card as getCard, cmd, dismissToast, redo, reportError, S, setTheme, tables, toggleStats, undo, useBusy, useStore } from "../store";
import type { TableMeta } from "../types";
import type { Toast } from "../store";
import { openFind } from "./FindBar";
import { openFunctionHelp } from "../formula/FunctionHelp";
import { I } from "./icons";
import { basename } from "../paths";

/** One tab per open board. Middle-click or × closes; the + starts an empty board. */
export function TabBar() {
  const b = useStore((s) => s.board);
  const tabs = b.tabs ?? [];
  return (
    <nav className="tabbar" aria-label="Open boards">
      {tabs.map((t) => {
        const on = t.id === b.board_id;
        return (
          <div
            key={t.id}
            role="tab"
            aria-selected={on}
            className={`tab${on ? " on" : ""}`}
            title={t.path ?? "Not saved yet"}
            onClick={() => switchTab(t.id)}
            onAuxClick={(e) => e.button === 1 && closeTab(t.id)}
          >
            <I.table />
            <span className="tab-name">{t.name}</span>
            {t.modified && <span className="tab-dot" title="Unsaved changes" />}
            <button
              className="tab-x"
              title="Close (Ctrl W)"
              onClick={(e) => {
                e.stopPropagation();
                closeTab(t.id);
              }}
            >
              <I.close />
            </button>
          </div>
        );
      })}
      <button className="tab-new" title="New board (Ctrl N)" onClick={() => newBoard()}>
        <I.plus />
      </button>
    </nav>
  );
}

export function TopBar() {
  const b = useStore((s) => s.board);
  const theme = useStore((s) => s.theme);
  const name = b.path ? basename(b.path) : "Untitled board";
  return (
    <header className="topbar">
      <div className="wordmark">
        <img src="/icon.svg" alt="" />
        <span>
          <span className="a">Spread</span>
          <span className="b">Tables</span>
        </span>
      </div>
      <div className="filename" title={b.path ?? undefined}>
        {name}
        {b.modified && b.cards.length > 0 && <span className="dot"> ●</span>}
      </div>
      <button className="btn icon" title="Open board (Ctrl O)" onClick={() => openBoard()}>
        <I.open />
      </button>
      <button className="btn icon" title="Save board (Ctrl S)" onClick={() => saveBoard()}>
        <I.save />
      </button>
      <div className="sep" />
      <button className="btn icon" disabled={!b.can_undo} title={b.undo_label ? `Undo ${b.undo_label.replaceAll("_", " ")} (Ctrl Z)` : "Undo"} onClick={() => undo()}>
        <I.undo />
      </button>
      <button className="btn icon" disabled={!b.can_redo} title={b.redo_label ? `Redo ${b.redo_label.replaceAll("_", " ")} (Ctrl Y)` : "Redo"} onClick={() => redo()}>
        <I.redo />
      </button>
      <div className="sep" />
      <button className="btn" onClick={() => importFile()} title="Import CSV, TSV or Excel (Ctrl I)">
        <I.import /> Import
      </button>
      <button className="btn" onClick={() => newTable()} title="New blank table">
        <I.table /> Table
      </button>
      <button className="btn" onClick={() => newCalcTable()} title="New calc table: name the rows, give any cell its own formula">
        <I.calctable /> Calc table
      </button>
      <button className="btn" onClick={() => newCalc()} title="New calc card">
        <I.calc /> Calc
      </button>
      <button className="btn" onClick={() => newTextCard()} title="New text card: notes in Markdown, for explanations and instructions">
        <I.note /> Text
      </button>
      <button className="btn" onClick={() => openFunctions()} title="Board functions: your own formulas with typed variables">
        <I.fx /> Functions
      </button>
      <button className="btn" onClick={() => openSolver()} title="Solver: change table cells to minimise or maximise a calc value">
        <I.target /> Solver
      </button>
      <div className="spacer" />
      <button className="btn outline" onClick={() => useStore.setState({ paletteOpen: true })} title="Command palette">
        <I.search /> Commands <span className="kbd">Ctrl K</span>
      </button>
      <button className="btn icon" title="Arrange the board automatically (Shift L)" onClick={() => window.dispatchEvent(new Event("st-arrange"))}>
        <I.arrange />
      </button>
      <button className="btn icon" title="Board as pandas code" onClick={() => showScript()}>
        <I.code />
      </button>
      <button className="btn icon" title="Python console" onClick={() => useStore.setState({ dialog: { kind: "console" } })}>
        <I.console />
      </button>
      <button className="btn icon" title="Formula functions: every function by category (F1)" onClick={() => openFunctionHelp()}>
        <I.help />
      </button>
      <button className="btn icon" title="Preferences (Ctrl ,)" onClick={() => useStore.setState({ dialog: { kind: "prefs" } })}>
        <I.gear />
      </button>
      <button
        className="btn icon"
        title={theme === "dark" ? "Light theme" : "Dark theme"}
        onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
      >
        {theme === "dark" ? <I.sun /> : <I.moon />}
      </button>
    </header>
  );
}

export function StatusBar() {
  const ks = useStore((s) => s.kernelState);
  const sel = useStore((s) => s.selection);
  const c = useStore((s) => s.board.cards.find((x) => x.id === s.selected));
  const ms = useStore((s) => s.lastMs);
  const progress = useStore((s) => Object.values(s.progress)[0]);
  const anyBusy = useBusy(null);
  const { zoom } = useViewport();
  const fmt = (n: number) => (Math.abs(n) >= 1e6 || Number.isInteger(n) ? n.toLocaleString() : Number(n.toPrecision(6)).toLocaleString());
  return (
    <footer className="statusbar">
      <span>
        <span className={`status-dot ${ks}${anyBusy && ks === "ready" ? " busy" : ""}`} title={anyBusy ? "Computing…" : undefined} />
        {ks === "ready" ? "kernel ready" : ks === "connecting" ? "starting kernel…" : isTauri ? "kernel stopped" : "kernel stopped, reconnecting…"}
        {ks === "lost" && isTauri && (
          <button className="status-action" title="Start the Python kernel again. Changes not saved to a board file are lost." onClick={() => restartKernel().catch(reportError)}>
            Restart kernel
          </button>
        )}
      </span>
      {c?.kind === "table" && (
        <span>
          {c.name}: {c.nview.toLocaleString()} {c.nview !== c.nrows ? `of ${c.nrows.toLocaleString()} ` : ""}rows
        </span>
      )}
      {progress && (
        <span role="status" style={{ color: "var(--st-orange)" }}>
          {progress}
        </span>
      )}
      <JobStatus />
      <div className="right">
        {sel && sel.count > 1 && (
          <>
            <span>count {sel.count.toLocaleString()}</span>
            {sel.sum !== undefined && <span>sum {fmt(sel.sum)}</span>}
            {sel.mean !== undefined && <span>mean {fmt(sel.mean)}</span>}
          </>
        )}
        {ms !== null && <span>{ms < 1 ? "<1" : Math.round(ms)} ms</span>}
        <button className="zoom-pct" title="Board zoom — click for 100%" onClick={() => window.dispatchEvent(new CustomEvent("st-zoom", { detail: "reset" }))}>
          {Math.round(zoom * 100)}%
        </button>
        <span>{isTauri ? "desktop" : "browser"}</span>
      </div>
    </footer>
  );
}

/** The run Stop can end, once it has taken a second: what it is, how long so far, and Stop. */
function JobStatus() {
  const job = useStore((s) => Object.values(s.jobs)[0]);
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!job) return;
    setNow(Date.now());
    const t = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(t);
  }, [job]);
  if (!job) return null;
  const s = Math.floor((now - job.started) / 1000);
  if (s < 1) return null;
  return (
    <span className="job-status">
      {job.label}, {s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`}
      <button className="status-action" title="Stop at the next step. A solver keeps the best values found; a simulation keeps the runs done; an import adds no table." onClick={() => kernel.stop()}>
        Stop
      </button>
    </span>
  );
}

export function MenuLayer() {
  const m = useStore((s) => s.menu);
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ x: number; y: number } | null>(null);
  useEffect(() => {
    if (!m) return;
    // the menu takes focus so arrow keys work; focus goes back where it was when it closes
    const opener = document.activeElement as HTMLElement | null;
    const close = () => useStore.setState({ menu: null });
    // in the capture phase: the board's pan and drag handlers stop pointer events from bubbling
    const outside = (e: Event) => !ref.current?.contains(e.target as Node) && close();
    const t = setTimeout(() => {
      window.addEventListener("pointerdown", outside, true);
      window.addEventListener("wheel", outside, true);
    });
    const k = (e: KeyboardEvent) => e.key === "Escape" && close();
    window.addEventListener("keydown", k);
    window.addEventListener("blur", close);
    return () => {
      clearTimeout(t);
      window.removeEventListener("pointerdown", outside, true);
      window.removeEventListener("wheel", outside, true);
      window.removeEventListener("keydown", k);
      window.removeEventListener("blur", close);
      // only when focus went down with the menu: a click elsewhere keeps its own focus
      if (opener?.isConnected && (!document.activeElement || document.activeElement === document.body)) opener.focus({ preventScroll: true });
    };
  }, [m]);
  useEffect(() => {
    if (!m || !ref.current) return setPos(null);
    const r = ref.current.getBoundingClientRect();
    setPos({ x: Math.max(8, Math.min(m.x, window.innerWidth - r.width - 8)), y: Math.max(8, Math.min(m.y, window.innerHeight - r.height - 8)) });
  }, [m]);
  // after it is placed: a hidden menu cannot take focus
  useEffect(() => {
    if (pos) ref.current?.querySelector<HTMLButtonElement>("button:not(:disabled)")?.focus({ preventScroll: true });
  }, [pos]);
  const onKeyDown = (e: React.KeyboardEvent) => {
    const items = [...(ref.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? [])];
    const i = items.indexOf(document.activeElement as HTMLButtonElement);
    const go = (n: number) => {
      e.preventDefault();
      items[(n + items.length) % items.length]?.focus();
    };
    if (e.key === "ArrowDown") go(i + 1);
    else if (e.key === "ArrowUp") go(i < 0 ? items.length - 1 : i - 1);
    else if (e.key === "Home") go(0);
    else if (e.key === "End") go(items.length - 1);
    else if (e.key === "Tab") e.preventDefault();
  };
  if (!m) return null;
  return (
    <div className="menu" role="menu" ref={ref} style={{ left: pos?.x ?? m.x, top: pos?.y ?? m.y, visibility: pos ? "visible" : "hidden" }} onMouseDown={(e) => e.stopPropagation()} onKeyDown={onKeyDown}>
      {m.items.map((it, i) =>
        it === "-" ? (
          <hr key={i} role="separator" />
        ) : (
          <button
            key={i}
            role="menuitem"
            disabled={it.disabled}
            className={it.danger ? "danger" : ""}
            onClick={() => {
              useStore.setState({ menu: null });
              it.onClick();
            }}
          >
            {it.label}
            {it.hint && <span className="hint">{it.hint}</span>}
          </button>
        ),
      )}
    </div>
  );
}

export function Toasts() {
  const toasts = useStore((s) => s.toasts);
  return (
    <div className="toasts">
      {toasts.map((t) => (
        <ToastItem key={t.id} t={t} />
      ))}
    </div>
  );
}

function ToastItem({ t }: { t: Toast }) {
  const [held, setHeld] = useState(0);
  // the timer counts only while nobody is reading or using the toast
  const left = useRef(t.ttl);
  useEffect(() => {
    if (left.current === null || held > 0) return;
    const start = Date.now();
    const id = setTimeout(() => dismissToast(t.id), left.current);
    return () => {
      clearTimeout(id);
      if (left.current !== null) left.current = Math.max(1500, left.current - (Date.now() - start));
    };
  }, [held, t.id]);
  const hold = (d: number) => () => setHeld((h) => Math.max(0, h + d));
  return (
    <div
      className={`toast ${t.kind}`}
      role={t.kind === "error" ? "alert" : "status"}
      onMouseEnter={hold(1)}
      onMouseLeave={hold(-1)}
      onFocus={hold(1)}
      onBlur={hold(-1)}
    >
      <span className="toast-text">{t.text}</span>
      {t.action && (
        <button
          className="btn toast-action"
          onClick={() => {
            dismissToast(t.id);
            t.action!.run();
          }}
        >
          {t.action.label}
        </button>
      )}
      <button className="toast-close" title="Dismiss" aria-label="Dismiss" onClick={() => dismissToast(t.id)}>
        <I.close />
      </button>
      {t.detail && (
        <details>
          <summary>details</summary>
          {t.detail}
        </details>
      )}
    </div>
  );
}

interface PaletteItem {
  group: string;
  label: string;
  kbd?: string;
  run: () => void;
}

function paletteItems(): PaletteItem[] {
  const s = S();
  const sel = getCard(s.selected);
  const items: PaletteItem[] = [
    { group: "File", label: "Import CSV / Excel…", kbd: "Ctrl I", run: () => importFile() },
    { group: "File", label: "Open board…", kbd: "Ctrl O", run: () => openBoard() },
    { group: "File", label: "Save board", kbd: "Ctrl S", run: () => saveBoard() },
    { group: "File", label: "Save board as…", kbd: "Ctrl Shift S", run: () => saveBoard(true) },
    { group: "File", label: "New board (new tab)", kbd: "Ctrl N", run: () => newBoard() },
    { group: "File", label: "Close tab", kbd: "Ctrl W", run: () => closeTab() },
    { group: "File", label: "Next tab", kbd: "Ctrl Tab", run: () => cycleTab(1) },
    { group: "File", label: "Previous tab", kbd: "Ctrl Shift Tab", run: () => cycleTab(-1) },
    ...(S().board.tabs ?? []).filter((t) => t.id !== S().board.board_id).map((t) => ({ group: "Tabs", label: t.name, run: () => switchTab(t.id) })),
    { group: "File", label: "Show board as pandas code", run: () => showScript() },
    { group: "File", label: "Export board as pandas script…", run: () => saveScript() },
    { group: "File", label: "Export all tables to XLSX…", run: () => exportTables(tables().map((t) => t.id)) },
    { group: "Board", label: "New blank table…", run: () => newTable() },
    { group: "Board", label: "New calc table…", run: () => newCalcTable() },
    { group: "Board", label: "New text card (Markdown notes)", run: () => newTextCard() },
    { group: "Board", label: "New Sample table (random draws)…", run: () => useStore.setState({ dialog: { kind: "sample" } }) },
    { group: "Board", label: "New Simulation…", run: () => useStore.setState({ dialog: { kind: "simulation" } }) },
    { group: "Board", label: "Board functions…", run: () => openFunctions() },
    { group: "Help", label: "Formula functions (every function by category)", run: () => openFunctionHelp() },
    { group: "Board", label: "Solver…", run: () => openSolver() },
    { group: "Board", label: "New calc card", run: () => newCalc() },
    { group: "Board", label: "Fit board in view", kbd: "Shift F", run: () => window.dispatchEvent(new Event("st-fit")) },
    { group: "Board", label: "Arrange board automatically", kbd: "Shift L", run: () => window.dispatchEvent(new Event("st-arrange")) },
    { group: "Board", label: "Zoom in", kbd: "Ctrl +", run: () => window.dispatchEvent(new CustomEvent("st-zoom", { detail: "in" })) },
    { group: "Board", label: "Zoom out", kbd: "Ctrl −", run: () => window.dispatchEvent(new CustomEvent("st-zoom", { detail: "out" })) },
    { group: "Board", label: "Zoom to 100%", kbd: "Ctrl 0", run: () => window.dispatchEvent(new CustomEvent("st-zoom", { detail: "reset" })) },
    { group: "App", label: "Preferences…", kbd: "Ctrl ,", run: () => useStore.setState({ dialog: { kind: "prefs" } }) },
    { group: "App", label: "Larger interface", run: () => stepUiScale(1) },
    { group: "App", label: "Smaller interface", run: () => stepUiScale(-1) },
    { group: "App", label: "Interface size 100%", run: () => usePrefs.getState().setPref("uiScale", 1) },
    { group: "Board", label: "Undo", kbd: "Ctrl Z", run: () => undo() },
    { group: "Board", label: "Redo", kbd: "Ctrl Y", run: () => redo() },
    { group: "Board", label: "Toggle light / dark theme", run: () => setTheme(s.theme === "dark" ? "light" : "dark") },
    { group: "Kernel", label: "Python console", run: () => useStore.setState({ dialog: { kind: "console" } }) },
    ...(isTauri ? [{ group: "Kernel", label: "Restart kernel (unsaved work is lost)", run: () => restartKernel() }] : []),
  ];
  for (const t of tables()) items.push({ group: "Go to", label: t.name, run: () => useStore.setState({ selected: t.id }) });
  if (sel?.kind === "table") {
    const t = sel as TableMeta;
    const g = t.name;
    items.unshift(
      ...(t.origin.file && !t.derived ? [{ group: g, label: "Reload from file", run: () => reloadTable(t.id) }] : []),
      { group: g, label: "Pivot…", run: () => reshape("pivot", t.id) },
      { group: g, label: "Melt to long form…", run: () => reshape("melt", t.id) },
      { group: g, label: "Group by…", run: () => reshape("group_by", t.id) },
      { group: g, label: "Join with…", run: () => reshape("join", t.id) },
      { group: g, label: "Stack with…", run: () => reshape("concat", t.id) },
      { group: g, label: "Transpose…", run: () => reshape("transpose", t.id) },
      { group: g, label: "Remove duplicates…", run: () => reshape("dedupe", t.id) },
      { group: g, label: "PCA…", run: () => reshape("pca", t.id) },
      { group: g, label: "Count duplicate rows", run: () => countDuplicates(t.id) },
      { group: g, label: "Summary statistics table", run: () => summaryStats(t.id) },
      { group: g, label: "Add formula column…", run: () => useStore.setState({ dialog: { kind: "formula", card: t.id } }) },
      { group: g, label: "Add conditional format…", run: () => useStore.setState({ dialog: { kind: "format", card: t.id } }) },
      { group: g, label: "Plot", run: () => newPlot(t.id) },
      { group: g, label: "Toggle column statistics", run: () => toggleStats(t.id) },
      { group: g, label: "Clear sort", run: () => cmd("clear_sort", { card: t.id }) },
      { group: g, label: "Filter rows…", run: () => useStore.setState({ dialog: { kind: "rowfilter", card: t.id } }) },
      { group: g, label: "Find in table…", kbd: "Ctrl F", run: () => openFind(t.id) },
      { group: g, label: "Clear all filters", run: () => cmd("clear_filter", { card: t.id, rows: true }) },
      { group: g, label: "Current view as new table", run: () => cmd("apply_view_as_table", { card: t.id }) },
      { group: g, label: "Export table…", run: () => exportTables([t.id]) },
      { group: g, label: "Duplicate card", run: () => cmd("duplicate_card", { card: t.id }) },
    );
    if (!t.derived) items.unshift({ group: g, label: "Add row", run: () => cmd("insert_rows", { card: t.id, count: 1 }) });
    else
      items.unshift(
        { group: g, label: t.frozen ? "Unfreeze" : "Freeze", run: () => cmd(t.frozen ? "unfreeze" : "freeze", { card: t.id }) },
        { group: g, label: "Detach (make editable)", run: () => cmd("detach", { card: t.id }) },
      );
  }
  return items;
}

export function Palette() {
  const open = useStore((s) => s.paletteOpen);
  const [q, setQ] = useState("");
  const [idx, setIdx] = useState(0);
  const items = useMemo(() => (open ? paletteItems() : []), [open]);
  const filtered = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    return items.filter((it) => words.every((w) => (it.group + " " + it.label).toLowerCase().includes(w))).slice(0, 60);
  }, [q, items]);
  useEffect(() => {
    setIdx(0);
  }, [q, open]);
  useEffect(() => {
    if (!open) setQ("");
  }, [open]);
  if (!open) return null;
  const close = () => useStore.setState({ paletteOpen: false });
  const run = (it: PaletteItem) => {
    close();
    setTimeout(it.run, 0);
  };
  return (
    <div className="scrim" style={{ background: "rgba(0,0,0,0.2)", display: "block" }} onMouseDown={(e) => e.target === e.currentTarget && close()}>
      <div className="palette">
        <input
          autoFocus
          placeholder="Type a command or a table name…"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            e.stopPropagation();
            if (e.key === "Escape") close();
            if (e.key === "ArrowDown") {
              setIdx((i) => Math.min(i + 1, filtered.length - 1));
              e.preventDefault();
            }
            if (e.key === "ArrowUp") {
              setIdx((i) => Math.max(i - 1, 0));
              e.preventDefault();
            }
            if (e.key === "Enter" && filtered[idx]) run(filtered[idx]);
          }}
        />
        <div className="list">
          {filtered.map((it, i) => (
            <div key={it.group + it.label} className={`item${i === idx ? " on" : ""}`} onMouseEnter={() => setIdx(i)} onClick={() => run(it)}>
              <span className="grp">{it.group}</span>
              <span>{it.label}</span>
              {it.kbd && <span className="kbd">{it.kbd}</span>}
            </div>
          ))}
          {!filtered.length && <div className="item muted">No matching command</div>}
        </div>
      </div>
    </div>
  );
}
