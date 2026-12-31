// Files dragged from the file manager onto the window (desktop app: a browser does not tell
// where a dropped file is). An empty table under the pointer takes the file; anywhere else a
// file becomes a new table, and a board opens in a tab.
import { importFile, isBoard, openPath } from "./actions";
import { card, useStore } from "./store";
import { usePrefs } from "./prefs";

export type DropEvent = { type: "enter" | "over" | "drop"; position: { x: number; y: number }; paths?: string[] } | { type: "leave" };

/** The empty table at a point of the page, if any. */
function blankAt(x: number, y: number): string | null {
  const id = document.elementFromPoint(x, y)?.closest(".react-flow__node")?.getAttribute("data-id");
  const c = card(id);
  return c?.kind === "table" && c.blank ? c.id : null;
}

/** `scale`: screen px per CSS px. */
export async function onFileDrag(ev: DropEvent, scale: number) {
  // a dialog with work in it is not replaced; the file dialog is there to choose a file
  const d = useStore.getState().dialog;
  if (ev.type === "leave" || (d && d.kind !== "files")) {
    useStore.setState({ dropping: null });
    return;
  }
  const into = d ? null : blankAt(ev.position.x / scale, ev.position.y / scale);
  if (ev.type !== "drop") {
    if (useStore.getState().dropping?.into !== into) useStore.setState({ dropping: { into } });
    return;
  }
  useStore.setState({ dropping: null, ...(d ? { dialog: null } : {}) });
  const paths = ev.paths ?? [];
  const first = into ? paths.find((p) => !isBoard(p)) : undefined;
  // the table first: opening a board shows another tab, where `into` is some other card
  if (first) await importFile(first, into!);
  for (const p of paths) if (p !== first) await openPath(p);
}

/** Listen for file drags; returns how to stop. */
export async function listenForFiles(): Promise<() => void> {
  const [{ getCurrentWebview }, { getCurrentWindow }] = await Promise.all([import("@tauri-apps/api/webview"), import("@tauri-apps/api/window")]);
  let scale = 1;
  const win = getCurrentWindow();
  const read = async () => (scale = await win.scaleFactor());
  await read();
  const offScale = await win.onScaleChanged(read);
  const off = await getCurrentWebview().onDragDropEvent((ev) => onFileDrag(ev.payload, scale * usePrefs.getState().uiScale));
  return () => (off(), offScale());
}
