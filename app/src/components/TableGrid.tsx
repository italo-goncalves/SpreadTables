import DataEditor, {
  CompactSelection,
  DataEditorRef,
  GridCell,
  GridCellKind,
  GridColumn,
  GridColumnIcon,
  GridSelection,
  Item,
  Rectangle,
  Theme,
} from "@glideapps/glide-data-grid";
import "@glideapps/glide-data-grid/dist/index.css";
import { tableFromIPC } from "apache-arrow";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { kernel } from "../kernel/client";
import { gridMetrics, TABLE_FONT, usePrefs } from "../prefs";
import { cmd, MenuItem, statsOn, trackBusy, useStore } from "../store";
import type { ColumnMeta, TableMeta } from "../types";
import { nextSort } from "../view";
import { nearestLevel } from "../zoom";
import { useViewportStore as useFlowStore } from "@xyflow/react";
import { currentCell, matcher, openFind, useFind, useGoto } from "./FindBar";
import { ChoiceEditor } from "./ChoiceEditor";
import { columnMenu, rowMenu } from "./menus";

const BLOCK = 200;

interface Row {
  label: number;
  cells: Record<string, string | null>;
  bg?: Record<string, string>;
  bar?: Record<string, [number, string]>;
}

interface Cache {
  key: string;
  blocks: Map<number, Row[]>;
  pending: Set<number>;
  stale?: Map<number, Row[]>; // rows of the previous version, shown until the new ones arrive
}

const caches = new Map<string, Cache>();
// widths fitted to the content of the first rows, per card and column (until the user resizes)
const autoWidths = new Map<string, Record<string, number>>();

function fitWidths(cardId: string, cols: ColumnMeta[], rows: Row[]) {
  const cw = gridMetrics(TABLE_FONT).charW;
  const w = autoWidths.get(cardId) ?? {};
  let changed = false;
  for (const c of cols) {
    if (w[c.id]) continue;
    let mx = c.name.length * cw * 1.05 + 44;
    for (const r of rows.slice(0, 120)) {
      const v = r.cells[c.id];
      if (v) mx = Math.max(mx, v.length * cw + 18);
    }
    w[c.id] = Math.round(Math.min(cw * 40, Math.max(64, mx)));
    changed = true;
  }
  if (changed) autoWidths.set(cardId, { ...w });
  return changed;
}
const summaries = new Map<string, { version: number; data: Record<string, any> }>();

export function viewKey(m: TableMeta) {
  return `${m.epoch}|${usePrefs.getState().digits}|${m.version}|${JSON.stringify(m.view.sort)}|${JSON.stringify(m.view.filters)}|${m.view.rows?.text ?? ""}|${JSON.stringify(m.view.formats)}|${JSON.stringify(m.view.numfmt ?? {})}`;
}

let lastEpoch = "";

function getCache(m: TableMeta): Cache {
  if (m.epoch !== lastEpoch) {
    // a different board: card ids and versions start over, so drop everything
    lastEpoch = m.epoch;
    caches.clear();
    autoWidths.clear();
    summaries.clear();
  }
  const key = viewKey(m);
  let c = caches.get(m.id);
  if (!c || c.key !== key) {
    // keep stale rows visible until the new ones arrive (no flicker)
    c = { key, blocks: new Map(), pending: new Set(), stale: c ? new Map([...(c.stale ?? []), ...c.blocks]) : undefined };
    caches.set(m.id, c);
  }
  return c;
}

export function rowAt(cardId: string, r: number): Row | undefined {
  const c = caches.get(cardId);
  const b = Math.floor(r / BLOCK);
  return (c?.blocks.get(b) ?? c?.stale?.get(b))?.[r % BLOCK];
}

