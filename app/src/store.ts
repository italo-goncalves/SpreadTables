import { useEffect, useState } from "react";
import { create } from "zustand";
import { kernel, KernelError, KernelState } from "./kernel/client";
import { usePrefs } from "./prefs";
import type { BoardMeta, CardMeta, Hello, RecoveredBoard, TableMeta } from "./types";

export type DialogState =
  | { kind: "import"; path: string; into?: string }
  | { kind: "prompt"; title: string; label: string; value: string; ok: string; onOk: (v: string) => void }
  | { kind: "reshape"; op: string; card: string; edit?: string }
  | { kind: "formula"; card: string; col?: string }
  | { kind: "format"; card: string; col?: string }
  | { kind: "filter"; card: string; col: string; x: number; y: number }
  | { kind: "sort"; card: string; cols?: string[]; x: number; y: number }
  | { kind: "rowfilter"; card: string }
  | { kind: "script"; text: string }
  | { kind: "files"; mode: "open" | "save" | "import" | "export" | "script"; title: string; ext?: string[]; onPick: (path: string) => void; defaultName?: string }
  | { kind: "export"; card?: string }
  | { kind: "confirm"; title: string; body: string; ok: string; onOk: () => void }
  | { kind: "recover"; boards: RecoveredBoard[]; onChoose: (c: "restore" | "discard") => void }
  | { kind: "console" }
  | { kind: "prefs" }
  | { kind: "newtable"; calc?: boolean }
  | { kind: "copycalc"; card: string }
  | { kind: "fnhelp"; focus?: string; back?: DialogState }
  | { kind: "validation"; card: string; cols: string[] }
  | { kind: "clean"; card: string; col: string; tab?: "tidy" | "similar" | "regroup" | "split" | "merge" }
  | { kind: "neardup"; card: string }
  | { kind: "sample"; card?: string; source?: string }
  | { kind: "simulation"; card?: string; driver?: string }
  | { kind: "pca"; card: string; edit?: string }
  | { kind: "fit"; card: string; col?: string }
  | { kind: "functions"; fn?: string | null }
  | { kind: "solver"; objective?: { card: string; value: string }; solver?: string }
  | null;

export interface Toast {
  id: number;
  kind: "error" | "info" | "ok";
  text: string;
  /** Milliseconds on screen (paused while the pointer or focus is on it); null until dismissed. */
  ttl: number | null;
  detail?: string;
  action?: { label: string; run: () => void };
}

export interface MenuState {
  x: number;
  y: number;
  items: MenuItem[];
}

export type MenuItem = { label: string; hint?: string; danger?: boolean; disabled?: boolean; onClick: () => void } | "-";

export interface Selection {
  card: string;
  rows: number[]; // row labels (_row)
  cols: string[];
  count: number;
  sum?: number;
  mean?: number;
  numeric: number;
}

interface Store {
  board: BoardMeta;
  hello: Hello | null;
  kernelState: KernelState;
  selected: string | null;
  /** Cards picked together with Shift+click, moved as one; empty when one card or none is picked. */
  group: string[];
  selectedCol: { card: string; col: string } | null;
  highlight: { card: string; cols: string[] } | null; // lineage hover
  /** The card or arrow under the pointer on the board: its arrows are drawn highlighted. */
  hover: { card?: string; edge?: string } | null;
  /** Files are being dragged over the window; into: the empty table under the pointer. */
  dropping: { into: string | null } | null;
  dialog: DialogState;
  menu: MenuState | null;
  toasts: Toast[];
  progress: Record<string, string>;
  busy: Record<string, number>; // work in flight per card ("*": every card)
  running: Record<string, boolean>; // Simulations running now
  /** Long runs that a stop request ends (solver, simulation, import), by start order. */
  jobs: Record<number, { label: string; started: number }>;
  selection: Selection | null;
  paletteOpen: boolean;
  editText: string | null; // a text card open for editing on the board
  theme: "dark" | "light";
  showStats: Record<string, boolean>;
  lastMs: number | null;
  set: (p: Partial<Store>) => void;
}

