// User preferences, kept in this browser profile / desktop web view (localStorage).
import { create } from "zustand";

export interface Prefs {
  tableFont: number; // px, grid cells and headers
  panelFont: number; // px, right-hand panel
  digits: number; // significant digits shown for decimals
  statsByDefault: boolean; // column statistics strip on new cards
  minimap: boolean;
  snapToGrid: boolean;
  zoomSpeed: number; // 0.5 .. 2
}

export const DEFAULT_PREFS: Prefs = {
  tableFont: 12.5,
  panelFont: 13,
  digits: 6,
  statsByDefault: false,
  minimap: true,
  snapToGrid: false,
  zoomSpeed: 1,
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
