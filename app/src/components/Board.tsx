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
import { useEffect, useMemo } from "react";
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
  const epoch = useStore((s) => s.board.epoch);
  useEffect(() => {
    if (!epoch) return;
    const t = setTimeout(() => fitAll(rf), 80);
    return () => clearTimeout(t);
  }, [epoch]);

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
    <div className="board-wrap">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        onNodesChange={onNodesChange}
        onNodeDragStop={(_, n) => cmd("move_card", { card: n.id, x: Math.round(n.position.x), y: Math.round(n.position.y) })}
        onPaneClick={() => useStore.setState({ selected: null, selectedCol: null })}
        minZoom={0.1}
        maxZoom={1.6}
        defaultViewport={{ x: 40, y: 40, zoom: 0.9 }}
        panOnScroll
        panOnScrollSpeed={0.8}
        zoomOnScroll={false}
        zoomActivationKeyCode={["Control", "Meta"]}
        selectionKeyCode={null}
        deleteKeyCode={null}
        multiSelectionKeyCode={null}
        nodesConnectable={false}
        elevateNodesOnSelect
        proOptions={{ hideAttribution: true }}
        forceColorMode={theme}
        onlyRenderVisibleElements
      >
        <Background gap={24} size={1.4} />
        <Controls showInteractive={false} position="bottom-left" />
        <MiniMap
          pannable
          zoomable
          position="bottom-right"
          nodeColor={(n) => (n.type === "table" ? (cards.find((c) => c.id === n.id) as any)?.derived ? "var(--st-orange)" : "var(--st-green)" : n.type === "plot" ? "var(--st-orange)" : "var(--st-muted)")}
          maskColor="rgba(0,0,0,0.25)"
          style={{ width: 150, height: 100 }}
        />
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
