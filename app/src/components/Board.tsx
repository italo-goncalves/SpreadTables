import {
  Background,
  BaseEdge,
  Controls,
  EdgeLabelRenderer,
  EdgeProps,
  getBezierPath,
  MiniMap,
  Node,
  ReactFlow,
  useNodesState,
  useReactFlow,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useEffect, useMemo, useRef } from "react";
import { isTauri } from "../kernel/client";
import { layoutBoard } from "../layout";
import { usePrefs } from "../prefs";
import { importFile, newCalc, newTable, openBoard } from "../actions";
import { cmd, useStore } from "../store";
import { CalcNode, PlotNode, TableNode } from "./Cards";
import { I } from "./icons";

const nodeTypes = { table: TableNode, plot: PlotNode, calc: CalcNode };

function LineageEdge(p: EdgeProps) {
  const [path, lx, ly] = getBezierPath({ ...p, curvature: 0.35 });
  const active = useStore((s) => s.selected === p.source || s.selected === p.target);
  const d = p.data as { label: string; kind: string };
  return (
    <>
      <BaseEdge
        id={p.id}
        path={path}
        style={{
          stroke: "var(--st-orange)",
          strokeWidth: active ? 2.2 : 1.5,
          opacity: active ? 1 : 0.45,
          strokeDasharray: d.kind === "formula" ? "5 4" : undefined,
        }}
        markerEnd={p.markerEnd}
      />
      <EdgeLabelRenderer>
        <div className={`edge-label${active ? " active" : ""}`} style={{ transform: `translate(-50%, -50%) translate(${lx}px, ${ly}px)`, opacity: active ? 1 : 0.75 }}>
          {d.label}
        </div>
      </EdgeLabelRenderer>
    </>
  );
}

const edgeTypes = { lineage: LineageEdge };
export const MIN_ZOOM = 0.1;
export const MAX_ZOOM = 1.6;

/** Fit every card, using the positions and sizes the kernel knows (cards off screen are not measured). */
function fitAll(rf: ReturnType<typeof useReactFlow>) {
  const cards = useStore.getState().board.cards;
  if (!cards.length) return;
  const x0 = Math.min(...cards.map((c) => c.x));
  const y0 = Math.min(...cards.map((c) => c.y));
  const x1 = Math.max(...cards.map((c) => c.x + c.w));
  const y1 = Math.max(...cards.map((c) => c.y + c.h));
  rf.fitBounds({ x: x0, y: y0, width: x1 - x0, height: y1 - y0 }, { padding: "6%", duration: 220 });
}

