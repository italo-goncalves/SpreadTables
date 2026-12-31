import { kernel } from "./kernel/client";
import { call, card, cmd, S, toast, undo, useStore } from "./store";
import { basename } from "./paths";
import type { RecoveredBoard } from "./types";

export async function pickPath(
  mode: "open" | "save",
  opts: { title: string; ext?: string[]; defaultName?: string; purpose?: "open" | "save" | "import" | "export" | "script" },
): Promise<string | null> {
  // The in-app dialog is used in both the browser and the desktop app, so the two look
  // and behave the same (places, recent files, breadcrumbs, keyboard navigation).
  return new Promise((resolve) => {
    useStore.setState({
      dialog: {
        kind: "files",
        mode: opts.purpose ?? mode,
        title: opts.title,
        ext: opts.ext,
        defaultName: opts.defaultName,
        onPick: (p: string) => resolve(p || null),
      },
    });
  });
}

const RECENT_KEY = "st-recent";

export function recentFiles(): string[] {
  try {
    return JSON.parse(localStorage.getItem(RECENT_KEY) || "[]");
  } catch {
    return [];
  }
}

export function addRecent(path: string) {
  try {
    const list = [path, ...recentFiles().filter((p) => p !== path)].slice(0, 12);
    localStorage.setItem(RECENT_KEY, JSON.stringify(list));
  } catch {
    /* ignore */
  }
}

export const DATA_EXT = ["csv", "tsv", "tab", "txt", "xlsx", "xlsm", "xls", "ods"];

/** Import a file as a new table, or into the empty table `into`. Ends when its dialog does,
 *  so several files dropped together are asked about one by one. */
export async function importFile(path?: string, into?: string) {
  const p = path ?? (await pickPath("open", { title: "Import a table", ext: DATA_EXT, purpose: "import" }));
  if (!p) return;
  addRecent(p);
  const dialog = { kind: "import" as const, path: p, into };
  useStore.setState({ dialog });
  await new Promise<void>((done) => {
    const off = useStore.subscribe((s) => s.dialog !== dialog && (off(), done()));
  });
}

/** Open a board in a tab of its own (or switch to the tab that already shows it). */
export async function openBoard() {
  const p = await pickPath("open", { title: "Open a board", ext: ["stb", "spreadtables"], purpose: "open" });
  if (!p) return;
  await openPath(p);
}

export const isBoard = (p: string) => p.endsWith(".stb") || p.endsWith(".spreadtables");

/** Open a board file, or import a data file (drag and drop, command line). */
export async function openPath(p: string) {
  if (isBoard(p)) {
    const r = await call<{ already_open?: boolean }>("open_board", { path: p });
    if (r) {
      addRecent(p);
      if (!r.already_open) toast("ok", `Opened ${basename(p)}`);
    }
  } else await importFile(p);
}

let offering: Promise<void> | undefined;
/** Offer the unsaved boards that a crash or a forced shutdown left. Ends when that is settled. */
export const offerRecovery = () => (offering ??= offer().finally(() => (offering = undefined)));

async function offer() {
  for (;;) {
    const boards = await call<RecoveredBoard[]>("recovered_boards");
    if (!boards?.length) return;
    const choice = await new Promise<"restore" | "discard" | null>((resolve) => {
      const dialog = { kind: "recover" as const, boards, onChoose: resolve };
      useStore.setState({ dialog });
      const off = useStore.subscribe((s) => s.dialog !== dialog && (off(), resolve(null)));
    });
    if (!choice) return; // later: the copies stay for the next start
    if (choice === "restore") {
      const r = await call<{ boards: number; failed: string[] }>("restore_boards");
      if (r?.boards) toast("ok", `Restored ${r.boards} board${r.boards === 1 ? "" : "s"}. Save to keep ${r.boards === 1 ? "it" : "them"}.`);
      if (r?.failed.length) toast("error", `${r.failed.length} board${r.failed.length === 1 ? "" : "s"} could not be restored.`, r.failed.join("\n"));
      return;
    }
    const n = boards.length === 1 ? "1 board" : `${boards.length} boards`;
    if (await confirmDialog(`Discard ${n}?`, "The unsaved changes cannot be recovered afterwards. Files you saved are not touched.", `Discard ${n}`)) {
      await call("discard_recovered");
      return;
    }
  }
}

export async function saveBoard(saveAs = false) {
  let path = S().board.path;
  if (!path || saveAs) {
    path = await pickPath("save", { title: "Save board", ext: ["stb"], defaultName: "board.stb", purpose: "save" });
    if (!path) return;
  }
  const r = await call<{ path: string }>("save_board", { path });
  if (r) {
    addRecent(r.path);
    toast("ok", `Saved ${basename(r.path)}`);
  }
}

/** A new empty board in its own tab. */
export async function newBoard() {
  await call("new_board");
}

export async function switchTab(id: string) {
  if (id !== S().board.board_id) await call("switch_board", { board: id });
}

/** Switch to the next (or previous) tab. */
export async function cycleTab(step: 1 | -1) {
  const tabs = S().board.tabs ?? [];
  const i = tabs.findIndex((t) => t.id === S().board.board_id);
  if (tabs.length > 1 && i >= 0) await switchTab(tabs[(i + step + tabs.length) % tabs.length].id);
}

export async function closeTab(id?: string) {
  const tab = (S().board.tabs ?? []).find((t) => t.id === (id ?? S().board.board_id));
  if (!tab) return;
  if (tab.modified) {
    const ok = await confirmDialog(`Close “${tab.name}”?`, "Its unsaved changes will be lost.", "Close without saving");
    if (!ok) return;
  }
  await call("close_board", { board: tab.id });
}

