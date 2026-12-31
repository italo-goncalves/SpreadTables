import {
  Background,
  BaseEdge,
  ControlButton,
  Controls,
  EdgeLabelRenderer,
  EdgeProps,
  getBezierPath,
  InternalNode,
  MiniMap,
  Node,
  Position,
  ReactFlow,
  useInternalNode,
  useNodesState,
  useReactFlow,
  useViewportStore,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useEffect, useLayoutEffect, useMemo, useRef } from "react";
import { isTauri } from "../kernel/client";
import { layoutBoard } from "../layout";
import { usePrefs } from "../prefs";
import { importFile, newCalc, newTable, openBoard } from "../actions";
import { cmd, useStore } from "../store";
import { levelAtOrBelow, MAX_ZOOM, MIN_ZOOM, nearestLevel, setZoomSource, stepLevel } from "../zoom";
import { nearestSides, Rect, Side } from "../edgeSides";
import { GRID } from "../grid";
import { CalcNode, PlotNode, TableNode } from "./Cards";
import { TextNode, TileNode } from "./Notes";
import { I } from "./icons";

const nodeTypes = { table: TableNode, plot: PlotNode, calc: CalcNode, tile: TileNode, text: TextNode };

const POSITION: Record<Side, Position> = { left: Position.Left, right: Position.Right, top: Position.Top, bottom: Position.Bottom };

function rectOf(n: InternalNode): Rect {
  return { ...n.internals.positionAbsolute, w: n.measured.width ?? n.width ?? 0, h: n.measured.height ?? n.height ?? 0 };
}

/** An arrow between the nearest sides of its two cards, so it stays short wherever they sit. */
function LineageEdge(p: EdgeProps) {
  const src = useInternalNode(p.source);
  const dst = useInternalNode(p.target);
  const ends = src && dst ? nearestSides(rectOf(src), rectOf(dst)) : null;
  const [path, lx, ly] = getBezierPath({
    ...p,
    ...(ends && {
      sourceX: ends.from.x,
      sourceY: ends.from.y,
      sourcePosition: POSITION[ends.from.side],
      targetX: ends.to.x,
      targetY: ends.to.y,
      targetPosition: POSITION[ends.to.side],
    }),
    curvature: 0.35,
  });
  const active = useStore(
    (s) =>
      s.selected === p.source ||
      s.selected === p.target ||
      s.hover?.edge === p.id ||
      (!!s.hover?.card && (s.hover.card === p.source || s.hover.card === p.target)),
  );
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
        <div
          className={`edge-label${active ? " active" : ""}`}
          style={{ transform: `translate(-50%, -50%) translate(${lx}px, ${ly}px)`, opacity: active ? 1 : 0.75 }}
          onMouseEnter={() => useStore.setState({ hover: { edge: p.id } })}
          onMouseLeave={() => useStore.setState({ hover: null })}
        >
          {d.label}
        </div>
      </EdgeLabelRenderer>
    </>
  );
}

const edgeTypes = { lineage: LineageEdge };

/** Draw the board's zoom with CSS `zoom` instead of React Flow's `scale()` transform.
 *  WebKitGTK puts the board in a GPU layer (it holds canvases) and draws that layer at
 *  100%, so under `scale()` every card title, icon and label was a stretched bitmap;
 *  `zoom` lays the cards out again at the zoomed size, so text stays sharp. The flow's own
 *  transform (pointer and drag maths) is unchanged; styles.css applies these variables. */
function ViewportZoom({ wrap }: { wrap: React.RefObject<HTMLDivElement | null> }) {
  const [x, y, z] = useViewportStore((s) => s.transform);
  useLayoutEffect(() => {
    const el = wrap.current;
    if (!el) return;
    el.style.setProperty("--vp-zoom", String(z));
    // lengths on a zoomed element are zoomed too, so the offset is given in its own units
    el.style.setProperty("--vp-x", `${x / z}px`);
    el.style.setProperty("--vp-y", `${y / z}px`);
  }, [x, y, z]);
  return null;
}

/** Fit every card, using the positions and sizes the kernel knows (cards off screen are not
 *  measured), at the largest zoom level that shows them all. */
