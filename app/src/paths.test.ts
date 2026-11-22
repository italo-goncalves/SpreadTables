import { describe, expect, it } from "vitest";
import { basename, crumbs, dirname, isAbsolute, join } from "./paths";

describe("paths", () => {
  it("handles POSIX paths", () => {
    expect(basename("/home/a/b.stb")).toBe("b.stb");
    expect(dirname("/home/a/b.stb")).toBe("/home/a");
    expect(dirname("/b.stb")).toBe("/");
    expect(join("/", "x")).toBe("/x");
    expect(crumbs("/home/a").map((c) => c.path)).toEqual(["/", "/home", "/home/a"]);
  });
  it("handles Windows paths", () => {
    expect(isAbsolute("C:/Users")).toBe(true);
    expect(isAbsolute("data.csv")).toBe(false);
    expect(basename("C:/Users/ana/b.stb")).toBe("b.stb");
    expect(basename("C:\\Users\\ana\\b.stb")).toBe("b.stb");
    expect(dirname("C:/b.stb")).toBe("C:/");
    expect(join("C:/", "x")).toBe("C:/x");
    expect(crumbs("C:/Users/ana")).toEqual([
      { label: "C:", path: "C:/" },
      { label: "Users", path: "C:/Users" },
      { label: "ana", path: "C:/Users/ana" },
    ]);
    expect(crumbs("C:/").map((c) => c.label)).toEqual(["C:"]);
  });
});
