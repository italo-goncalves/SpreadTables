// Build a Vega-Lite spec from the kernel's plot data. Field names are always the safe
// keys the kernel uses (x, y, series, color, size, count, x0, x1); titles carry real names.
import type { PlotSpec } from "../types";
import { placeLabels, type Tip } from "./plotlabels";
import type { Axes, Domain, Domains } from "./plotzoom";

// colour-blind-safe series palette that avoids the two brand hues (SPEC 10.1)
const SERIES = ["#4e9be6", "#c77ddb", "#e6c84e", "#5bc8c8", "#e66b8f", "#9aa6b2", "#8f7ee6", "#b8d468"];

function tokens(theme: string) {
  const cs = getComputedStyle(document.documentElement);
  const v = (n: string) => cs.getPropertyValue(n).trim();
  return { text: v("--st-text"), muted: v("--st-muted"), line: v("--st-line"), green: v("--st-green"), surface: v("--st-surface"), dark: theme === "dark" };
}
type Tokens = ReturnType<typeof tokens>;

interface Size {
  w: number;
  h: number;
}
/** What the card needs to know about a chart: the zoom axes of each panel and, for a chart of
 *  several panels, their grid (Vega-Lite cannot fit those to a card, so the card sizes them). */
export interface ChartInfo {
  axes: Axes[];
  grid?: { cols: number; rows: number; cell: Size };
  unlabelled?: number; // loading arrows without room for their name
  /** PCA: the loading arrows of each panel, fitted to the ranges it shows. */
  arrows?: (doms: Domains) => Record<string, any[]>;
}

const typeOf = (kind?: string) => (kind === "int" || kind === "float" ? "quantitative" : kind === "date" ? "temporal" : "nominal");

const FACETS = ["fcol", "frow", "fwrap"] as const;

/** The chart for `d` in a space of `size` px, showing the ranges `doms`. `cell`: the panel
 *  size to use instead of the first estimate. */
export function buildSpec(d: any, spec: PlotSpec, theme: string, size: Size, doms: Domains = {}, cell?: Size): { spec: any; info: ChartInfo } {
  const t = tokens(theme);
  if (d.mark === "pairs" || d.mark === "pca") return pairs(d, spec, t, size, doms, cell);
  const unit = unitSpec(d, spec, t);
  const axes = zoomAxes(unit);
  const params = domainParams([axes], doms);
  const f = d.fields;
  if (!FACETS.some((k) => f[k])) return { spec: { ...unit, params: [...params, ...(unit.params ?? [])] }, info: { axes: [axes] } };

  const n = (k: string) => f[k]?.values.length ?? 1;
  const cols = f.fwrap ? Math.min(n("fwrap"), Math.max(1, Math.round(Math.sqrt((n("fwrap") * size.w) / size.h)))) : n("fcol");
  const rows = f.fwrap ? Math.ceil(n("fwrap") / cols) : n("frow");
  const c = cell ?? { w: (size.w - 70) / cols - 20, h: (size.h - 80) / rows - 20 };
  const px = { width: Math.max(MIN_CELL, Math.floor(c.w)), height: Math.max(MIN_CELL, Math.floor(c.h)) };
  const facet = (k: string) => ({
    field: k,
    type: "nominal",
    title: f[k].title,
    sort: f[k].values,
    header: { labelExpr: "isValid(datum.value) ? datum.label : '(missing)'", labelLimit: k === "frow" ? px.height : px.width },
  });
  const { $schema, data, config, width: _w, height: _h, autosize: _a, ...inner } = unit;
  return {
    spec: {
      $schema,
      data,
      config: panelConfig(config),
      params,
      facet: f.fwrap ? facet("fwrap") : { ...(f.fcol ? { column: facet("fcol") } : {}), ...(f.frow ? { row: facet("frow") } : {}) },
      ...(f.fwrap ? { columns: cols } : {}),
      spacing: 10,
      spec: { ...inner, ...px },
    },
    info: { axes: [axes], grid: { cols, rows, cell: { w: px.width, h: px.height } } },
  };
}

const MIN_CELL = 40;
/** Several panels: the legend goes above them, where it takes no width from any. */
const panelConfig = (config: any) => ({ ...config, legend: { ...config.legend, orient: "top" } });

