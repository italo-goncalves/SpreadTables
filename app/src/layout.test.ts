import { describe, expect, it } from "vitest";
import { layoutBoard, LNode } from "./layout";

const box = (id: string, w = 300, h = 200): LNode => ({ id, w, h });

function overlaps(nodes: LNode[], pos: Record<string, { x: number; y: number }>) {
  for (let i = 0; i < nodes.length; i++)
    for (let j = i + 1; j < nodes.length; j++) {
      const a = nodes[i], b = nodes[j];
      const pa = pos[a.id], pb = pos[b.id];
      if (pa.x < pb.x + b.w && pb.x < pa.x + a.w && pa.y < pb.y + b.h && pb.y < pa.y + a.h) return [a.id, b.id];
    }
  return null;
}

describe("layoutBoard", () => {
  it("untangles a crossing-prone graph", () => {
    // sources a, b; a feeds y, b feeds x; listing x before y invites a crossing
    const nodes = ["a", "b", "x", "y", "z"].map((id) => box(id));
    const edges = [
      { from: "a", to: "y" },
      { from: "b", to: "x" },
      { from: "a", to: "z" },
      { from: "b", to: "z" },
    ];
    const r = layoutBoard(nodes, edges);
    expect(r.crossings).toBe(0);
    expect(overlaps(nodes, r.positions)).toBeNull();
    // sources left of their children
    expect(r.positions.a.x).toBeLessThan(r.positions.y.x);
    expect(r.positions.b.x).toBeLessThan(r.positions.x.x);
  });

  it("handles cycles from formula links and lone cards", () => {
    const nodes = [box("mpg", 560, 380), box("kpis", 360, 240), box("pivot"), box("plot"), box("alone"), box("alone2")];
    const edges = [
      { from: "mpg", to: "kpis" },
      { from: "kpis", to: "mpg" },
      { from: "mpg", to: "pivot" },
      { from: "pivot", to: "plot" },
      { from: "mpg", to: "plot" },
    ];
    const r = layoutBoard(nodes, edges);
    expect(Object.keys(r.positions).sort()).toEqual(["alone", "alone2", "kpis", "mpg", "pivot", "plot"]);
    expect(overlaps(nodes, r.positions)).toBeNull();
    expect(r.positions.pivot.x).toBeLessThan(r.positions.plot.x);
  });

  it("keeps the MPG/Iris demo free of crossings", () => {
    const nodes = ["mpg", "iris", "kpis", "year", "origin", "long", "means", "p1", "p2", "p3"].map((id) => box(id, 520, 380));
    const edges = [
      ["mpg", "kpis"], ["kpis", "mpg"], ["mpg", "year"], ["mpg", "origin"], ["iris", "long"], ["iris", "means"],
      ["mpg", "p1"], ["year", "p2"], ["iris", "p3"],
    ].map(([from, to]) => ({ from, to }));
    const r = layoutBoard(nodes, edges);
    expect(r.crossings).toBe(0);
    expect(overlaps(nodes, r.positions)).toBeNull();
  });
});
