import { describe, expect, it } from "vitest";
import { nearestSides } from "./edgeSides";

const card = (x: number, y: number, w = 200, h = 100) => ({ x, y, w, h });

describe("arrow sides", () => {
  it("joins facing sides of cards side by side", () => {
    const { from, to } = nearestSides(card(0, 0), card(400, 0));
    expect([from.side, to.side]).toEqual(["right", "left"]);
    expect([from.x, from.y, to.x, to.y]).toEqual([200, 50, 400, 50]);
    expect(nearestSides(card(400, 0), card(0, 0)).from.side).toBe("left");
  });

  it("goes down and up for stacked cards", () => {
    const { from, to } = nearestSides(card(0, 0), card(0, 300));
    expect([from.side, to.side]).toEqual(["bottom", "top"]);
    expect(nearestSides(card(0, 300), card(0, 0)).from.side).toBe("top");
  });

  it("picks the shorter of two corners for diagonal cards", () => {
    // far to the right and a little lower: horizontal is shorter
    expect(nearestSides(card(0, 0), card(500, 150)).from.side).toBe("right");
    // a little to the right and far lower: vertical is shorter
    const { from, to } = nearestSides(card(0, 0), card(150, 500));
    expect([from.side, to.side]).toEqual(["bottom", "top"]);
  });

  it("never leaves through a side facing away", () => {
    const { from, to } = nearestSides(card(0, 0, 600, 100), card(100, 200));
    expect(from.side).toBe("bottom");
    expect(to.side).toBe("top");
  });

  it("falls back to right-to-left when cards overlap", () => {
    const { from, to } = nearestSides(card(0, 0), card(50, 20));
    expect([from.side, to.side]).toEqual(["right", "left"]);
  });
});
