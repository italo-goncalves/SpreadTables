import { describe, expect, it } from "vitest";
import { snapBox } from "./grid";

describe("snapBox", () => {
  it("puts every edge on the grid", () => {
    // a 560 × 380 card at (768, 0), resized by about 96 × 72: its right and bottom edges land on grid lines
    expect(snapBox({ x: 768, y: 0, w: 656, h: 452 }, 240, 140)).toEqual({ x: 768, y: 0, w: 648, h: 456 });
    expect(snapBox({ x: 37, y: 13, w: 250, h: 150 }, 240, 140)).toEqual({ x: 48, y: 24, w: 240, h: 144 });
  });

  it("keeps the minimum size", () => {
    expect(snapBox({ x: 0, y: 0, w: 241, h: 141 }, 240, 140)).toEqual({ x: 0, y: 0, w: 240, h: 144 });
    expect(snapBox({ x: 0, y: 0, w: 230, h: 130 }, 240, 140)).toEqual({ x: 0, y: 0, w: 240, h: 140 });
  });
});
