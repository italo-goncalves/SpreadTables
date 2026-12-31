import { ReactFlowProvider } from "@xyflow/react";
import { openFunctionHelp } from "./formula/FunctionHelp";
import { useEffect, useState } from "react";
import { closeTab, cycleTab, importFile, newBoard, offerRecovery, openBoard, openPath, saveBoard } from "./actions";
import { Board } from "./components/Board";
import { MenuLayer, Palette, StatusBar, TabBar, Toasts, TopBar } from "./components/Chrome";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { Inspector } from "./components/Inspector";
import { Dialogs } from "./dialogs/Dialogs";
import { isTauri, kernel } from "./kernel/client";
import { card, redo, undo, useStore } from "./store";
import { openFind } from "./components/FindBar";
import { deleteCardNow } from "./actions";
import { confirmOnClose, unsavedBoards } from "./closing";
import { listenForFiles } from "./dnd";
import { applyUiScale, usePrefs } from "./prefs";

function isTyping(e: KeyboardEvent) {
  const t = e.target as HTMLElement | null;
  if (!t) return false;
  const tag = t.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || t.isContentEditable || !!t.closest(".gdg-overlay-editor, .gdg-growing-entry");
}

/** While files are dragged over the window: where they will go. */
function DropLayer() {
  const drop = useStore((s) => s.dropping);
  if (!drop) return null;
  const into = card(drop.into);
  return (
    <div className={`drop-layer${into ? " over-card" : ""}`}>
      <div>{into ? `Drop to fill “${into.name}”` : "Drop to import a table or open a board"}</div>
    </div>
  );
}

