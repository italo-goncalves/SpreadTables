// Pan and zoom of a plot card. Every number or date axis reads its range from a signal
// (`dom_<key>`, null: all the data; plotspec.ts), so panels that show the same column
// (facets, a pairs plot) move together.
import type { View } from "vega";

export type Domain = [number, number];
export type Domains = Record<string, Domain>;
/** The signal key of each axis of a panel; null for an axis that cannot zoom (categories). */
export interface Axes {
  x: string | null;
  y: string | null;
}
export interface Panel {
  x: number;
  y: number;
  w: number;
  h: number;
  axes: Axes;
  scales: { x: string; y: string };
  datum: Record<string, unknown>; // the facet values of this panel
}

/** The part of `d` between two fractions of its length, measured along the axis as drawn. */
export function slice(d: Domain, from: number, to: number, log: boolean): Domain {
  const [a, b] = log ? [Math.log(d[0]), Math.log(d[1])] : d;
  const at = (f: number) => (log ? Math.exp(a + (b - a) * f) : a + (b - a) * f);
  const out: Domain = [at(from), at(to)];
  // past the limits of a number there is nothing left to show: stay where we are
  const span = Math.abs(out[1] - out[0]);
  return Number.isFinite(span) && span > 1e-12 * Math.max(Math.abs(out[0]), Math.abs(out[1])) ? out : d;
}

/** Zoom by `factor` (above 1: closer), keeping the point at fraction `at` in place. */
export const zoomed = (d: Domain, factor: number, at: number, log: boolean) => slice(d, at - at / factor, at + (1 - at) / factor, log);

export function panels(view: View, axes: Axes[]): Panel[] {
  const root = (view.scenegraph() as any).root.items[0];
  const out: Panel[] = [];
  for (const m of root.items) {
    const i = /^concat_(\d+)_group$/.exec(m.name ?? "")?.[1];
    if (m.marktype !== "group" || (i === undefined && m.name !== "cell")) continue;
    for (const g of m.items)
      out.push({ x: g.x, y: g.y, w: g.width, h: g.height, axes: axes[Number(i ?? 0)], datum: g.datum ?? {}, scales: i ? { x: `concat_${i}_x`, y: `concat_${i}_y` } : { x: "x", y: "y" } });
  }
  return out.length ? out : [{ x: 0, y: 0, w: view.width(), h: view.height(), axes: axes[0], datum: {}, scales: { x: "x", y: "y" } }];
}

export function current(view: View, scale: string): { d: Domain; log: boolean } {
  const s = view.scale(scale) as any;
  return { d: s.domain().map(Number) as Domain, log: s.type === "log" };
}