const savedTheme = (() => {
  try {
    return (localStorage.getItem("st-theme") as "dark" | "light") || "dark";
  } catch {
    return "dark";
  }
})();

export const useStore = create<Store>((set) => ({
  board: { cards: [], edges: [], can_undo: false, can_redo: false, undo_label: null, redo_label: null, path: null, modified: false },
  hello: null,
  kernelState: "connecting",
  selected: null,
  group: [],
  selectedCol: null,
  highlight: null,
  hover: null,
  dropping: null,
  dialog: null,
  menu: null,
  toasts: [],
  progress: {},
  busy: {},
  running: {},
  jobs: {},
  selection: null,
  paletteOpen: false,
  editText: null,
  theme: savedTheme,
  showStats: {},
  lastMs: null,
  set: (p) => set(p),
}));

export const S = () => useStore.getState();

let toastId = 1;
export function toast(kind: Toast["kind"], text: string, detail?: string, action?: Toast["action"]) {
  // errors stay until dismissed: they say what to do next. A toast with an action stays long enough to use it.
  const t = { id: toastId++, kind, text, detail, action, ttl: kind === "error" ? null : action ? 8000 : 4000 };
  useStore.setState((s) => ({ toasts: [...s.toasts.slice(-3), t] }));
}

export function dismissToast(id: number) {
  useStore.setState((s) => ({ toasts: s.toasts.filter((x) => x.id !== id) }));
}

export function reportError(e: unknown) {
  // a stop the person asked for is news, not a fault
  if (e instanceof KernelError && e.kind === "Stopped") toast("info", e.message);
  else if (e instanceof KernelError) toast("error", e.message, e.detail);
  else toast("error", String((e as Error)?.message ?? e));
}

// ---- busy cards ---------------------------------------------------------------------------------

function bump(ids: string[], d: number) {
  useStore.setState((s) => {
    const busy = { ...s.busy };
    for (const id of ids) {
      busy[id] = (busy[id] ?? 0) + d;
      if (busy[id] <= 0) delete busy[id];
    }
    return { busy };
  });
}

let jobId = 1;
/** Show `p` in the status bar as a run that Stop can end, while it runs. */
export function trackJob<T>(label: string, p: Promise<T>): Promise<T> {
  const id = jobId++;
  useStore.setState((s) => ({ jobs: { ...s.jobs, [id]: { label, started: Date.now() } } }));
  return p.finally(() =>
    useStore.setState((s) => {
      const jobs = { ...s.jobs };
      delete jobs[id];
      return { jobs };
    }),
  );
}

/** Mark cards busy while `p` runs ("*": every card). */
export function trackBusy<T>(ids: string[], p: Promise<T>): Promise<T> {
  if (!ids.length) return p;
  bump(ids, 1);
  return p.finally(() => bump(ids, -1));
}

/** The cards a command can change: the cards it names and everything downstream of them;
 *  every card when it names none (undo, redo, functions…). */
export function affectedBy(params: Record<string, unknown>): string[] {
  const named: string[] = [];
  for (const k of ["card", "left", "right", "input"]) if (typeof params[k] === "string") named.push(params[k] as string);
  if (Array.isArray(params.cards)) named.push(...(params.cards as string[]));
  if (!named.length) return ["*"];
  const edges = useStore.getState().board.edges;
  const out = new Set(named);
  let grew = true;
  while (grew) {
    grew = false;
    for (const e of edges)
      if (out.has(e.from) && !out.has(e.to)) {
        out.add(e.to);
        grew = true;
      }
  }
  return [...out];
}

/** Is a card busy? True only after it has been busy for 150 ms, so quick updates don't flicker. */
export function useBusy(id: string | null): boolean {
  const raw = useStore((s) => (id === null ? Object.keys(s.busy).length > 0 : (s.busy[id] ?? 0) > 0 || (s.busy["*"] ?? 0) > 0));
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (!raw) return setShown(false);
    const t = setTimeout(() => setShown(true), 150);
    return () => clearTimeout(t);
  }, [raw]);
  return shown;
}