export function Board() {
  const cards = useStore((s) => s.board.cards);
  const edgesMeta = useStore((s) => s.board.edges);
  const theme = useStore((s) => s.theme);
  const [nodes, setNodes, onNodesChange] = useNodesState<Node>([]);
  const rf = useReactFlow();
  const minimap = usePrefs((p) => p.minimap);
  const snap = usePrefs((p) => p.snapToGrid);
  if (import.meta.env.DEV) (window as any).__st = { rf, useStore };

  // sync nodes from the kernel's board, keeping local positions while dragging
  useEffect(() => {
    setNodes((prev) => {
      const byId = new Map(prev.map((n) => [n.id, n]));
      return cards.map((c) => {
        const old = byId.get(c.id);
        const dragging = old?.dragging;
        return {
          id: c.id,
          type: c.kind,
          position: dragging ? old!.position : { x: c.x, y: c.y },
          data: { id: c.id },
          width: c.w,
          height: c.h,
          dragHandle: ".card-head",
          selected: old?.selected,
          dragging,
        } as Node;
      });
    });
  }, [cards]);

  const edges = useMemo(
    () =>
      edgesMeta.map((e, i) => ({
        id: `${e.from}-${e.to}-${i}`,
        source: e.from,
        target: e.to,
        type: "lineage",
        zIndex: -1,
        data: { label: e.label, kind: e.kind },
        markerEnd: { type: "arrowclosed" as any, color: "var(--st-orange)", width: 14, height: 14 },
      })),
    [edgesMeta],
  );

  useEffect(() => {
    const fit = () => fitAll(rf);
    window.addEventListener("st-fit", fit);
    return () => window.removeEventListener("st-fit", fit);
  }, [rf]);

  // fit the view whenever a different board is loaded
  // (each tab keeps its own view: switching back restores where you were)
  const epoch = useStore((s) => s.board.epoch);
  const views = useRef(new Map<string, { x: number; y: number; zoom: number }>());
  useEffect(() => {
    if (!epoch) return;
    const saved = views.current.get(epoch);
    const t = setTimeout(() => (saved ? rf.setViewport(saved) : fitAll(rf)), saved ? 0 : 80);
    return () => {
      clearTimeout(t);
      views.current.set(epoch, rf.getViewport());
    };
  }, [epoch]);

  // Zoom is for the board only: Ctrl/⌘ + wheel or a touchpad pinch anywhere over the board
  // (cards included) zooms around the pointer, and the page itself never zooms.
  const wrap = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const onWheel = (e: WheelEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      e.preventDefault();
      const el = wrap.current;
      if (!el || !el.contains(e.target as globalThis.Node)) return;
      const r = el.getBoundingClientRect();
      const vp = rf.getViewport();
      const speed = usePrefs.getState().zoomSpeed;
      const unit = e.deltaMode === 1 ? 33 : e.deltaMode === 2 ? 400 : 1;
      const z = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, vp.zoom * Math.exp(-e.deltaY * unit * 0.0025 * speed)));
      const px = e.clientX - r.left,
        py = e.clientY - r.top;
      rf.setViewport({ x: px - ((px - vp.x) * z) / vp.zoom, y: py - ((py - vp.y) * z) / vp.zoom, zoom: z });
    };
    window.addEventListener("wheel", onWheel, { passive: false, capture: true });
    const onZoomKey = (e: Event) => {
      const what = (e as CustomEvent).detail as "in" | "out" | "reset";
      const el = wrap.current;
      if (!el) return;
      const vp = rf.getViewport();
      const z = what === "reset" ? 1 : Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, vp.zoom * (what === "in" ? 1.2 : 1 / 1.2)));
      const px = el.clientWidth / 2,
        py = el.clientHeight / 2;
      rf.setViewport({ x: px - ((px - vp.x) * z) / vp.zoom, y: py - ((py - vp.y) * z) / vp.zoom, zoom: z }, { duration: 120 });
    };
    window.addEventListener("st-zoom", onZoomKey);
    // desktop: touchpad pinch arrives from the shell (WebKitGTK would otherwise zoom the page)
    let unPinch: (() => void) | undefined;
    let base: { zoom: number; x: number; y: number } | null = null;
    if (isTauri)
      import("@tauri-apps/api/event").then(async ({ listen }) => {
        unPinch = await listen<{ phase: string; scale?: number; x?: number; y?: number }>("pinch", (ev) => {
          const el = wrap.current;
          if (!el) return;
          const p = ev.payload;
          if (p.phase === "begin") {
            base = rf.getViewport();
            return;
          }
          if (p.phase === "end" || !base) {
            base = null;
            return;
          }
          const r = el.getBoundingClientRect();
          const px = (p.x ?? 0) - r.left,
            py = (p.y ?? 0) - r.top;
          if (px < 0 || py < 0 || px > r.width || py > r.height) return; // pinch outside the board
          const k = Math.pow(p.scale ?? 1, usePrefs.getState().zoomSpeed);
          const z = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, base.zoom * k));
          rf.setViewport({ x: px - ((px - base.x) * z) / base.zoom, y: py - ((py - base.y) * z) / base.zoom, zoom: z });
        });
      });
    return () => {
      window.removeEventListener("wheel", onWheel, { capture: true } as any);
      window.removeEventListener("st-zoom", onZoomKey);
      unPinch?.();
    };
  }, [rf]);

  // automatic layout
  useEffect(() => {
    const arrange = async () => {
      const b = useStore.getState().board;
      const { positions } = layoutBoard(
        b.cards.map((c) => ({ id: c.id, w: c.w, h: c.h })),
        b.edges.map((e) => ({ from: e.from, to: e.to })),
      );
      const r = await cmd("arrange", { positions: Object.fromEntries(Object.entries(positions).map(([id, p]) => [id, [p.x, p.y]])) });
      if (r) setTimeout(() => fitAll(rf), 60);
    };
    window.addEventListener("st-arrange", arrange);
    return () => window.removeEventListener("st-arrange", arrange);
  }, [rf]);

  // focus a newly selected card if it is off screen
  const selected = useStore((s) => s.selected);
  useEffect(() => {
    if (!selected) return;
    const c = cards.find((x) => x.id === selected);
    if (!c) return;
    const vp = rf.getViewport();
    const el = document.querySelector(".board-wrap") as HTMLElement | null;
    if (!el) return;
    const sx = c.x * vp.zoom + vp.x,
      sy = c.y * vp.zoom + vp.y;
    const off = sx > el.clientWidth - 60 || sy > el.clientHeight - 60 || sx + c.w * vp.zoom < 60 || sy + c.h * vp.zoom < 60;
    if (off) rf.setCenter(c.x + c.w / 2, c.y + c.h / 2, { zoom: Math.max(vp.zoom, 0.6), duration: 300 });
  }, [selected]);

  return (
    <div className="board-wrap" ref={wrap}>
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        onNodesChange={onNodesChange}
        onNodeDragStop={(_, n) => cmd("move_card", { card: n.id, x: Math.round(n.position.x), y: Math.round(n.position.y) })}
        onPaneClick={() => useStore.setState({ selected: null, selectedCol: null })}
        minZoom={MIN_ZOOM}
        maxZoom={MAX_ZOOM}
        defaultViewport={{ x: 40, y: 40, zoom: 0.9 }}
        panOnScroll
        panOnScrollSpeed={0.8}
        zoomOnScroll={false}
        zoomOnPinch={false}
        zoomActivationKeyCode={null}
        snapToGrid={snap}
        snapGrid={[24, 24]}
        selectionKeyCode={null}
        deleteKeyCode={null}
        multiSelectionKeyCode={null}
        nodesConnectable={false}
        elevateNodesOnSelect
        elevateEdgesOnSelect={false}
        proOptions={{ hideAttribution: true }}
        forceColorMode={theme}
        onlyRenderVisibleElements
      >
        <Background gap={24} size={1.4} />
        <Controls showInteractive={false} position="bottom-left" />
        {minimap && <MiniMap
          pannable
          zoomable
          position="bottom-right"
          nodeColor={(n) => (n.type === "table" ? (cards.find((c) => c.id === n.id) as any)?.derived ? "var(--st-orange)" : "var(--st-green)" : n.type === "plot" ? "var(--st-orange)" : "var(--st-muted)")}
          maskColor="rgba(0,0,0,0.25)"
          style={{ width: 150, height: 100 }}
        />}
      </ReactFlow>
      {cards.length === 0 && (
        <div className="empty-hint">
          <div>
            <img src="/icon.svg" alt="" />
            <h2>An empty board</h2>
            <div>Import a CSV or Excel file, or start a blank table. Every pivot, join or plot becomes a new card linked to its source.</div>
            <div className="row">
              <button className="btn primary" onClick={() => importFile()}>
                <I.import /> Import file
              </button>
              <button className="btn outline" onClick={() => newTable()}>
                <I.table /> Blank table
              </button>
              <button className="btn outline" onClick={() => newCalc()}>
                <I.calc /> Calc card
              </button>
              <button className="btn outline" onClick={() => openBoard()}>
                <I.open /> Open board
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
