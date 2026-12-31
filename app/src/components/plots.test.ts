import { describe, expect, it, vi } from "vitest";
import { placeLabels, short, type Tip } from "./plotlabels";
import { buildSpec } from "./plotspec";
import { slice, zoomed, type Domain } from "./plotzoom";

describe("zoom", () => {
  it("keeps the point under the pointer in place, on both kinds of axis", () => {
    expect(zoomed([0, 100], 2, 0.25, false)).toEqual([12.5, 62.5]);
    const [a, b] = zoomed([1, 10000], 2, 0.5, true);
    expect(a).toBeCloseTo(10);
    expect(b).toBeCloseTo(1000);
  });
  it("undoes itself, pans, and never collapses the axis", () => {
    const [a, b] = zoomed(zoomed([5, 9], 3, 0.7, false), 1 / 3, 0.7, false);
    expect(a).toBeCloseTo(5);
    expect(b).toBeCloseTo(9);
    expect(slice([0, 10], 0.1, 1.1, false)).toEqual([1, 11]);
    let d: Domain = [1, 2];
    for (let i = 0; i < 200; i++) d = zoomed(d, 2, 0.5, false);
    expect(d[1]).toBeGreaterThan(d[0]);
  });
});

describe("arrow labels", () => {
  const tip = (x: number, y: number, text = "variable"): Tip => ({ x, y, dx: x - 100, dy: y - 100, text });
  it("separates labels of arrows that end together and keeps them in the panel", () => {
    const tips = [tip(150, 90), tip(151, 91), tip(152, 92), tip(195, 100), tip(100, 3)];
    const boxes = placeLabels(tips, 200, 200).flatMap((l, i) => {
      if (!l) return [];
      const w = l.text.length * 6.3;
      const x = tips[i].x + l.dx - (l.align === "right" ? w : l.align === "center" ? w / 2 : 0);
      return [[x, tips[i].y + l.dy - 7, x + w, tips[i].y + l.dy + 7]];
    });
    expect(boxes.length).toBeGreaterThanOrEqual(4);
    for (const [i, a] of boxes.entries()) {
      expect(a[0] >= 0 && a[1] >= 0 && a[2] <= 200 && a[3] <= 200).toBe(true);
      for (const b of boxes.slice(i + 1)) expect(a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3]).toBe(false);
    }
  });
  it("does not write a name over another arrow's head when there is room elsewhere", () => {
    const [l] = placeLabels([tip(120, 60), tip(140, 60, "b")], 200, 200).slice(0, 1);
    expect([l!.align, l!.dy]).not.toEqual(["left", 0]);
  });
  it("leaves a label out rather than covering another one", () => {
    const out = placeLabels(Array.from({ length: 40 }, () => tip(150, 90)), 200, 200);
    expect(out.some((l) => l === null)).toBe(true);
    expect(out.some(Boolean)).toBe(true);
  });
  it("cuts long names in the middle", () => {
    expect(short("concentration_of_arsenic_ppm")).toBe("concentr…senic_ppm");
    expect(short("Au")).toBe("Au");
  });
});

it("draws bars and areas of very many rows on a log axis", () => {
  vi.stubGlobal("document", {});
  vi.stubGlobal("getComputedStyle", () => ({ getPropertyValue: () => "#888" }));
  const rows = Array.from({ length: 200_000 }, (_, i) => ({ x: i, y: i + 4, series: null }));
  const fields = { x: { title: "x", kind: "int" }, y: { title: "y", kind: "int", log: true } };
  const { spec } = buildSpec({ mark: "area", rows, fields, series: [] }, { mark: "area", x: "k1", y: ["k2"] } as any, "dark", { w: 500, h: 300 });
  expect(spec.encoding.y2).toEqual({ datum: 2 });
});
