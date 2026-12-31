import { describe, expect, it } from "vitest";
import { closeMessage, unsavedBoards } from "./closing";

describe("closing with unsaved work", () => {
  it("finds unsaved boards in every tab, not only the one shown", () => {
    const tab = (name: string, modified: boolean) => ({ id: name, name, path: null, modified }) as any;
    expect(unsavedBoards({ tabs: [tab("a", false), tab("b", true), tab("c", true)] })).toEqual(["b", "c"]);
    expect(unsavedBoards({})).toEqual([]);
  });
  it("names the boards, and counts the rest of a long list", () => {
    expect(closeMessage(["demo.stb"])).toContain("This board has");
    expect(closeMessage(Array.from({ length: 10 }, (_, i) => `b${i}`))).toContain("and 2 more");
  });
});
