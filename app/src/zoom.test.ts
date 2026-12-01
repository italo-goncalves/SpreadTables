import { describe, expect, it } from "vitest";
import { levelAtOrBelow, MAX_ZOOM, MIN_ZOOM, nearestLevel, stepLevel } from "./zoom";

describe("zoom levels", () => {
  it("steps between neighbouring levels and stops at the ends", () => {
    expect(stepLevel(1, 1)).toBe(1.1);
    expect(stepLevel(1.1, 1)).toBe(1.25);
    expect(stepLevel(1, -1)).toBe(0.9);
    expect(stepLevel(MAX_ZOOM, 1)).toBe(MAX_ZOOM);
    expect(stepLevel(MIN_ZOOM, -1)).toBe(MIN_ZOOM);
  });

  it("moves a zoom between levels to the neighbour on the requested side", () => {
    expect(stepLevel(1.2, 1)).toBe(1.25);
    expect(stepLevel(1.2, -1)).toBe(1.1);
    expect(stepLevel(0.8, -1)).toBe(0.75);
  });

  it("snaps to the nearest level and fits below", () => {
    expect(nearestLevel(1.3)).toBe(1.25);
    expect(nearestLevel(0.05)).toBe(MIN_ZOOM);
    expect(nearestLevel(9)).toBe(MAX_ZOOM);
    expect(levelAtOrBelow(0.6)).toBe(0.5);
    expect(levelAtOrBelow(1)).toBe(1);
    expect(levelAtOrBelow(0.01)).toBe(MIN_ZOOM);
  });
});
