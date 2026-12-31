// A plot card's toolbar, and the pointer and keyboard work behind it: pan, zoom, fit.
import { useEffect, useRef, type RefObject } from "react";
import type { View } from "vega";
import { I } from "./icons";
import { current, panels, slice, zoomed, type Axes, type Domain, type Domains, type Panel } from "./plotzoom";

export type PlotMode = "select" | "pan" | "box";
const STEP = 1.4; // one press of zoom in or out

/** What the card shares with its toolbar: the drawn chart and the ranges it shows. */
export interface PlotHandle {
  view: View | null;
  axes: Axes[];
  doms: Domains;
  /** PCA: the loading arrows, refitted to the ranges shown. */
  arrows?: (doms: Domains) => Record<string, any[]>;
}

const canZoom = (axes: Axes[]) => axes.some((a) => a.x || a.y);

function apply(h: PlotHandle, next: Record<string, Domain | null>) {
  if (!h.view) return;
  for (const [k, d] of Object.entries(next)) {
    if (d) h.doms[k] = d;
    else delete h.doms[k];
    h.view.signal(`dom_${k}`, d);
  }
  for (const [name, rows] of Object.entries(h.arrows?.(h.doms) ?? {})) h.view.data(name, rows);
  h.view.runAsync();
}

/** New ranges for the axes of `ps`, from each axis' range and the direction it runs in. */
function change(h: PlotHandle, ps: Panel[], f: (d: Domain, log: boolean, ch: "x" | "y") => Domain) {
  const next: Record<string, Domain> = {};
  for (const p of ps)
    for (const ch of ["x", "y"] as const) {
      const k = p.axes[ch];
      if (!k || next[k] || !h.view) continue;
      const { d, log } = current(h.view, p.scales[ch]);
      next[k] = f(d, log, ch);
    }
  apply(h, next);
}

const all = (h: PlotHandle) => (h.view ? panels(h.view, h.axes) : []);
export const zoomPlot = (h: PlotHandle, factor: number) => change(h, all(h), (d, log) => zoomed(d, factor, 0.5, log));
export const fitPlot = (h: PlotHandle) => apply(h, Object.fromEntries(h.axes.flatMap((a) => [a.x, a.y]).filter(Boolean).map((k) => [k, null])));

/** The panel under the pointer and where in it, in the chart's own px (the board's zoom taken out). */
export function locate(h: PlotHandle, host: HTMLElement, e: { clientX: number; clientY: number }): { p: Panel; x: number; y: number; k: number } | null {
  const canvas = host.querySelector("canvas");
  if (!h.view || !canvas) return null;
  const r = canvas.getBoundingClientRect();
  const k = r.width / parseFloat(canvas.style.width) || 1;
  const [ox, oy] = h.view.origin();
  const x = (e.clientX - r.left) / k - ox;
  const y = (e.clientY - r.top) / k - oy;
  const p = all(h).find((q) => x >= q.x && x <= q.x + q.w && y >= q.y && y <= q.y + q.h);
  return p ? { p, x: x - p.x, y: y - p.y, k } : null;
}

/** Wheel zoom in every mode; dragging pans or marks a box to zoom to, or is left to the chart
 *  (selecting). Listens before the chart does, so a pan never selects. */
