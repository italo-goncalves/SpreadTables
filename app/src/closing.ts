// Closing the desktop window with unsaved boards asks first.
import type { BoardMeta } from "./types";

/** The names of the open boards with unsaved changes, in every tab. */
export const unsavedBoards = (b: Pick<BoardMeta, "tabs">): string[] => (b.tabs ?? []).filter((t) => t.modified).map((t) => t.name);

export function closeMessage(names: string[]): string {
  const shown = names.slice(0, 8).map((n) => `• ${n}`);
  if (names.length > 8) shown.push(`• and ${names.length - 8} more`);
  return `${names.length === 1 ? "This board has" : "These boards have"} unsaved changes that will be lost:\n\n${shown.join("\n")}\n\nClose anyway?`;
}

/** Ask with the system's own dialog: it leaves a dialog open in the app, and what was typed in
 *  it, alone. `discard` drops the recovery copies of what the person agreed to lose. Returns
 *  how to stop. */
export async function confirmOnClose(unsaved: () => string[], discard: () => Promise<unknown>): Promise<() => void> {
  const [{ getCurrentWindow }, { confirm }] = await Promise.all([import("@tauri-apps/api/window"), import("@tauri-apps/plugin-dialog")]);
  let asking = false;
  return getCurrentWindow().onCloseRequested(async (e) => {
    const names = unsaved();
    if (!names.length) return;
    if (asking) return e.preventDefault();
    asking = true;
    try {
      if (!(await confirm(closeMessage(names), { title: "Unsaved changes", kind: "warning", okLabel: "Close without saving", cancelLabel: "Cancel" }))) return e.preventDefault();
      // a kernel that is busy or gone must not keep the window open
      await Promise.race([discard().catch(() => {}), new Promise((r) => setTimeout(r, 2000))]);
    } finally {
      asking = false;
    }
  });
}
