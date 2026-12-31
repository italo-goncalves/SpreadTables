import { expect, it, vi } from "vitest";

const calls: string[] = [];
vi.mock("./actions", () => ({
  isBoard: (p: string) => p.endsWith(".stb"),
  importFile: async (p: string, into?: string) => void calls.push(`fill ${into} ${p}`),
  openPath: async (p: string) => void calls.push(`open ${p}`),
}));
vi.mock("./store", () => ({
  card: (id: string) => ({ id, kind: "table", blank: true }),
  useStore: { getState: () => ({ dialog: null, dropping: null }), setState: () => {} },
}));
vi.mock("./prefs", () => ({ usePrefs: {} }));

it("fills the table before a board dropped with the file opens in its own tab", async () => {
  vi.stubGlobal("document", { elementFromPoint: () => ({ closest: () => ({ getAttribute: () => "c1" }) }) });
  const { onFileDrag } = await import("./dnd");
  await onFileDrag({ type: "drop", position: { x: 1, y: 1 }, paths: ["other.stb", "a.csv", "b.csv"] }, 1);
  expect(calls).toEqual(["fill c1 a.csv", "open other.stb", "open b.csv"]);
});
