import { isTauri, kernel } from "./kernel/client";
import { call, card, cmd, S, toast, useStore } from "./store";

export async function pickPath(
  mode: "open" | "save",
  opts: { title: string; ext?: string[]; defaultName?: string; purpose?: "open" | "save" | "import" | "export" | "script" },
): Promise<string | null> {
  if (isTauri) {
    const d = await import("@tauri-apps/plugin-dialog");
    const filters = opts.ext ? [{ name: opts.ext.join(", "), extensions: opts.ext }] : undefined;
    if (mode === "open") {
      const r = await d.open({ multiple: false, directory: false, title: opts.title, filters });
      return typeof r === "string" ? r : null;
    }
    const r = await d.save({ title: opts.title, defaultPath: opts.defaultName, filters });
    return r ?? null;
  }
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

export async function importFile(path?: string) {
  const p = path ?? (await pickPath("open", { title: "Import a table", ext: DATA_EXT, purpose: "import" }));
  if (!p) return;
  addRecent(p);
  useStore.setState({ dialog: { kind: "import", path: p } });
}

export async function openBoard() {
  if (S().board.modified && S().board.cards.length) {
    const ok = await confirmDialog("Open another board?", "Unsaved changes on this board will be lost.", "Open");
    if (!ok) return;
  }
  const p = await pickPath("open", { title: "Open a board", ext: ["spreadtables"], purpose: "open" });
  if (!p) return;
  const r = await call("open_board", { path: p });
  if (r) {
    addRecent(p);
    toast("ok", `Opened ${p.split("/").pop()}`);
    setTimeout(() => window.dispatchEvent(new Event("st-fit")), 50);
  }
}

export async function saveBoard(saveAs = false) {
  let path = S().board.path;
  if (!path || saveAs) {
    path = await pickPath("save", { title: "Save board", ext: ["spreadtables"], defaultName: "board.spreadtables", purpose: "save" });
    if (!path) return;
  }
  const r = await call<{ path: string }>("save_board", { path });
  if (r) {
    addRecent(r.path);
    toast("ok", `Saved ${r.path.split("/").pop()}`);
  }
}

export async function newBoard() {
  if (S().board.modified && S().board.cards.length) {
    const ok = await confirmDialog("Start a new board?", "Unsaved changes on this board will be lost.", "New board");
    if (!ok) return;
  }
  await call("new_board");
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
  if (r) toast("ok", `Wrote ${p.split("/").pop()}`);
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
  if (r) toast("ok", `Exported to ${p.split("/").pop()}`);
}

export async function newTable() {
  const r = await cmd<{ card: string }>("new_table", {});
  if (r) useStore.setState({ selected: r.card });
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
  useStore.setState({ dialog: { kind: "reshape", op, card: cardId, edit } });
}

export async function deleteCard(cardId: string) {
  const c = card(cardId);
  if (!c) return;
  const ok = await confirmDialog(`Delete “${c.name}”?`, "You can undo this with Ctrl+Z.", "Delete");
  if (ok) await cmd("delete_card", { card: cardId });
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
