// User preferences, kept in this browser profile / desktop web view (localStorage).
import { create } from "zustand";
import { isTauri } from "./kernel/client";
import { setUiScaleForPixels, UI_SCALES } from "./zoom";

export interface Prefs {
  uiScale: number; // interface size: text and layout of the whole app (zoom.ts UI_SCALES)
  digits: number; // significant digits shown for decimals
  statsByDefault: boolean; // column statistics strip on new cards
  minimap: boolean;
  snapToGrid: boolean;
  zoomSpeed: number; // 0.5 .. 2
  inspectorWidth: number; // px at interface size 100%, the side panel's width
}

/** px, grid cells and headers (the interface size scales it with everything else) */
export const TABLE_FONT = 12.5;

export const DEFAULT_PREFS: Prefs = {
  uiScale: 1,
  digits: 6,
  statsByDefault: false,
  minimap: true,
  snapToGrid: false,
  zoomSpeed: 1,
  inspectorWidth: 320,
};

const KEY = "st-prefs";

function load(): Prefs {
  try {
    return { ...DEFAULT_PREFS, ...JSON.parse(localStorage.getItem(KEY) || "{}") };
  } catch {
    return { ...DEFAULT_PREFS };
  }
}

export const usePrefs = create<Prefs & { setPref: <K extends keyof Prefs>(k: K, v: Prefs[K]) => void; reset: () => void }>((set, get) => ({
  ...load(),
  setPref: (k, v) => {
    set({ [k]: v } as Partial<Prefs>);
    save(get());
  },
  reset: () => {
    set({ ...DEFAULT_PREFS });
    save(get());
  },
}));

/** Apply the interface size: the desktop web view zooms like a browser (text and layout
 *  are laid out again, so they stay sharp); a plain browser gets CSS zoom on the page. */
export function applyUiScale(s: number) {
  setUiScaleForPixels(s);
  if (isTauri) {
    import("@tauri-apps/api/webview").then(({ getCurrentWebview }) => getCurrentWebview().setZoom(s)).catch(() => {});
  } else {
    document.documentElement.style.zoom = s === 1 ? "" : String(s);
  }
}

/** One interface size up or down (the palette's Larger / Smaller interface). */
export function stepUiScale(dir: 1 | -1) {
  const p = usePrefs.getState();
  const i = UI_SCALES.findIndex((s) => s >= p.uiScale - 1e-6);
  const next = UI_SCALES[Math.min(UI_SCALES.length - 1, Math.max(0, (i < 0 ? UI_SCALES.length - 1 : i) + dir))];
  p.setPref("uiScale", next);
}

function save(p: Prefs) {
  try {
    const out: Record<string, unknown> = {};
    for (const k of Object.keys(DEFAULT_PREFS)) out[k] = (p as any)[k];
    localStorage.setItem(KEY, JSON.stringify(out));
  } catch {
    /* ignore */
  }
}

/** Grid metrics derived from the table font size. */
export function gridMetrics(font: number) {
  return {
    rowHeight: Math.round(font * 2.08),
    headerHeight: Math.round(font * 2.7),
    statsHeaderHeight: Math.round(font * 2.7 + 36),
    charW: font * 0.58,
  };
}