/** One signal per zoom axis, null while it shows all its data. */
function domainParams(axes: Axes[], doms: Domains) {
  const keys = new Set(axes.flatMap((a) => [a.x, a.y]).filter(Boolean) as string[]);
  return [...keys].map((k) => ({ name: `dom_${k}`, value: doms[k] ?? null }));
}

/** Let the number and date axes of a chart follow their range signals (in place), and keep
 *  its marks inside the panel when zoomed in. */
function zoomAxes(unit: any): Axes {
  const axes: Axes = { x: null, y: null };
  for (const v of [unit, ...(unit.layer ?? [])]) {
    if (v.mark) v.mark = { ...(typeof v.mark === "string" ? { type: v.mark } : v.mark), clip: true };
    for (const ch of ["x", "y"] as const) {
      const e = v.encoding?.[ch];
      if (e?.type !== "quantitative" && e?.type !== "temporal") continue;
      v.encoding[ch] = { ...e, scale: { ...e.scale, domainRaw: { expr: `dom_${ch}` } } };
      axes[ch] = ch;
    }
  }
  return axes;
}

/** The range of a pairs-plot column, with a small margin so no point sits on the frame. */
function extent(rows: any[], key: string, hist: any[] | undefined, log: boolean): Domain {
  let lo = hist?.length ? hist[0].x0 : Infinity;
  let hi = hist?.length ? hist[hist.length - 1].x1 : -Infinity;
  for (const r of rows) {
    const v = r[key];
    if (v === null || v === undefined) continue;
    if (v < lo) lo = v;
    if (v > hi) hi = v;
  }
  if (lo > hi) return [log ? 0.1 : 0, 1];
  if (log) {
    const m = (hi / lo) ** 0.05 || 1;
    return m > 1 ? [lo / m, hi * m] : [lo / 2, hi * 2];
  }
  const m = (hi - lo) * 0.05 || 1;
  return [lo - m, hi + m];
}

/** The lower triangle of all pairs. A pairs plot has each column's histogram on the diagonal;
 *  a PCA plot has no diagonal, and draws the loadings over the scores as arrows. */