function fitAll(rf: ReturnType<typeof useReactFlow>) {
  const cards = useStore.getState().board.cards;
  const el = document.querySelector(".board-wrap") as HTMLElement | null;
  if (!cards.length || !el) return;
  const x0 = Math.min(...cards.map((c) => c.x));
  const y0 = Math.min(...cards.map((c) => c.y));
  const x1 = Math.max(...cards.map((c) => c.x + c.w));
  const y1 = Math.max(...cards.map((c) => c.y + c.h));
  const W = el.clientWidth,
    H = el.clientHeight;
  const fit = Math.min((W * 0.88) / Math.max(1, x1 - x0), (H * 0.88) / Math.max(1, y1 - y0));
  const z = levelAtOrBelow(Math.min(1, fit));
  rf.setViewport({ x: W / 2 - ((x0 + x1) / 2) * z, y: H / 2 - ((y0 + y1) / 2) * z, zoom: z }, { duration: 220 });
}

/** Zoom to `z` keeping the board point under (px, py) in place. */
function zoomAround(rf: ReturnType<typeof useReactFlow>, z: number, px: number, py: number) {
  const vp = rf.getViewport();
  if (z === vp.zoom) return;
  // instant: an animation would leave the zoom between levels for the next key press
  rf.setViewport({ x: px - ((px - vp.x) * z) / vp.zoom, y: py - ((py - vp.y) * z) / vp.zoom, zoom: z });
}

// one function for good: React Flow calls a new one with the old pick, which undid a selection
// made elsewhere (a plot just created)
const onPicked = ({ nodes: picked }: { nodes: { id: string }[] }) => {
  const ids = picked.map((x) => x.id);
  const s = useStore.getState();
  const group = ids.length > 1 ? ids : [];
  if (group.join() !== s.group.join()) useStore.setState({ group });
  // Shift+click on the card the inspector shows takes it out: show the last one still picked
  if (ids.length && s.selected && !ids.includes(s.selected)) useStore.setState({ selected: ids[ids.length - 1] });
};