/** Commands that change nothing a card shows: no busy spinner. */
const QUIET = new Set(["move_card", "resize_card", "arrange", "arrange_size", "set_column_width", "count_duplicates"]);

/** Commands the kernel can stop part-way, with how the status bar names them. */
const STOPPABLE: Record<string, string> = { run_solver: "Solving", run_simulation: "Running the simulation" };

/** Run a board command; errors become toasts. Returns the result or undefined on error. */
export async function cmd<T = any>(name: string, params: Record<string, unknown> = {}): Promise<T | undefined> {
  try {
    const call = kernel.callRaw("command", { name, params });
    const run = STOPPABLE[name] ? trackJob(STOPPABLE[name], call) : call;
    const { result, ms } = await (QUIET.has(name) ? run : trackBusy(affectedBy(params), run));
    if (ms !== undefined) useStore.setState({ lastMs: ms });
    return result as T;
  } catch (e) {
    reportError(e);
    return undefined;
  }
}

export async function call<T = any>(method: string, params: Record<string, unknown> = {}): Promise<T | undefined> {
  try {
    return await kernel.call<T>(method, params);
  } catch (e) {
    reportError(e);
    return undefined;
  }
}

export function card(id: string | null | undefined): CardMeta | undefined {
  if (!id) return undefined;
  return useStore.getState().board.cards.find((c) => c.id === id);
}

export function tables(): TableMeta[] {
  return useStore.getState().board.cards.filter((c): c is TableMeta => c.kind === "table");
}

/** Is the column-statistics strip on for a card? (Preference decides for untouched cards.) */
export function statsOn(showStats: Record<string, boolean>, id: string) {
  return showStats[id] ?? usePrefs.getState().statsByDefault;
}

export function toggleStats(id: string) {
  useStore.setState((s) => ({ showStats: { ...s.showStats, [id]: !statsOn(s.showStats, id) } }));
}

export function setTheme(t: "dark" | "light") {
  // set the attribute first: grids and plots read the CSS variables while re-rendering
  document.documentElement.dataset.theme = t;
  try {
    localStorage.setItem("st-theme", t);
  } catch {
    /* ignore */
  }
  useStore.setState({ theme: t });
}

export async function undo() {
  await trackBusy(["*"], call("undo"));
}

export async function redo() {
  await trackBusy(["*"], call("redo"));
}

// ---- wiring --------------------------------------------------------------------------------

// selection and statistics toggles of the tabs not shown
const tabUi = new Map<string, Pick<Store, "selected" | "selectedCol" | "showStats">>();

kernel.on("board", (b: BoardMeta) => {
  const s = useStore.getState();
  if (b.board_id && s.board.board_id && b.board_id !== s.board.board_id) {
    tabUi.set(s.board.board_id, { selected: s.selected, selectedCol: s.selectedCol, showStats: s.showStats });
    const ui = tabUi.get(b.board_id) ?? { selected: null, selectedCol: null, showStats: {} };
    const ok = (id: string | null | undefined) => !!id && b.cards.some((c) => c.id === id);
    useStore.setState({
      board: b,
      progress: {},
      selection: null,
      highlight: null,
      hover: null,
      selected: ok(ui.selected) ? ui.selected : null,
      selectedCol: ui.selectedCol && ok(ui.selectedCol.card) ? ui.selectedCol : null,
      showStats: ui.showStats,
    });
    return;
  }
  const progress = { ...s.progress };
  for (const c of b.cards) if (!c.dirty) delete progress[c.id];
  const selected = s.selected && b.cards.some((c) => c.id === s.selected) ? s.selected : null;
  useStore.setState({ board: b, progress, selected });
});
kernel.on("error", (e: { message: string }) => toast("error", e.message));

kernel.on("progress", (p: { card: string; label: string }) => {
  useStore.setState((s) => ({ progress: { ...s.progress, [p.card]: p.label } }));
});
kernel.onState((st) => {
  useStore.setState({ kernelState: st });
  if (st === "ready") {
    kernel.call<Hello>("hello").then((h) => useStore.setState({ hello: h }));
    kernel.call<BoardMeta>("get_board").then((b) => useStore.setState({ board: b }));
  }
});