function pairs(d: any, spec: PlotSpec, t: Tokens, size: Size, doms: Domains, cell?: Size): { spec: any; info: ChartInfo } {
  const pca = d.mark === "pca";
  const vars = d.vars as { title: string; log: boolean; hist?: any[] }[];
  const n = pca ? vars.length - 1 : vars.length;
  const c = cell ?? { w: (size.w - 60) / n - 8, h: (size.h - 60) / n - 8 };
  const px = { width: Math.max(MIN_CELL, Math.floor(c.w)), height: Math.max(MIN_CELL, Math.floor(c.h)) };
  const ext = vars.map((v, i) => extent(d.rows, `v${i}`, v.hist, v.log));
  const color = d.fields.color;
  const axes: Axes[] = [];
  const concat: any[] = [];
  const arrowsOf: Record<string, (doms: Domains) => ReturnType<typeof loadingArrows>> = {};
  for (let r = 0; r < n; r++)
    for (let j = 0; j < n; j++) {
      const i = pca ? r + 1 : r;
      if (j > r) {
        // an empty cell keeps the grid aligned
        axes.push({ x: null, y: null });
        concat.push({ ...px, data: { values: [{}] }, mark: { type: "point", opacity: 0 } });
        continue;
      }
      const outer = (show: boolean, title: string) => ({ title: show ? title : null, axis: show ? { labelOverlap: true, tickCount: 4, titleLimit: 0 } : { labels: false, ticks: false, tickCount: 4 } });
      const enc = (k: number, field: string, show: boolean) => ({
        field,
        type: "quantitative",
        ...outer(show, vars[k].title),
        scale: { type: vars[k].log ? "log" : "linear", domain: ext[k], nice: false, domainRaw: { expr: `dom_v${k}` } },
      });
      if (i === j) {
        axes.push({ x: `v${j}`, y: null });
        concat.push({
          ...px,
          data: { values: vars[j].hist },
          mark: { type: "bar", clip: true, color: t.muted, opacity: 0.6 },
          encoding: {
            x: { ...enc(j, "x0", r === n - 1), bin: { binned: true } },
            x2: { field: "x1" },
            y: { field: "count", type: "quantitative", axis: null },
            tooltip: [{ field: "x0", title: "from", format: ",.4~g" }, { field: "x1", title: "to", format: ",.4~g" }, { field: "count" }],
          },
        });
        continue;
      }
      axes.push({ x: `v${j}`, y: `v${i}` });
      const x = (field: string) => enc(j, field, r === n - 1);
      const y = (field: string) => enc(i, field, j === 0);
      const points = {
        mark: { type: "point", filled: true, opacity: pca ? 0.5 : 0.6, size: n > 3 ? 10 : 18, clip: true },
        params: [{ name: "brush", select: { type: "interval", zoom: false, resolve: "global" } }],
        encoding: {
          x: x(`v${j}`),
          y: y(`v${i}`),
          ...(color ? { color: { field: "color", type: typeOf(color.kind), title: color.title } } : {}),
          tooltip: [{ field: `v${j}`, title: vars[j].title, format: ",.4~g" }, { field: `v${i}`, title: vars[i].title, format: ",.4~g" }, ...(color ? [{ field: "color", title: color.title }] : [])],
        },
      };
      if (!pca || spec.arrows === false) {
        concat.push({ ...px, ...points });
        continue;
      }
      const data = { name: `arrows_${concat.length}` };
      arrowsOf[data.name] = (now) => {
        // fitted to what the panel shows; none when their origin is out of view
        const [dx, dy] = [now[`v${j}`] ?? ext[j], now[`v${i}`] ?? ext[i]];
        return [dx, dy].every(([lo, hi]) => lo < 0 && hi > 0) ? loadingArrows(d.loadings, j, i, dx, dy, px.width, px.height) : [];
      };
      const xy = { x: x("x"), y: y("y") };
      const tip = [{ field: "name", title: "column" }, { field: "lx", title: `loading on PC${j + 1}`, format: ".3f" }, { field: "ly", title: `loading on PC${i + 1}`, format: ".3f" }];
      const text = { type: "text", clip: true, fontSize: 11, fontWeight: 600, baseline: "middle", align: { expr: "datum.align" }, dx: { expr: "datum.dx" }, dy: { expr: "datum.dy" } };
      const labels = { data, transform: [{ filter: "datum.label !== null" }], encoding: { ...xy, text: { field: "label" } } };
      concat.push({
        ...px,
        layer: [
          points,
          { data, mark: { type: "rule", clip: true, color: t.text, strokeWidth: 1.4 }, encoding: { x: x("o"), y: y("o"), x2: { field: "x" }, y2: { field: "y" } } },
          { data, mark: { type: "point", shape: "triangle", filled: true, clip: true, color: t.text, opacity: 1, size: 45, angle: { expr: "datum.angle" } }, encoding: xy },
          // the panel's colour behind each name keeps it readable over the points
          { ...labels, mark: { ...text, stroke: t.surface, strokeWidth: 4, strokeJoin: "round", color: t.surface } },
          { ...labels, mark: { ...text, color: t.text } },
          // a wide, invisible line makes a thin arrow easy to point at
          { data, mark: { type: "rule", clip: true, opacity: 0, strokeWidth: 10 }, encoding: { x: x("o"), y: y("o"), x2: { field: "x" }, y2: { field: "y" }, tooltip: tip } },
        ],
      });
    }
  const arrows = (now: Domains) => Object.fromEntries(Object.entries(arrowsOf).map(([name, f]) => [name, f(now)]));
  const datasets = arrows(doms);
  const unlabelled = Object.values(datasets).flat().filter((a) => a.label === null).length;
  return {
    spec: {
      $schema: SCHEMA,
      data: { values: d.rows },
      datasets,
      config: panelConfig(configFor(t)),
      params: domainParams(axes, doms),
      columns: n,
      spacing: 8,
      concat,
    },
    info: { axes, grid: { cols: n, rows: n, cell: { w: px.width, h: px.height } }, unlabelled, arrows },
  };
}