function readTheme(font: number): Partial<Theme> {
  const cs = getComputedStyle(document.documentElement);
  const v = (n: string) => cs.getPropertyValue(n).trim();
  return {
    accentColor: v("--st-green"),
    accentLight: v("--st-green-chip"),
    accentFg: v("--st-bg"),
    textDark: v("--st-text"),
    textMedium: v("--st-muted"),
    textLight: v("--st-faint"),
    textBubble: v("--st-text"),
    bgIconHeader: v("--st-muted"),
    fgIconHeader: v("--st-surface"),
    textHeader: v("--st-muted"),
    textGroupHeader: v("--st-muted"),
    textHeaderSelected: v("--st-bg"),
    bgCell: v("--st-surface"),
    bgCellMedium: v("--st-surface-2"),
    bgHeader: v("--st-surface"),
    bgHeaderHasFocus: v("--st-surface-2"),
    bgHeaderHovered: v("--st-surface-2"),
    bgBubble: v("--st-surface-2"),
    bgBubbleSelected: v("--st-surface"),
    bgSearchResult: v("--st-orange-chip"),
    borderColor: v("--st-line"),
    horizontalBorderColor: v("--st-line"),
    drilldownBorder: v("--st-line"),
    linkColor: v("--st-blue"),
    headerFontStyle: `600 ${font - 0.5}px`,
    baseFontStyle: `${font}px`,
    markerFontStyle: `${Math.max(9, font - 1.5)}px`,
    fontFamily: 'Inter, "Segoe UI", system-ui, sans-serif',
    editorFontSize: `${font}px`,
    cellHorizontalPadding: 8,
    cellVerticalPadding: 3,
    lineHeight: 1.4,
  };
}

const KIND_ICON: Record<string, GridColumnIcon> = {
  int: GridColumnIcon.HeaderNumber,
  float: GridColumnIcon.HeaderNumber,
  text: GridColumnIcon.HeaderString,
  bool: GridColumnIcon.HeaderBoolean,
  date: GridColumnIcon.HeaderDate,
  other: GridColumnIcon.HeaderCode,
};

// The header's sort toggle: a zone just left of the menu dots, `SORT_W` px wide (cell-local x).
const SORT_W = 18;
function sortZone(width: number, showStats: boolean) {
  const right = width - (showStats ? 10 : 30);
  return [right - SORT_W, right] as const;
}

function withAlpha(hex: string, a: number) {
  const h = hex.replace("#", "");
  const r = parseInt(h.slice(0, 2), 16),
    g = parseInt(h.slice(2, 4), 16),
    b = parseInt(h.slice(4, 6), 16);
  return `rgba(${r},${g},${b},${a})`;
}