export default function App() {
  const theme = useStore((s) => s.theme);
  const ks = useStore((s) => s.kernelState);
  const hello = useStore((s) => s.hello);
  const selected = useStore((s) => s.selected);
  const dialogKind = useStore((s) => s.dialog?.kind);
  const [kmsg, setKmsg] = useState<{ kind: string; text: string } | null>(null);
  useEffect(() => {
    const h = (e: Event) => setKmsg((e as CustomEvent).detail);
    window.addEventListener("st-kernel-msg", h);
    return () => window.removeEventListener("st-kernel-msg", h);
  }, []);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  const uiScale = usePrefs((p) => p.uiScale);
  useEffect(() => applyUiScale(uiScale), [uiScale]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.ctrlKey || e.metaKey;
      const k = e.key.toLowerCase();
      if (mod && k === "k") {
        e.preventDefault();
        useStore.setState((s) => ({ paletteOpen: !s.paletteOpen }));
        return;
      }
      // zoom keys act on the board, never on the page
      if (mod && (k === "=" || k === "+" || k === "-" || k === "_" || k === "0")) {
        e.preventDefault();
        window.dispatchEvent(new CustomEvent("st-zoom", { detail: k === "0" ? "reset" : k === "-" || k === "_" ? "out" : "in" }));
        return;
      }
      if (mod && k === "f") {
        // Find in the selected table (the grid handles Ctrl+F itself when it has the focus)
        const sel = useStore.getState().selected;
        if (sel && card(sel)?.kind === "table" && !useStore.getState().dialog) {
          e.preventDefault();
          openFind(sel);
        }
        return;
      }
      if (k === "f1") {
        e.preventDefault();
        openFunctionHelp();
        return;
      }
      if (mod && k === ",") {
        e.preventDefault();
        useStore.setState({ dialog: { kind: "prefs" } });
        return;
      }
      if (mod && k === "s") {
        e.preventDefault();
        saveBoard(e.shiftKey);
        return;
      }
      if (mod && k === "o") {
        e.preventDefault();
        openBoard();
        return;
      }
      // tabs (browsers keep some of these for their own tabs; the desktop app gets them all)
      if (mod && k === "n") {
        e.preventDefault();
        newBoard();
        return;
      }
      if (mod && k === "w") {
        e.preventDefault();
        closeTab();
        return;
      }
      if (mod && (k === "tab" || k === "pagedown" || k === "pageup")) {
        e.preventDefault();
        cycleTab(k === "pageup" || (k === "tab" && e.shiftKey) ? -1 : 1);
        return;
      }
      if (mod && k === "i") {
        e.preventDefault();
        importFile();
        return;
      }
      if (isTyping(e) || useStore.getState().dialog) return;
      if (mod && k === "z" && !e.shiftKey) {
        e.preventDefault();
        undo();
      } else if (mod && (k === "y" || (k === "z" && e.shiftKey))) {
        e.preventDefault();
        redo();
      } else if (e.shiftKey && k === "f" && !mod) {
        window.dispatchEvent(new Event("st-fit"));
      } else if (e.shiftKey && k === "l" && !mod) {
        window.dispatchEvent(new Event("st-arrange"));
      } else if (k === "delete" && !mod && !e.shiftKey && !e.altKey) {
        // the selected card, unless a grid has the focus (there Delete clears cells)
        const sel = useStore.getState().selected;
        if (sel && !(e.target as HTMLElement | null)?.closest?.(".card-body")) {
          e.preventDefault();
          deleteCardNow(sel);
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // once the kernel is up: unsaved boards of a run that ended badly, then the files named on
  // the command line (spreadtables a.stb b.stb), so a board restored from its copy is not
  // opened from its older file. Files from later launches go to the running app (one window).
  useEffect(() => {
    if (ks !== "ready") return;
    if (!isTauri) return void offerRecovery();
    import("@tauri-apps/api/core").then(async ({ invoke }) => {
      await offerRecovery();
      const files = await invoke<string[]>("startup_files").catch(() => [] as string[]);
      for (const p of files) await openPath(p);
    });
  }, [ks]);
  useEffect(() => {
    if (!isTauri) return;
    let un: (() => void) | undefined;
    import("@tauri-apps/api/event").then(async ({ listen }) => {
      un = await listen<string[]>("open-files", async (ev) => {
        for (const p of ev.payload) await openPath(p);
      });
    });
    return () => un?.();
  }, []);

  // drag and drop files onto the window (desktop only: browsers do not expose paths)
  useEffect(() => {
    if (!isTauri) return;
    const off = listenForFiles();
    return () => void off.then((f) => f());
  }, []);

  // warn before closing with unsaved changes: a browser tab, then the desktop window
  useEffect(() => {
    const h = (e: BeforeUnloadEvent) => {
      if (unsavedBoards(useStore.getState().board).length) e.preventDefault();
    };
    window.addEventListener("beforeunload", h);
    return () => window.removeEventListener("beforeunload", h);
  }, []);
  useEffect(() => {
    if (!isTauri) return;
    const off = confirmOnClose(
      () => unsavedBoards(useStore.getState().board),
      () => kernel.call("closing"),
    );
    return () => void off.then((f) => f());
  }, []);

  return (
    <ReactFlowProvider>
      <div className="app">
        <TopBar />
        <TabBar />
        <ErrorBoundary label="board">
          <Board />
        </ErrorBoundary>
        <ErrorBoundary label="side panel" resetKey={selected}>
          <Inspector />
        </ErrorBoundary>
        <StatusBar />
      </div>
      <ErrorBoundary label="dialog" resetKey={dialogKind}>
        <Dialogs />
      </ErrorBoundary>
      <ErrorBoundary label="menu">
        <MenuLayer />
      </ErrorBoundary>
      <ErrorBoundary label="command palette">
        <Palette />
      </ErrorBoundary>
      <Toasts />
      <DropLayer />
      {!hello && (
        <div className="splash">
          <div>
            <img src="/icon.svg" alt="" />
            <div style={{ fontWeight: 600, fontSize: 15, marginBottom: 4 }}>
              <span style={{ color: "var(--st-orange)" }}>Spread</span>
              <span style={{ color: "var(--st-green)" }}>Tables</span>
            </div>
            <div>
              {kmsg?.kind === "error" ? (
                <span style={{ color: "var(--st-danger)", maxWidth: 520, display: "inline-block" }}>{kmsg.text}</span>
              ) : kmsg?.kind === "setup" && ks !== "lost" ? (
                kmsg.text
              ) : ks === "lost"
                ? isTauri
                  ? "The Python kernel did not start. Check that the kernel environment exists (see README)."
                  : "Waiting for the kernel on ws://127.0.0.1:8977 — run `npm run kernel` in app/."
                : "Starting the pandas kernel…"}
            </div>
          </div>
        </div>
      )}
    </ReactFlowProvider>
  );
}