/** Loadings as arrows from the origin, all scaled by one factor so that they fill the panel. */
function loadingArrows(loadings: { name: string; v: number[] }[], j: number, i: number, dx: Domain, dy: Domain, w: number, h: number) {
  const room = (v: number, d: Domain) => (v === 0 ? Infinity : (v > 0 ? d[1] : d[0]) / v);
  const scale = 0.8 * Math.min(...loadings.map((l) => Math.min(room(l.v[j], dx), room(l.v[i], dy))));
  const k = Number.isFinite(scale) ? scale : 0;
  const at = (x: number, y: number) => ({ x: ((x - dx[0]) / (dx[1] - dx[0])) * w, y: (1 - (y - dy[0]) / (dy[1] - dy[0])) * h });
  const zero = at(0, 0);
  const tips: Tip[] = loadings.map((l) => {
    const p = at(l.v[j] * k, l.v[i] * k);
    return { ...p, dx: p.x - zero.x, dy: p.y - zero.y, text: l.name };
  });
  const longest = Math.max(...tips.map((p) => Math.hypot(p.dx, p.dy)));
  // a column that hardly loads here is a stub at the origin: its name would only be in the way
  const named = tips.map((p) => Math.hypot(p.dx, p.dy) > 0.12 * longest);
  const placed = placeLabels(tips.filter((_, m) => named[m]), w, h);
  return loadings.map((l, m) => {
    const lab = named[m] ? placed[named.slice(0, m).filter(Boolean).length] : null;
    return {
      o: 0, x: l.v[j] * k, y: l.v[i] * k, name: l.name, lx: l.v[j], ly: l.v[i],
      angle: (Math.atan2(tips[m].dx, -tips[m].dy) * 180) / Math.PI,
      label: lab?.text ?? null, align: lab?.align ?? "left", dx: lab?.dx ?? 0, dy: lab?.dy ?? 0,
    };
  });
}

const SCHEMA = "https://vega.github.io/schema/vega-lite/v6.json";

function configFor(t: Tokens) {
  return {
    background: "transparent",
    font: "Inter, system-ui, sans-serif",
    view: { stroke: null },
    axis: {
      labelColor: t.muted,
      titleColor: t.muted,
      gridColor: t.line,
      domainColor: t.line,
      tickColor: t.line,
      labelFontSize: 11,
      titleFontSize: 11,
      titleFontWeight: 600,
    },
    legend: { labelColor: t.text, titleColor: t.muted, labelFontSize: 11, titleFontSize: 11 },
    header: { labelColor: t.text, titleColor: t.muted, labelFontSize: 11, titleFontSize: 11, titleFontWeight: 600 },
    range: { category: SERIES },
    mark: { color: t.green },
    boxplot: { rule: { color: t.muted }, outliers: { size: 20 } },
  };
}