export function TableGrid({ meta }: { meta: TableMeta }) {
  const ref = useRef<DataEditorRef>(null);
  const [tick, setTick] = useState(0);
  const [selection, setSelection] = useState<GridSelection>({ columns: CompactSelection.empty(), rows: CompactSelection.empty() });
  const theme = useStore((s) => s.theme);
  const highlight = useStore((s) => s.highlight);
  const font = TABLE_FONT;
  // a new zoom level redraws the canvas at the resolution it is shown at (zoom.ts)
  const zoomLevel = useFlowStore((s) => nearestLevel(s.transform[2]));
  const digits = usePrefs((p) => p.digits);
  usePrefs((p) => p.statsByDefault);
  const metrics = gridMetrics(font);
  const showStats = useStore((s) => statsOn(s.showStats, meta.id));
  useEffect(() => {
    autoWidths.delete(meta.id); // refit columns to the new font
    setTick((x) => x + 1);
  }, [font]);
  const selectedCol = useStore((s) => s.selectedCol);
  const visible = useRef<Rectangle>({ x: 0, y: 0, width: 10, height: 40 });
  const gridTheme = useMemo(() => readTheme(font), [theme, font, zoomLevel]);
  const cols = meta.columns;
  const editable = !meta.derived;
  // a calc table: cells with their own formula or value, and cell errors, by "row|col"
  const calc = meta.calc;
  const calcCells = useMemo(() => new Map((calc?.cells ?? []).map((c) => [`${c.row}|${c.col}`, c])), [calc]);
  const calcErrors = useMemo(() => new Map((calc?.errors ?? []).map((c) => [`${c.row}|${c.col}`, c.error])), [calc]);
  const [summary, setSummary] = useState<Record<string, any> | null>(null);
  const [hoverCol, setHoverCol] = useState<string | null>(null);
  const pointerOnSort = useRef(false);
  const inSortZone = (e: { bounds: Rectangle; localEventX: number; localEventY: number }) => {
    const [z0, z1] = sortZone(e.bounds.width, showStats);
    return e.localEventX >= z0 && e.localEventX < z1 && (!showStats || e.localEventY < font * 2.1);
  };
  const find = useFind((s) => s.bars[meta.id]);
  const match = useMemo(() => (find ? matcher(find.q, find.regex) : null), [find?.q, find?.regex]);
  const findCols = useMemo(() => (find?.cols ? new Set(find.cols) : null), [find?.cols]);
  const goto = useGoto((s) => (s.goto?.card === meta.id ? s.goto : null));

  // ---- data fetching ----
  const ensure = useCallback(
    (r0: number, r1: number) => {
      const c = getCache(meta);
      const b0 = Math.max(0, Math.floor(r0 / BLOCK));
      const b1 = Math.floor(Math.max(r0, r1 - 1) / BLOCK);
      for (let b = b0; b <= b1; b++) {
        if (b * BLOCK >= meta.nview) break;
        if (c.blocks.has(b) || c.pending.has(b)) continue;
        c.pending.add(b);
        trackBusy([meta.id], kernel.callRaw("fetch_viewport", { card: meta.id, r0: b * BLOCK, r1: (b + 1) * BLOCK, digits }))
          .then(({ result, buffers }) => {
            const cur = caches.get(meta.id);
            if (!cur || cur !== c) return; // a newer version replaced this cache
            const t = tableFromIPC(buffers[0]);
            const n = t.numRows;
            const rowsCol = t.getChild("_row")!;
            const colVecs = cols.map((cm) => [cm.id, t.getChild(cm.id)] as const);
            const bgVecs = cols.map((cm) => [cm.id, t.getChild("__bg_" + cm.id)] as const).filter((x) => x[1]);
            const barVecs = cols
              .map((cm) => [cm.id, t.getChild("__bar_" + cm.id), t.getChild("__barc_" + cm.id)] as const)
              .filter((x) => x[1]);
            const rows: Row[] = [];
            for (let i = 0; i < n; i++) {
              const cells: Record<string, string | null> = {};
              for (const [id, v] of colVecs) cells[id] = v ? (v.get(i) as string | null) : null;
              const row: Row = { label: Number(rowsCol.get(i)), cells };
              for (const [id, v] of bgVecs) {
                const val = v!.get(i);
                if (val) (row.bg ??= {})[id] = val;
              }
              for (const [id, v, cv] of barVecs) {
                const val = v!.get(i);
                if (val !== null && val !== undefined) (row.bar ??= {})[id] = [val as number, (cv?.get(i) as string) || "#3ccf8a"];
              }
              rows.push(row);
            }
            c.blocks.set(b, rows);
            if (b === 0) fitWidths(meta.id, cols, rows);
            c.pending.delete(b);
            void result;
            setTick((x) => x + 1);
          })
          .catch(() => c.pending.delete(b));
      }
    },
    [meta.id, meta.nview, viewKey(meta), cols, digits],
  );

  useEffect(() => {
    const v = visible.current;
    ensure(v.y - 40, v.y + v.height + 80);
  }, [ensure]);

  // column summaries for the header sparklines
  useEffect(() => {
    if (!showStats) return;
    const s = summaries.get(meta.id);
    if (s && s.version === meta.version) {
      setSummary(s.data);
      return;
    }
    kernel.call("column_summary", { card: meta.id }).then((d) => {
      summaries.set(meta.id, { version: meta.version, data: d });
      setSummary(d);
    });
  }, [showStats, meta.id, meta.version]);

  // ---- columns ----
  const sortIdx = useMemo(() => new Map(meta.view.sort.map(([c, a], i) => [c, { asc: a, i }])), [meta.view.sort]);
  const columns: GridColumn[] = useMemo(() => {
    const hl = highlight && highlight.card === meta.id ? new Set(highlight.cols) : null;
    return cols.map((c: ColumnMeta) => {
      const isHl = hl?.has(c.id);
      const isSel = selectedCol?.card === meta.id && selectedCol.col === c.id;
      const override: Partial<Theme> = {};
      if (c.formula) override.textHeader = getComputedStyle(document.documentElement).getPropertyValue("--st-green").trim();
      if (isHl || isSel) {
        const o = getComputedStyle(document.documentElement).getPropertyValue(isHl ? "--st-orange" : "--st-green").trim();
        override.bgHeader = withAlpha(o, 0.16);
        override.textHeader = o;
      }
      return {
        id: c.id,
        title: c.name,
        width: c.width ?? autoWidths.get(meta.id)?.[c.id] ?? Math.min(220, Math.max(70, 44 + c.name.length * metrics.charW * 1.05)),
        icon: c.formula
          ? GridColumnIcon.HeaderMath
          : calc?.rownames === c.id
            ? GridColumnIcon.HeaderRowID
            : KIND_ICON[c.kind] ?? GridColumnIcon.HeaderString,
        hasMenu: true,
        themeOverride: Object.keys(override).length ? override : undefined,
      };
    });
  }, [cols, highlight, selectedCol, meta.id, theme, tick > 0, font]);

  // ---- cells ----
  const getCellContent = useCallback(
    ([c, r]: Item): GridCell => {
      const row = rowAt(meta.id, r);
      const cm = cols[c];
      if (!row || !cm) return { kind: GridCellKind.Loading, allowOverlay: false };
      const v = row.cells[cm.id];
      // in a calc table every cell can be typed into: "=…" gives it its own formula
      const canEdit = editable && (!cm.formula || !!calc);
      const numeric = cm.kind === "int" || cm.kind === "float";
      const bg = row.bg?.[cm.id];
      const own = calcCells.get(`${row.label}|${cm.id}`);
      const err = own?.error ?? calcErrors.get(`${row.label}|${cm.id}`);
      const allowed = canEdit && !own && cm.rule?.values ? cm.rule.values.map(String) : undefined;
      return {
        kind: GridCellKind.Text,
        ...(allowed && { allowed }),
        data: own?.text ?? v ?? "",
        displayData: err ? "⚠ error" : v ?? "",
        allowOverlay: true,
        readonly: !canEdit,
        contentAlign: numeric ? "right" : undefined,
        themeOverride: bg
          ? { bgCell: withAlpha(bg, theme === "dark" ? 0.38 : 0.45) }
          : cm.formula_error || err
            ? { textDark: "#ff6b6b" }
            : undefined,
      };
    },
    [meta.id, cols, tick, editable, theme, calcCells, calcErrors],
  );

  const drawCell = useCallback(
    (args: any, drawContent: () => void) => {
      const { ctx, rect, col, row } = args;
      const r = rowAt(meta.id, row);
      const cm = cols[col];
      const bar = r && cm ? r.bar?.[cm.id] : undefined;
      if (match && r && cm && (!findCols || findCols.has(cm.id)) && match(r.cells[cm.id])) {
        const cur = find?.current && find.current.row === row && find.current.col === cm.id;
        const o = getComputedStyle(document.documentElement).getPropertyValue("--st-orange").trim();
        ctx.save();
        ctx.fillStyle = withAlpha(o, cur ? 0.55 : 0.22);
        ctx.fillRect(rect.x, rect.y, rect.width, rect.height);
        if (cur) {
          ctx.strokeStyle = o;
          ctx.lineWidth = 2;
          ctx.strokeRect(rect.x + 1, rect.y + 1, rect.width - 2, rect.height - 2);
        }
        ctx.restore();
      }
      const own = r && cm ? calcCells.get(`${r.label}|${cm.id}`) : undefined;
      if (own) {
        // a cell with its own formula (green) or a value over the column's formula (orange)
        const o = getComputedStyle(document.documentElement).getPropertyValue(own.text ? "--st-green" : "--st-orange").trim();
        ctx.save();
        ctx.fillStyle = o;
        ctx.beginPath();
        ctx.moveTo(rect.x + 1, rect.y + 1);
        ctx.lineTo(rect.x + 8, rect.y + 1);
        ctx.lineTo(rect.x + 1, rect.y + 8);
        ctx.closePath();
        ctx.fill();
        ctx.restore();
      }
      if (bar) {
        ctx.save();
        ctx.fillStyle = withAlpha(bar[1], 0.35);
        const w = Math.max(0, Math.min(1, bar[0])) * (rect.width - 4);
        ctx.fillRect(rect.x + 2, rect.y + 3, w, rect.height - 6);
        ctx.restore();
      }
      drawContent();
    },
    [meta.id, cols, tick, match, findCols, find?.current, calcCells],
  );

  const drawHeader = useCallback(
    (args: any, drawContent: () => void) => {
      const { ctx, rect, column, theme: th } = args;
      const id = column.id as string;
      const s = showStats && summary ? summary[id] : null;
      const sort = sortIdx.get(id);
      const filtered = !!meta.view.filters[id];
      if (!showStats) drawContent();
      else {
        ctx.save();
        ctx.fillStyle = column.themeOverride?.textHeader ?? th.textHeader;
        ctx.font = `${th.headerFontStyle} ${th.fontFamily}`;
        ctx.textBaseline = "middle";
        const maxW = rect.width - 24;
        let t = column.title as string;
        while (t.length > 1 && ctx.measureText(t).width > maxW) t = t.slice(0, -2) + "…";
        ctx.fillText(t, rect.x + 8, rect.y + font * 1.15);
        ctx.restore();
      }
      const orange = getComputedStyle(document.documentElement).getPropertyValue("--st-orange").trim();
      const muted = getComputedStyle(document.documentElement).getPropertyValue("--st-muted").trim();
      // sort toggle, then the filter marker, to the left of the menu dots
      const [z0, z1] = sortZone(rect.width, showStats);
      ctx.save();
      ctx.font = `600 11px ${th.fontFamily}`;
      ctx.textBaseline = "middle";
      const yMid = rect.y + (showStats ? font * 1.15 : rect.height / 2);
      if (sort || hoverCol === id) {
        // the header colour behind the marker, so a long title ends cleanly under it
        ctx.fillStyle = column.themeOverride?.bgHeader ?? (hoverCol === id ? th.bgHeaderHovered : th.bgHeader);
        ctx.fillRect(rect.x + z0 - 2, rect.y + 1, z1 - z0 + 2, showStats ? font * 2.1 : rect.height - 2);
        ctx.fillStyle = sort ? orange : muted;
        const label = sort ? (sort.asc ? "↑" : "↓") + (meta.view.sort.length > 1 ? String(sort.i + 1) : "") : "↕";
        const w = ctx.measureText(label).width;
        ctx.fillText(label, rect.x + (z0 + z1) / 2 - w / 2, yMid);
      }
      let x = rect.x + z0 - 2;
      if (filtered) {
        ctx.fillStyle = orange;
        ctx.beginPath();
        ctx.moveTo(x - 9, yMid - 4);
        ctx.lineTo(x - 1, yMid - 4);
        ctx.lineTo(x - 4, yMid);
        ctx.lineTo(x - 4, yMid + 4);
        ctx.lineTo(x - 6, yMid + 3);
        ctx.lineTo(x - 6, yMid);
        ctx.closePath();
        ctx.fill();
      }
      ctx.restore();
      if (s) {
        // sparkline histogram or top-value bars under the title
        const top = rect.y + font * 2.1;
        const h = rect.height - font * 2.1 - 4;
        const left = rect.x + 8;
        const width = rect.width - 16;
        ctx.save();
        const green = getComputedStyle(document.documentElement).getPropertyValue("--st-green").trim();
        if (s.hist) {
          const mx = Math.max(...s.hist, 1);
          const bw = width / s.hist.length;
          ctx.fillStyle = withAlpha(green, 0.7);
          s.hist.forEach((n: number, i: number) => {
            const bh = Math.max(n > 0 ? 1 : 0, (n / mx) * (h - 12));
            ctx.fillRect(left + i * bw + 0.5, top + (h - 12) - bh, Math.max(1, bw - 1), bh);
          });
        } else if (s.top) {
          const total = s.count || 1;
          let yy = top;
          for (const [, n] of s.top.slice(0, 3)) {
            ctx.fillStyle = withAlpha(green, 0.7);
            ctx.fillRect(left, yy, Math.max(2, (n / total) * width), 4);
            yy += 7;
          }
        }
        ctx.fillStyle = muted;
        ctx.font = `${Math.max(9, font - 2)}px ${th.fontFamily}`;
        ctx.textBaseline = "alphabetic";
        const miss = s.missing ? ` · ${s.missing} missing` : "";
        ctx.fillText(`${s.unique ?? "?"} unique${miss}`, left, rect.y + rect.height - 4);
        ctx.restore();
      }
    },
    [showStats, summary, sortIdx, meta.view.filters, meta.view.sort.length, font, hoverCol],
  );

  // ---- editing ----
  // a column with allowed values edits through a list of them
  const provideEditor = useCallback((cell: GridCell) => ((cell as { allowed?: string[] }).allowed ? { editor: ChoiceEditor, disablePadding: true } : undefined), []);

  const onCellEdited = useCallback(
    ([c, r]: Item, v: any) => {
      const row = rowAt(meta.id, r);
      const cm = cols[c];
      if (!row || !cm) return;
      const own = calcCells.get(`${row.label}|${cm.id}`);
      if ((own?.text ?? row.cells[cm.id] ?? "") === v.data) return;
      cmd("edit_cell", { card: meta.id, row: row.label, col: cm.id, text: v.data });
    },
    [meta.id, cols, calcCells],
  );

  const labelsFor = (r0: number, n: number) => {
    const out: number[] = [];
    for (let r = r0; r < r0 + n; r++) {
      const row = rowAt(meta.id, r);
      if (!row) break;
      out.push(row.label);
    }
    return out;
  };

  const onPaste = useCallback(
    (target: Item, values: readonly (readonly string[])[]) => {
      if (!editable) {
        useStore.setState({});
        return false;
      }
      const [c0, r0] = target;
      const rows = labelsFor(r0, values.length);
      const colIds = cols.slice(c0, c0 + (values[0]?.length ?? 0)).map((c) => c.id);
      const block = values.slice(0, rows.length).map((r) => r.slice(0, colIds.length));
      if (!rows.length || !colIds.length) return false;
      cmd("paste_block", { card: meta.id, rows, cols: colIds, values: block });
      return false;
    },
    [meta.id, cols, editable],
  );

  const currentRange = () => {
    const cur = selection.current;
    if (cur) return cur.range;
    return null;
  };

  const onDelete = useCallback(
    (sel: GridSelection) => {
      if (!editable) return false;
      if (sel.rows.length > 0 && !sel.current) {
        const labels = sel.rows.toArray().map((r) => rowAt(meta.id, r)?.label).filter((x): x is number => x !== undefined);
        cmd("delete_rows", { card: meta.id, rows: labels });
        return false;
      }
      const rg = sel.current?.range;
      if (!rg) return false;
      const rows = labelsFor(rg.y, rg.height);
      // in a calc table, clearing a formula column's cell removes what overrides its formula
      const colIds = cols.slice(rg.x, rg.x + rg.width).filter((c) => !c.formula || !!calc).map((c) => c.id);
      if (rows.length && colIds.length) cmd("clear_cells", { card: meta.id, rows, cols: colIds });
      return false;
    },
    [meta.id, cols, editable, calc],
  );

  // the selected cell, where Find starts from
  useEffect(() => {
    const cell = selection.current?.cell;
    if (cell) currentCell.set(meta.id, { row: cell[1], col: cols[cell[0]]?.id ?? null });
    else currentCell.delete(meta.id);
  }, [selection, cols]);

  // Find asked to show a cell: select it and scroll it into view
  useEffect(() => {
    if (!goto) return;
    const c = cols.findIndex((x) => x.id === goto.col);
    if (c < 0) return;
    setSelection({ columns: CompactSelection.empty(), rows: CompactSelection.empty(), current: { cell: [c, goto.row], range: { x: c, y: goto.row, width: 1, height: 1 }, rangeStack: [] } });
    ref.current?.scrollTo(c, goto.row, "both", 0, 0, { vAlign: "center" });
    ensure(goto.row - 40, goto.row + 80);
  }, [goto?.n]);

  // selection -> status bar
  useEffect(() => {
    const rg = currentRange();
    if (!rg) {
      if (useStore.getState().selection?.card === meta.id) useStore.setState({ selection: null });
      return;
    }
    let sum = 0,
      numeric = 0,
      count = 0;
    const labels: number[] = [];
    for (let r = rg.y; r < rg.y + rg.height && r < rg.y + 100000; r++) {
      const row = rowAt(meta.id, r);
      if (!row) continue;
      labels.push(row.label);
      for (let c = rg.x; c < rg.x + rg.width; c++) {
        const v = row.cells[cols[c]?.id];
        if (v === null || v === undefined || v === "") continue;
        count++;
        const x = Number(v);
        if (!Number.isNaN(x) && (cols[c].kind === "int" || cols[c].kind === "float")) {
          sum += x;
          numeric++;
        }
      }
    }
    useStore.setState({
      selection: {
        card: meta.id,
        rows: labels,
        cols: cols.slice(rg.x, rg.x + rg.width).map((c) => c.id),
        count,
        numeric,
        sum: numeric ? sum : undefined,
        mean: numeric ? sum / numeric : undefined,
      },
    });
  }, [selection, tick]);

  const openMenu = (items: MenuItem[], x: number, y: number) => useStore.setState({ menu: { x, y, items } });

  const onKeyDown = (e: React.KeyboardEvent) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
      e.preventDefault();
      e.stopPropagation();
      openFind(meta.id);
      return;
    }
    const rg = currentRange();
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "d" && rg && editable) {
      e.preventDefault();
      cmd("fill_down", { card: meta.id, rows: labelsFor(rg.y, rg.height), cols: cols.slice(rg.x, rg.x + rg.width).map((c) => c.id) });
    }
  };

  const headerHeight = showStats ? metrics.statsHeaderHeight : metrics.headerHeight;

  return (
    <div className="nowheel nodrag" style={{ position: "absolute", inset: 0 }} onKeyDown={onKeyDown}>
      <DataEditor
        ref={ref}
        width="100%"
        height="100%"
        columns={columns}
        rows={meta.nview}
        getCellContent={getCellContent}
        getCellsForSelection={true}
        drawCell={drawCell}
        drawHeader={drawHeader}
        headerHeight={headerHeight}
        rowHeight={metrics.rowHeight}
        rowMarkers={{ kind: "number", width: Math.max(36, String(meta.nview).length * metrics.charW + 18) }}
        smoothScrollX
        smoothScrollY
        theme={gridTheme}
        gridSelection={selection}
        onGridSelectionChange={(sel) => {
          // a (shift-)click on a sort toggle sorts; it does not select columns
          if (pointerOnSort.current && sel.columns.length && !sel.current) return;
          setSelection(sel);
        }}
        onCellEdited={onCellEdited}
        onPaste={onPaste}
        onDelete={onDelete}
        provideEditor={provideEditor}
        rangeSelect="rect"
        columnSelect="multi"
        rowSelect="multi"
        onVisibleRegionChanged={(range) => {
          visible.current = range;
          ensure(range.y - 60, range.y + range.height + 120);
        }}
        onColumnResize={undefined}
        onColumnResizeEnd={(col, w) => cmd("set_column_width", { card: meta.id, col: col.id, width: Math.round(w) })}
        onHeaderMenuClick={(c, bounds) => openMenu(columnMenu(meta, cols[c]), bounds.x, bounds.y + bounds.height)}
        onHeaderContextMenu={(c, e) => {
          e.preventDefault();
          openMenu(columnMenu(meta, cols[c]), e.bounds.x + e.localEventX, e.bounds.y + e.localEventY);
        }}
        onHeaderClicked={(c, e) => {
          if (inSortZone(e)) {
            e.preventDefault(); // sorting does not select the column
            cmd("sort", { card: meta.id, keys: nextSort(meta.view.sort, cols[c].id, e.shiftKey) });
            return;
          }
          useStore.setState({ selectedCol: { card: meta.id, col: cols[c].id }, selected: meta.id });
        }}
        onItemHovered={(a) => {
          const id = a.kind === "header" ? cols[a.location[0]]?.id ?? null : null;
          if (id !== hoverCol) setHoverCol(id);
        }}
        onMouseMove={(a) => {
          pointerOnSort.current = a.kind === "header" && inSortZone(a);
        }}
        onCellContextMenu={([c, r], e) => {
          e.preventDefault();
          const rg = currentRange();
          const inSel = rg && c >= rg.x && c < rg.x + rg.width && r >= rg.y && r < rg.y + rg.height;
          const range = inSel ? rg! : { x: c, y: r, width: 1, height: 1 };
          if (!inSel) setSelection({ columns: CompactSelection.empty(), rows: CompactSelection.empty(), current: { cell: [c, r], range, rangeStack: [] } });
          openMenu(rowMenu(meta, labelsFor(range.y, range.height), cols.slice(range.x, range.x + range.width), range.y), e.bounds.x + e.localEventX, e.bounds.y + e.localEventY);
        }}
        overscrollX={40}
        keybindings={{ search: false, selectAll: true, selectRow: true, selectColumn: true, downFill: false }}
      />
    </div>
  );
}