export function Board() {
  const cards = useStore((s) => s.board.cards);
  const edgesMeta = useStore((s) => s.board.edges);
  const theme = useStore((s) => s.theme);
  const [nodes, setNodes, onNodesChange] = useNodesState<Node>([]);
  const rf = useReactFlow();
  const minimap = usePrefs((p) => p.minimap);
  const snap = usePrefs((p) => p.snapToGrid);
  useEffect(() => setZoomSource(() => rf.getViewport().zoom), [rf]);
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
  // Zoom moves between fixed levels: the wheel adds up its scrolling and takes one level
  // per notch (a touchpad needs a longer swipe), a pinch snaps to the level nearest its scale.
  const wrap = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let acc = 0;
    let accAt = 0;
    const onWheel = (e: WheelEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      e.preventDefault();
      const el = wrap.current;
      if (!el || !el.contains(e.target as globalThis.Node)) return;
      const unit = e.deltaMode === 1 ? 33 : e.deltaMode === 2 ? 400 : 1;
      if (e.timeStamp - accAt > 400) acc = 0; // a new gesture
      accAt = e.timeStamp;
      acc += e.deltaY * unit * usePrefs.getState().zoomSpeed;
      if (Math.abs(acc) < 50) return;
      const dir = acc < 0 ? 1 : -1;
      acc = 0;
      const r = el.getBoundingClientRect();
      zoomAround(rf, stepLevel(rf.getViewport().zoom, dir), e.clientX - r.left, e.clientY - r.top);
    };
    window.addEventListener("wheel", onWheel, { passive: false, capture: true });
    const onZoomKey = (e: Event) => {
      const what = (e as CustomEvent).detail as "in" | "out" | "reset";
      const el = wrap.current;
      if (!el) return;
      const z = what === "reset" ? 1 : stepLevel(rf.getViewport().zoom, what === "in" ? 1 : -1);
      zoomAround(rf, z, el.clientWidth / 2, el.clientHeight / 2);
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
          const z = nearestLevel(base.zoom * k);
          if (z !== rf.getViewport().zoom)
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

  // focus a newly selected card if it is off screen; a card just created may reach the
  // board after its selection does, so this waits for it once per selection
  const selected = useStore((s) => s.selected);
  const focusedFor = useRef<string | null>(null);
  useEffect(() => {
    if (!selected || focusedFor.current === selected) return;
    const c = cards.find((x) => x.id === selected);
    if (!c) return;
    focusedFor.current = selected;
    const vp = rf.getViewport();
    const el = document.querySelector(".board-wrap") as HTMLElement | null;
    if (!el) return;
    const sx = c.x * vp.zoom + vp.x,
      sy = c.y * vp.zoom + vp.y;
    const off = sx > el.clientWidth - 60 || sy > el.clientHeight - 60 || sx + c.w * vp.zoom < 60 || sy + c.h * vp.zoom < 60;
    if (off) rf.setCenter(c.x + c.w / 2, c.y + c.h / 2, { zoom: Math.max(vp.zoom, 0.67), duration: 300 });
  }, [selected, cards]);

  // a card picked some other way (the inspector, a new card, a lineage chip) is the one picked
  // on the board too, and ends a Shift+click group
  useEffect(() => {
    const { group } = useStore.getState();
    if (selected && !group.includes(selected)) setNodes((ns) => ns.map((n) => (n.selected === (n.id === selected) ? n : { ...n, selected: n.id === selected })));
  }, [selected]);

  return (
    <div
      className="board-wrap"
      ref={wrap}
      // the board's pan and drag handlers cancel the browser's own focus change, so a field
      // being edited on a card would keep the focus: clicking anywhere else ends the edit
      onPointerDownCapture={(e) => {
        const a = document.activeElement as HTMLElement | null;
        if (!a || !wrap.current?.contains(a) || !a.matches("input, textarea, [contenteditable]")) return;
        const box = a.closest(".fx-wrap") ?? a;
        if (!box.contains(e.target as globalThis.Node)) a.blur();
      }}
    >
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        onNodesChange={onNodesChange}
        // a drag moves every card picked with Shift+click; each one's place is saved
        onNodeDragStop={(_, n, moved) => {
          for (const m of moved.length ? moved : [n]) cmd("move_card", { card: m.id, x: Math.round(m.position.x), y: Math.round(m.position.y) });
        }}
        onSelectionChange={onPicked}
        onPaneClick={() => useStore.setState({ selected: null, selectedCol: null })}
        // hovering a card or an arrow highlights the arrows involved (LineageEdge)
        onNodeMouseEnter={(_, n) => useStore.setState({ hover: { card: n.id } })}
        onNodeMouseLeave={() => useStore.setState({ hover: null })}
        onEdgeMouseEnter={(_, e) => useStore.setState({ hover: { edge: e.id } })}
        onEdgeMouseLeave={() => useStore.setState({ hover: null })}
        // the header is a drag handle, so the card's own mousedown never sees a click there
        onNodeClick={(_, n) => useStore.getState().selected !== n.id && useStore.setState({ selected: n.id })}
        minZoom={MIN_ZOOM}
        maxZoom={MAX_ZOOM}
        defaultViewport={{ x: 40, y: 40, zoom: 0.9 }}
        panOnScroll
        panOnScrollSpeed={0.8}
        zoomOnScroll={false}
        zoomOnPinch={false}
        zoomActivationKeyCode={null}
        snapToGrid={snap}
        snapGrid={[GRID, GRID]}
        selectionKeyCode={null}
        deleteKeyCode={null}
        multiSelectionKeyCode="Shift"
        nodesConnectable={false}
        elevateNodesOnSelect
        elevateEdgesOnSelect={false}
        proOptions={{ hideAttribution: true }}
        forceColorMode={theme}
        onlyRenderVisibleElements
      >
        <ViewportZoom wrap={wrap} />
        <Background gap={GRID} size={1.4} />
        <Controls showInteractive={false} showZoom={false} showFitView={false} position="bottom-left">
          <ControlButton title="Zoom in (Ctrl +)" aria-label="Zoom in" onClick={() => window.dispatchEvent(new CustomEvent("st-zoom", { detail: "in" }))}>
            +
          </ControlButton>
          <ControlButton title="Zoom out (Ctrl −)" aria-label="Zoom out" onClick={() => window.dispatchEvent(new CustomEvent("st-zoom", { detail: "out" }))}>
            −
          </ControlButton>
          <ControlButton title="Fit the board (Shift F)" aria-label="Fit the board" onClick={() => window.dispatchEvent(new Event("st-fit"))}>
            <I.target />
          </ControlButton>
          <ControlButton
            className={`snap-toggle${snap ? " on" : ""}`}
            title={snap ? "Snapping to the grid: on. Click to move cards freely." : "Snap cards to the grid when moving or resizing them"}
            aria-label="Snap to grid"
            aria-pressed={snap}
            onClick={() => usePrefs.getState().setPref("snapToGrid", !snap)}
          >
            <I.magnet />
          </ControlButton>
        </Controls>
        {minimap && cards.length > 0 && <MiniMap
          pannable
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
            <div>{isTauri ? "Drop a CSV or Excel file here, or start a blank table." : "Import a CSV or Excel file, or start a blank table."} Every pivot, join or plot becomes a new card linked to its source.</div>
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
