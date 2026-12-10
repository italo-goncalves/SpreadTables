import { create } from "zustand";
import { kernel, KernelError, KernelState } from "./kernel/client";
import { usePrefs } from "./prefs";
import type { BoardMeta, CardMeta, Hello, TableMeta } from "./types";

export type DialogState =
  | { kind: "import"; path: string }
  | { kind: "prompt"; title: string; label: string; value: string; ok: string; onOk: (v: string) => void }
  | { kind: "reshape"; op: string; card: string; edit?: string }
  | { kind: "formula"; card: string; col?: string }
  | { kind: "format"; card: string; col?: string }
  | { kind: "filter"; card: string; col: string; x: number; y: number }
  | { kind: "rowfilter"; card: string }
  | { kind: "script"; text: string }
  | { kind: "files"; mode: "open" | "save" | "import" | "export" | "script"; title: string; ext?: string[]; onPick: (path: string) => void; defaultName?: string }
  | { kind: "export"; card?: string }
  | { kind: "confirm"; title: string; body: string; ok: string; onOk: () => void }
  | { kind: "console" }
  | { kind: "prefs" }
  | { kind: "newtable"; calc?: boolean }
  | { kind: "copycalc"; card: string }
  | { kind: "fnhelp"; focus?: string; back?: DialogState }
  | { kind: "functions"; fn?: string | null }
  | { kind: "solver"; objective?: { card: string; value: string }; solver?: string }
  | null;

export interface Toast {
  id: number;
  kind: "error" | "info" | "ok";
  text: string;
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
  selectedCol: { card: string; col: string } | null;
  highlight: { card: string; cols: string[] } | null; // lineage hover
  dialog: DialogState;
  menu: MenuState | null;
  toasts: Toast[];
  progress: Record<string, string>;
  selection: Selection | null;
  paletteOpen: boolean;
  editNote: string | null; // a note card open for editing on the board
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
  selectedCol: null,
  highlight: null,
  dialog: null,
  menu: null,
  toasts: [],
  progress: {},
  selection: null,
  paletteOpen: false,
  editNote: null,
  theme: savedTheme,
  showStats: {},
  lastMs: null,
  set: (p) => set(p),
}));

export const S = () => useStore.getState();

let toastId = 1;
export function toast(kind: Toast["kind"], text: string, detail?: string, action?: Toast["action"]) {
  const t = { id: toastId++, kind, text, detail, action };
  useStore.setState((s) => ({ toasts: [...s.toasts.slice(-3), t] }));
  // a toast with an action stays long enough to use it
  setTimeout(() => dismissToast(t.id), kind === "error" ? 7000 : action ? 6000 : 3500);
}

export function dismissToast(id: number) {
  useStore.setState((s) => ({ toasts: s.toasts.filter((x) => x.id !== id) }));
}

export function reportError(e: unknown) {
  if (e instanceof KernelError) toast("error", e.message, e.detail);
  else toast("error", String((e as Error)?.message ?? e));
}

/** Run a board command; errors become toasts. Returns the result or undefined on error. */
export async function cmd<T = any>(name: string, params: Record<string, unknown> = {}): Promise<T | undefined> {
  try {
    const { result, ms } = await kernel.callRaw("command", { name, params });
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
  await call("undo");
}

export async function redo() {
  await call("redo");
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