export function confirmDialog(title: string, body: string, ok: string): Promise<boolean> {
  return new Promise((resolve) => {
    let done = false;
    useStore.setState({
      dialog: {
        kind: "confirm",
        title,
        body,
        ok,
        onOk: () => {
          done = true;
          resolve(true);
        },
      },
    });
    const unsub = useStore.subscribe((s) => {
      if (s.dialog === null) {
        unsub();
        if (!done) resolve(false);
      }
    });
  });
}

export async function showScript() {
  const r = await call<{ text: string }>("export_script", {});
  if (r) useStore.setState({ dialog: { kind: "script", text: r.text } });
}

export async function saveScript() {
  const p = await pickPath("save", { title: "Export pandas script", ext: ["py"], defaultName: "board.py", purpose: "script" });
  if (!p) return;
  const r = await call<{ path: string }>("export_script", { path: p });
  if (r) toast("ok", `Wrote ${basename(p)}`);
}

export async function exportTables(cards: string[]) {
  const multi = cards.length > 1;
  const first = card(cards[0]);
  const p = await pickPath("save", {
    title: multi ? "Export tables as XLSX" : `Export ${first?.name}`,
    ext: multi ? ["xlsx"] : ["csv", "tsv", "xlsx"],
    defaultName: (multi ? "tables" : first?.name ?? "table") + (multi ? ".xlsx" : ".csv"),
    purpose: "export",
  });
  if (!p) return;
  const r = multi ? await call("export_tables", { cards, path: p }) : await call("export_table", { card: cards[0], path: p });
  if (r) toast("ok", `Exported to ${basename(p)}`);
}

export function newTable() {
  useStore.setState({ dialog: { kind: "newtable" } });
}

/** A calc table: rows named in its first column, any cell may have its own formula. */
export function newCalcTable() {
  useStore.setState({ dialog: { kind: "newtable", calc: true } });
}

export function openFunctions(fn?: string | null) {
  useStore.setState({ dialog: { kind: "functions", fn: fn ?? null } });
}

export function openSolver(objective?: { card: string; value: string }) {
  useStore.setState({ dialog: { kind: "solver", objective } });
}

export async function newCalc() {
  const r = await cmd<{ card: string }>("new_calc_card", {});
  if (r) useStore.setState({ selected: r.card });
}

export async function newPlot(cardId: string) {
  const r = await cmd<{ card: string }>("new_plot", { card: cardId });
  if (r) useStore.setState({ selected: r.card });
}

export function reshape(op: string, cardId: string, edit?: string) {
  useStore.setState({ dialog: op === "pca" ? { kind: "pca", card: cardId, edit } : { kind: "reshape", op, card: cardId, edit } });
}

export async function deleteCard(cardId: string) {
  const c = card(cardId);
  if (!c) return;
  const ok = await confirmDialog(`Delete “${c.name}”?`, "You can undo this with Ctrl+Z.", "Delete");
  if (ok) await cmd("delete_card", { card: cardId });
}

/** Delete a card at once (the Delete key); a toast offers to undo it. */
export async function deleteCardNow(cardId: string) {
  const c = card(cardId);
  if (!c) return;
  const r = await cmd("delete_card", { card: cardId });
  if (r === undefined) return;
  useStore.setState({ selected: null, selectedCol: null });
  toast("info", `Deleted “${c.name}”`, undefined, { label: "Undo", run: () => undo() });
}

export async function summaryStats(cardId: string) {
  const r = await cmd<{ card: string }>("summary_stats", { card: cardId });
  if (r) useStore.setState({ selected: r.card });
}

export async function countDuplicates(cardId: string, cols?: string[]) {
  const r = await cmd<{ rows_in_groups: number; extra_copies: number; rows: number }>("count_duplicates", { card: cardId, cols: cols ?? null });
  if (r)
    toast(
      "info",
      r.extra_copies === 0
        ? "No duplicate rows" + (cols?.length ? " for those columns." : ".")
        : `${r.extra_copies.toLocaleString()} duplicate row${r.extra_copies === 1 ? "" : "s"} (${r.rows_in_groups.toLocaleString()} rows are in duplicate groups).`,
    );
}

export async function restartKernel() {
  await kernel.restart();
}

/** Read a source table's file again; edits that no longer fit are listed in the message. */
export async function reloadTable(id: string) {
  const t = useStore.getState().board.cards.find((c) => c.id === id);
  const r = await cmd<{ rows: number; kept: number; dropped: string[] }>("reload", { card: id });
  if (!r || !t) return;
  if (r.dropped.length)
    toast(
      "info",
      `Reloaded ${t.name}: ${r.rows.toLocaleString()} rows. ${r.dropped.length} edit${r.dropped.length > 1 ? "s" : ""} no longer fit and ${r.dropped.length > 1 ? "were" : "was"} left out.`,
      r.dropped.join("\n"),
    );
  else toast("ok", `Reloaded ${t.name}: ${r.rows.toLocaleString()} rows${r.kept ? `, ${r.kept} edit${r.kept > 1 ? "s" : ""} kept` : ""}.`);
}

/** A text card of notes, selected and ready to write in. */
export async function newTextCard() {
  const r = await cmd<{ card: string }>("new_text_card", {});
  if (r) useStore.setState({ selected: r.card, editText: r.card });
}
