// Build a Vega-Lite spec from the kernel's plot data. Field names are always the safe
// keys the kernel uses (x, y, series, color, size, count, x0, x1); titles carry real names.
import type { PlotSpec } from "../types";

// colour-blind-safe series palette that avoids the two brand hues (SPEC 10.1)
const SERIES = ["#4e9be6", "#c77ddb", "#e6c84e", "#5bc8c8", "#e66b8f", "#9aa6b2", "#8f7ee6", "#b8d468"];

function tokens(theme: string) {
  const cs = getComputedStyle(document.documentElement);
  const v = (n: string) => cs.getPropertyValue(n).trim();
  return { text: v("--st-text"), muted: v("--st-muted"), line: v("--st-line"), green: v("--st-green"), dark: theme === "dark" };
}

const typeOf = (kind?: string) => (kind === "int" || kind === "float" ? "quantitative" : kind === "date" ? "temporal" : "nominal");

export function buildSpec(d: any, spec: PlotSpec, theme: string) {
  const t = tokens(theme);
  const f = d.fields;
  const config = {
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
    range: { category: SERIES },
    mark: { color: t.green },
  };
  const base = {
    $schema: "https://vega.github.io/schema/vega-lite/v6.json",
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
  if (d.binned) {
    return {
      ...base,
      mark: { type: "bar", cornerRadiusTopLeft: 2, cornerRadiusTopRight: 2, opacity: 0.85 },
      encoding: {
        x: { field: "x0", type: "quantitative", bin: { binned: true }, title: f.x.title },
        x2: { field: "x1" },
        y: { field: "count", type: "quantitative", stack: f.series ? null : "zero", title: "count" },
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
  const logScale = { type: "log", zero: false };
  const enc: any = {
    x: { field: "x", type: xType, title: f.x.title, axis: { labelOverlap: true }, ...(f.x.log && xType === "quantitative" ? { scale: logScale } : {}) },
    y: f.y ? { field: "y", type: "quantitative", title: f.y.title, ...(f.y.log ? { scale: logScale } : {}) } : undefined,
    tooltip: d.mark === "box" ? undefined : tooltip(f.size ? [{ field: "size", title: f.size.title }] : []),
  };
  if (d.mark === "bar" && d.series?.length > 1) enc.xOffset = { field: "series" };
  if (colorEnc) enc.color = colorEnc;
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
    ? [{ name: "brush", select: { type: "interval", encodings: d.mark === "point" && f.y && !(d.series?.length > 1) ? ["x", "y"] : ["x"] } }]
    : [];
  const all = [...(params ?? []), ...brush];
  return { ...base, mark: m, encoding: enc, ...(all.length ? { params: all } : {}) };
}
