import { describe, expect, it } from "vitest";
import { matcher, nextSort } from "./view";

describe("nextSort", () => {
  it("cycles ascending, descending, off and replaces other keys", () => {
    expect(nextSort([], "a", false)).toEqual([["a", true]]);
    expect(nextSort([["a", true]], "a", false)).toEqual([["a", false]]);
    expect(nextSort([["a", false]], "a", false)).toEqual([]);
    expect(nextSort([["b", true], ["a", true]], "a", false)).toEqual([["a", false]]);
    expect(nextSort([["b", true]], "a", false)).toEqual([["a", true]]);
  });
  it("adds a key or flips it with shift", () => {
    expect(nextSort([["b", true]], "a", true)).toEqual([["b", true], ["a", true]]);
    expect(nextSort([["b", true], ["a", true]], "a", true)).toEqual([["b", true], ["a", false]]);
  });
});

describe("matcher", () => {
  it("matches displayed text like the kernel", () => {
    const m = matcher("apple", false)!;
    expect(m("APPLE pie")).toBe(true);
    expect(m("pear")).toBe(false);
    expect(m(null)).toBe(false);
    expect(matcher("^[ab]", true)!("Banana")).toBe(true);
    expect(matcher("a.c", false)!("abc")).toBe(false);
    expect(matcher("(", true)).toBeNull();
    expect(matcher("", false)).toBeNull();
  });
});