function unitSpec(d: any, spec: PlotSpec, t: Tokens): any {
  const f = d.fields;
  const config = configFor(t);
  const base = {
    $schema: SCHEMA,
    width: "container",
    height: "container",
    autosize: { type: "fit", contains: "padding" },
    data: { values: d.rows },
    config,
  } as any;
  const colorEnc =
    f.series && d.series?.length > 1
      ? { field: "series", type: "nominal", title: null }
      : f.color
        ? { field: "color", type: typeOf(f.color.kind), title: f.color.title }
        : undefined;
  const tooltip = (extra: any[] = []) => [
    { field: "x", type: typeOf(f.x.kind), title: f.x.title },
    ...(f.y ? [{ field: "y", type: "quantitative", title: f.y.title, format: ",.4~g" }] : []),
    ...(colorEnc ? [{ field: colorEnc.field, title: colorEnc.title ?? "series" }] : []),
    ...extra,
  ];

  // a fit table's plots (SPEC 17.8): the histogram with the best fitted densities, a Q–Q plot
  if (d.mark === "fit") {
    return {
      ...base,
      data: undefined,
      layer: [
        {
          data: { values: d.rows },
          mark: { type: "bar", opacity: 0.45, color: t.muted },
          encoding: {
            x: { field: "x0", type: "quantitative", bin: { binned: true }, title: f.x.title },
            x2: { field: "x1" },
            y: { field: "density", type: "quantitative", title: "density" },
            tooltip: [{ field: "x0", title: "from", format: ",.4~g" }, { field: "x1", title: "to", format: ",.4~g" }, { field: "density", format: ",.4~g" }],
          },
        },
        {
          data: { values: d.curves },
          mark: { type: "line", strokeWidth: 2 },
          encoding: {
            x: { field: "x", type: "quantitative" },
            y: { field: "y", type: "quantitative" },
            color: { field: "family", type: "nominal", title: "fitted", sort: d.families },
            tooltip: [{ field: "family" }, { field: "x", format: ",.4~g" }, { field: "y", title: "density", format: ",.4~g" }],
          },
        },
      ],
    };
  }
  if (d.mark === "qq") {
    const xs = d.rows.map((r: any) => r.x);
    const lo = Math.min(...xs, ...d.rows.map((r: any) => r.y));
    const hi = Math.max(...xs, ...d.rows.map((r: any) => r.y));
    return {
      ...base,
      data: undefined,
      layer: [
        {
          data: { values: [{ x: lo, y: lo }, { x: hi, y: hi }] },
          mark: { type: "line", color: t.muted, strokeDash: [4, 4] },
          encoding: { x: { field: "x", type: "quantitative" }, y: { field: "y", type: "quantitative" } },
        },
        {
          data: { values: d.rows },
          mark: { type: "point", filled: true, size: 22, opacity: 0.7 },
          encoding: {
            x: { field: "x", type: "quantitative", title: f.x.title, scale: { zero: false } },
            y: { field: "y", type: "quantitative", title: f.y.title, scale: { zero: false } },
            tooltip: [{ field: "x", title: f.x.title, format: ",.4~g" }, { field: "y", title: f.y.title, format: ",.4~g" }],
          },
        },
      ],
    };
  }
  const logScale = { type: "log" };
  // bars and areas have no zero to stand on where the axis is logarithmic: they start below the smallest value
  const onLog = (key: string) => {
    const lo = d.rows.reduce((m: number, r: any) => (r[key] > 0 && r[key] < m ? r[key] : m), Infinity) / 2;
    return Number.isFinite(lo) ? { y: { scale: { ...logScale, domainMin: lo }, stack: null }, y2: { datum: lo } } : null;
  };
  if (d.binned) {
    const log = f.y?.log ? onLog("count") : null;
    return {
      ...base,
      ...(log ? { transform: [{ filter: "datum.count > 0" }] } : {}),
      mark: { type: "bar", cornerRadiusTopLeft: 2, cornerRadiusTopRight: 2, opacity: 0.85 },
      encoding: {
        x: { field: "x0", type: "quantitative", bin: { binned: true }, title: f.x.title, ...(f.x.log ? { scale: logScale } : {}) },
        x2: { field: "x1" },
        y: { field: "count", type: "quantitative", stack: f.series ? null : "zero", title: "count", ...log?.y },
        ...(log ? { y2: log.y2 } : {}),
        ...(f.series ? { color: { field: "series", type: "nominal", title: f.series.title } } : {}),
        tooltip: [{ field: "x0", title: "from", format: ",.4~g" }, { field: "x1", title: "to", format: ",.4~g" }, { field: "count" }, ...(f.series ? [{ field: "series", title: f.series.title }] : [])],
      },
      ...(f.series ? { mark: { type: "bar", opacity: 0.55 } } : {}),
    };
  }
  if (d.mark === "heatmap") {
    return {
      ...base,
      mark: "rect",
      encoding: {
        x: { field: "x", type: "ordinal", title: f.x.title, sort: "ascending", axis: { labelOverlap: true } },
        y: { field: "y", type: "ordinal", title: f.y?.title, sort: "descending", axis: { labelOverlap: true } },
        color: { field: "count", type: "quantitative", scale: { scheme: t.dark ? "greens" : "greens" }, title: "count" },
        tooltip: [{ field: "x", title: f.x.title }, { field: "y", title: f.y?.title }, { field: "count" }],
      },
    };
  }
  const mark = d.mark === "point" ? { type: "point", filled: true, opacity: 0.65, size: 28 } : d.mark === "box" ? { type: "boxplot", extent: 1.5 } : { type: d.mark, ...(d.mark === "line" ? { point: false, strokeWidth: 2 } : {}), ...(d.mark === "bar" ? { cornerRadiusTopLeft: 2, cornerRadiusTopRight: 2 } : {}), ...(d.mark === "area" ? { opacity: 0.6 } : {}) };
  const xType = d.mark === "bar" || d.mark === "box" ? (f.x.kind === "date" ? "temporal" : "nominal") : typeOf(f.x.kind);
  // only lengths need to start at zero; positions use the room for the data
  const scaleOf = (log?: boolean) => (log ? { scale: logScale } : d.mark === "bar" || d.mark === "area" ? {} : { scale: { zero: false } });
  const enc: any = {
    x: { field: "x", type: xType, title: f.x.title, axis: { labelOverlap: true }, ...(xType === "quantitative" ? scaleOf(f.x.log) : {}) },
    y: f.y ? { field: "y", type: "quantitative", title: f.y.title, ...scaleOf(f.y.log) } : undefined,
    tooltip: d.mark === "box" ? undefined : tooltip(f.size ? [{ field: "size", title: f.size.title }] : []),
  };
  if (d.mark === "bar" && d.series?.length > 1) enc.xOffset = { field: "series" };
  if (colorEnc) enc.color = colorEnc;
  if ((d.mark === "bar" || d.mark === "area") && f.y?.log) {
    const log = onLog("y");
    if (log) Object.assign(enc, { y: { ...enc.y, ...log.y }, y2: log.y2 });
    // stacked lengths mean nothing on a log axis: colours stand side by side
    if (d.mark === "bar" && colorEnc) enc.xOffset = { field: colorEnc.field };
  }
  // hovering a series (mark or legend entry) selects it: the board highlights its column
  const multi = colorEnc?.field === "series" && d.mark !== "box"; // box plots cannot carry a point selection
  const params = multi
    ? [{ name: "hl", select: { type: "point", fields: ["series"], on: "pointerover", clear: "pointerout" }, bind: { legend: "pointerover" } }]
    : undefined;
  if (multi) enc.opacity = { condition: { param: "hl", value: 1, empty: true }, value: 0.2 };
  if (f.size && d.mark === "point") enc.size = { field: "size", type: "quantitative", title: f.size.title };
  if (d.mark === "box" && !f.y) {
    enc.y = enc.x;
    enc.y.type = "quantitative";
    Object.assign(enc.y, scaleOf(f.x.log));
    delete enc.x;
  }
  // line plots: some series drawn as points only (measured data next to fitted curves)
  const pointNames = d.mark === "line" && d.series?.length > 1
    ? (d.series as { name: string; col: string }[]).filter((x) => spec.points?.includes(x.col)).map((x) => x.name)
    : [];
  if (pointNames.length) {
    const lineNames = (d.series as { name: string }[]).map((x) => x.name).filter((n) => !pointNames.includes(n));
    return {
      ...base,
      encoding: enc,
      layer: [
        ...(lineNames.length
          ? [{ mark: { ...mark, point: false }, transform: [{ filter: { field: "series", oneOf: lineNames } }], ...(params ? { params } : {}) }]
          : []),
        { mark: { type: "point", filled: true, size: 46, opacity: 1 }, transform: [{ filter: { field: "series", oneOf: pointNames } }, { filter: "isValid(datum.y)" }], ...(params && !lineNames.length ? { params } : {}) },
      ],
    };
  }
  const m: any = multi && d.mark === "line" ? { ...mark, point: { size: 24, filled: true } } : mark;
  // dragging a box selects points (a Linked filter on the plot's table, SPEC 17.4)
  const brushable = d.mark === "point" || d.mark === "line" || d.mark === "area";
  const brush = brushable
    ? [{ name: "brush", select: { type: "interval", zoom: false, encodings: d.mark === "point" && f.y && !(d.series?.length > 1) ? ["x", "y"] : ["x"] } }]
    : [];
  const all = [...(params ?? []), ...brush];
  return { ...base, mark: m, encoding: enc, ...(all.length ? { params: all } : {}) };
}
