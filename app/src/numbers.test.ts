import { describe, expect, it } from "vitest";
import { clampNumber, parseNumber, withinLimits } from "./numbers";

describe("parseNumber", () => {
  it("accepts a decimal comma or point", () => {
    expect(parseNumber("2,5")).toBe(2.5);
    expect(parseNumber("2.5")).toBe(2.5);
    expect(parseNumber(" -0,25 ")).toBe(-0.25);
    expect(parseNumber(",5")).toBe(0.5);
    expect(parseNumber("1e3")).toBe(1000);
  });

  it("reads thousands separators when both marks appear", () => {
    expect(parseNumber("1.234,5")).toBe(1234.5);
    expect(parseNumber("1,234.5")).toBe(1234.5);
    expect(parseNumber("1 234,5")).toBe(1234.5);
  });

  it("returns null for empty or unreadable text", () => {
    expect(parseNumber("")).toBeNull();
    expect(parseNumber("  ")).toBeNull();
    expect(parseNumber("abc")).toBeNull();
    expect(parseNumber("1,2,3")).toBeNull();
    expect(parseNumber("-")).toBeNull();
  });
});

describe("clampNumber and withinLimits", () => {
  it("rounds whole numbers and keeps values inside the limits", () => {
    expect(clampNumber(2.6, { integer: true, min: 1 })).toBe(3);
    expect(clampNumber(0, { min: 1 })).toBe(1);
    expect(clampNumber(50, { max: 20 })).toBe(20);
    expect(withinLimits(5, { min: 2, max: 20, integer: true })).toBe(true);
    expect(withinLimits(1, { min: 2 })).toBe(false);
    expect(withinLimits(2.5, { integer: true })).toBe(false);
  });
});