export function usePlotPointer(host: RefObject<HTMLDivElement | null>, handle: RefObject<PlotHandle>, mode: PlotMode, ready: boolean) {
  const modeRef = useRef(mode);
  modeRef.current = mode;
  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const h = handle.current!;
    const wheel = (e: WheelEvent) => {
      if (e.ctrlKey || e.metaKey) return; // the board's own zoom
      const at = locate(h, el, e);
      if (!at || !(at.p.axes.x || at.p.axes.y)) return;
      e.preventDefault();
      e.stopPropagation();
      const factor = Math.exp(-Math.max(-100, Math.min(100, e.deltaMode ? e.deltaY * 33 : e.deltaY)) * 0.002);
      change(h, [at.p], (d, log, ch) => zoomed(d, factor, ch === "x" ? at.x / at.p.w : 1 - at.y / at.p.h, log));
    };
    const down = (e: PointerEvent) => {
      if (modeRef.current === "select" || e.button !== 0) return;
      const at = locate(h, el, e);
      if (!at) return;
      e.stopPropagation();
      const { p, k } = at;
      const start: Domains = {};
      const logs: Record<string, boolean> = {};
      for (const ch of ["x", "y"] as const) {
        const key = p.axes[ch];
        if (key) ({ d: start[key], log: logs[key] } = current(h.view!, p.scales[ch]));
      }
      const box = modeRef.current === "box" ? document.createElement("div") : null;
      if (box) {
        box.className = "plot-box";
        el.appendChild(box);
      }
      const r = el.getBoundingClientRect();
      // an axis that cannot zoom spans the whole panel
      const span = (ev: PointerEvent) => {
        const cut = (v: number, m: number) => Math.min(m, Math.max(0, v));
        const x = cut(at.x + (ev.clientX - e.clientX) / k, p.w);
        const y = cut(at.y + (ev.clientY - e.clientY) / k, p.h);
        return { x: p.axes.x ? [Math.min(x, at.x), Math.max(x, at.x)] : [0, p.w], y: p.axes.y ? [Math.min(y, at.y), Math.max(y, at.y)] : [0, p.h] };
      };
      const move = (ev: PointerEvent) => {
        ev.stopPropagation();
        if (!box) {
          const dx = (ev.clientX - e.clientX) / k / p.w;
          const dy = (ev.clientY - e.clientY) / k / p.h;
          apply(h, {
            ...(p.axes.x ? { [p.axes.x]: slice(start[p.axes.x], -dx, 1 - dx, logs[p.axes.x]) } : {}),
            ...(p.axes.y ? { [p.axes.y]: slice(start[p.axes.y], dy, 1 + dy, logs[p.axes.y]) } : {}),
          });
          return;
        }
        const s = span(ev);
        const left = (e.clientX - r.left) / k - at.x + el.scrollLeft;
        const top = (e.clientY - r.top) / k - at.y + el.scrollTop;
        Object.assign(box.style, { left: `${left + s.x[0]}px`, top: `${top + s.y[0]}px`, width: `${s.x[1] - s.x[0]}px`, height: `${s.y[1] - s.y[0]}px` });
      };
      const up = (ev: PointerEvent) => {
        window.removeEventListener("pointermove", move, true);
        window.removeEventListener("pointerup", up, true);
        window.removeEventListener("pointercancel", up, true);
        box?.remove();
        if (!box || ev.type === "pointercancel") return;
        const s = span(ev);
        if ((p.axes.x && s.x[1] - s.x[0] < 5) || (p.axes.y && s.y[1] - s.y[0] < 5)) return; // a click, not a box
        apply(h, {
          ...(p.axes.x ? { [p.axes.x]: slice(start[p.axes.x], s.x[0] / p.w, s.x[1] / p.w, logs[p.axes.x]) } : {}),
          ...(p.axes.y ? { [p.axes.y]: slice(start[p.axes.y], 1 - s.y[1] / p.h, 1 - s.y[0] / p.h, logs[p.axes.y]) } : {}),
        });
      };
      window.addEventListener("pointermove", move, true);
      window.addEventListener("pointerup", up, true);
      window.addEventListener("pointercancel", up, true);
    };
    // the click that ends a drag selects nothing; a double click shows everything again
    const click = (e: MouseEvent) => modeRef.current !== "select" && e.stopPropagation();
    const dbl = (e: MouseEvent) => {
      if (modeRef.current === "select") return;
      e.stopPropagation();
      fitPlot(h);
    };
    const key = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const pan = (x: number, y: number) => change(h, all(h), (d, log, ch) => slice(d, ch === "x" ? x : y, 1 + (ch === "x" ? x : y), log));
      const run: Record<string, () => void> = {
        ArrowLeft: () => pan(-0.1, 0),
        ArrowRight: () => pan(0.1, 0),
        ArrowUp: () => pan(0, 0.1),
        ArrowDown: () => pan(0, -0.1),
        "+": () => zoomPlot(h, STEP),
        "=": () => zoomPlot(h, STEP),
        "-": () => zoomPlot(h, 1 / STEP),
        "0": () => fitPlot(h),
      };
      if (!run[e.key]) return;
      e.preventDefault();
      e.stopPropagation(); // arrow keys would move the card
      run[e.key]();
    };
    el.addEventListener("wheel", wheel, { capture: true, passive: false });
    el.addEventListener("pointerdown", down, true);
    el.addEventListener("click", click, true);
    el.addEventListener("dblclick", dbl, true);
    el.addEventListener("keydown", key);
    return () => {
      el.removeEventListener("wheel", wheel, true);
      el.removeEventListener("pointerdown", down, true);
      el.removeEventListener("click", click, true);
      el.removeEventListener("dblclick", dbl, true);
      el.removeEventListener("keydown", key);
    };
  }, [ready]);
}

export function PlotBar({ handle, axes, mode, setMode, selects }: { handle: RefObject<PlotHandle>; axes: Axes[]; mode: PlotMode; setMode: (m: PlotMode) => void; selects: boolean }) {
  const ok = canZoom(axes);
  const why = ok ? "" : " (this plot has no number or date axis)";
  const modes: [PlotMode, string, () => JSX.Element, boolean][] = [
    ["select", selects ? "Select: drag over points, or click a bar, to filter the table" : "Point at marks to read them", () => <I.pointer />, true],
    ["pan", `Pan: drag to move, double-click to fit${why}`, () => <I.hand />, ok],
    ["box", `Zoom to a box: drag around what to see${why}`, () => <I.zoomBox />, ok],
  ];
  return (
    <div className="format-bar nodrag" role="toolbar" aria-label="Plot tools" onMouseDown={(e) => e.stopPropagation()}>
      {modes.map(([m, title, Icon, on]) => (
        <button key={m} className={`btn icon${mode === m ? " on" : ""}`} aria-pressed={mode === m} aria-label={title} title={title} disabled={!on} onClick={() => setMode(m)}>
          <Icon />
        </button>
      ))}
      <span className="sep" />
      <button className="btn icon" title={`Zoom in (wheel, or + on the plot)${why}`} aria-label="Zoom in" disabled={!ok} onClick={() => zoomPlot(handle.current!, STEP)}>
        <I.zoomIn />
      </button>
      <button className="btn icon" title={`Zoom out (wheel, or − on the plot)${why}`} aria-label="Zoom out" disabled={!ok} onClick={() => zoomPlot(handle.current!, 1 / STEP)}>
        <I.zoomOut />
      </button>
      <button className="btn icon" title={`Fit to the data (0 on the plot)${why}`} aria-label="Fit to the data" disabled={!ok} onClick={() => fitPlot(handle.current!)}>
        <I.fit />
      </button>
    </div>
  );
}
