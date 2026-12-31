import { beforeEach, describe, expect, it, vi } from "vitest";

const calls: string[] = [];
let found: unknown[] = [];
vi.mock("./kernel/client", () => ({
  isTauri: false,
  KernelError: class extends Error {},
  kernel: {
    on: () => {},
    onState: () => {},
    call: async (m: string) => {
      calls.push(m);
      return m === "recovered_boards" ? found : m === "restore_boards" ? { boards: 1, failed: [] } : {};
    },
  },
}));
const { offerRecovery } = await import("./actions");
const { useStore } = await import("./store");

const dialog = async (kind: string) => {
  await vi.waitFor(() => expect(useStore.getState().dialog?.kind).toBe(kind));
  return useStore.getState().dialog as any;
};
const close = () => useStore.setState({ dialog: null });

describe("offering unsaved boards after a crash", () => {
  beforeEach(() => {
    calls.length = 0;
    found = [{ name: "a.stb", path: null, newer: false, cards: 1, time: 0 }];
    close();
  });
  it("asks nothing when nothing was left", async () => {
    found = [];
    await offerRecovery();
    expect(useStore.getState().dialog).toBeNull();
  });
  it("restores, and asks once when the page starts it twice", async () => {
    const both = [offerRecovery(), offerRecovery()];
    (await dialog("recover")).onChoose("restore");
    close();
    await Promise.all(both);
    expect(calls).toEqual(["recovered_boards", "restore_boards"]);
  });
  it("keeps the copies when the dialog is closed", async () => {
    const p = offerRecovery();
    await dialog("recover");
    close();
    await p;
    expect(calls).toEqual(["recovered_boards"]);
  });
  it("discards only after a second yes, and asks again after a no", async () => {
    const p = offerRecovery();
    (await dialog("recover")).onChoose("discard");
    close();
    await dialog("confirm");
    close(); // cancelled
    (await dialog("recover")).onChoose("discard");
    close();
    (await dialog("confirm")).onOk();
    close();
    await p;
    expect(calls).toEqual(["recovered_boards", "recovered_boards", "discard_recovered"]);
  });
});
