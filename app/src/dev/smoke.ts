// Development smoke test: walks the interface like a user clicking everything and
// reports failures. Run in the browser console of the dev build:
//   const m = await import("/src/dev/smoke.ts"); await m.runSmoke("/path/to/demo.stb")
// It changes the board (and closes without saving); it never deletes files.
import { columnMenu, rowMenu } from "../components/menus";
import { tableMenu } from "../components/Cards";
import { kernel } from "../kernel/client";
import { usePrefs } from "../prefs";
import { cmd, MenuItem, setTheme, useStore } from "../store";
import type { CalcMeta, PlotMeta, TableMeta } from "../types";

const S = useStore;
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

export interface SmokeReport {
  steps: number;
  problems: string[];
}

function errorsOnScreen(): string[] {
  return [...document.querySelectorAll(".err-box, .card-error")].map((e) => e.textContent?.slice(0, 160) ?? "");
}

export async function runSmoke(boardPath: string): Promise<SmokeReport> {
  const problems: string[] = [];
  const errs: string[] = [];
  let steps = 0;
  const origError = console.error;
  console.error = (...a: unknown[]) => {
    const t = a.map((x) => (x instanceof Error ? x.message : String(x))).join(" ");
    if (!/WebSocket connection|DevTools/.test(t)) errs.push(t.slice(0, 240));
    origError(...(a as []));
  };
  const onErr = (e: ErrorEvent) => errs.push("uncaught: " + e.message);
  window.addEventListener("error", onErr);
  const unsub = S.subscribe((s, p) => {
    for (const t of s.toasts) if (t.kind === "error" && !p.toasts.includes(t)) errs.push("toast: " + t.text);
  });

  const check = async (what: string, ms = 250) => {
    steps++;
    await wait(ms);
    const screen = errorsOnScreen();
    const known = new Set(problems);
    for (const e of [...errs.splice(0), ...screen.map((x) => "on screen: " + x)]) {
      const msg = `${what}: ${e}`;
      if (!known.has(msg)) problems.push(msg);
    }
  };
  const closeDialog = () => S.setState({ dialog: null, menu: null, paletteOpen: false });
  const clickButton = async (label: RegExp) => {
    const b = [...document.querySelectorAll(".dialog-foot button, .popover button")].find((x) => label.test(x.textContent ?? "")) as HTMLButtonElement | undefined;
    if (b && !b.disabled) b.click();
    return !!b;
  };
  const cards = () => S.getState().board.cards;
  const byName = (n: string) => cards().find((c) => c.name === n)!;

  try {
    await kernel.call("open_board", { path: boardPath });
    await check("open board", 1500);
    const mpg = byName("mpg") as TableMeta;
    const iris = byName("iris") as TableMeta;

    // ---- selecting every card renders its inspector
    for (const c of cards()) {
      S.setState({ selected: c.id });
      await check(`select ${c.kind} ${c.name}`, 300);
    }
    // every column of every table in the inspector
    for (const t of cards().filter((c): c is TableMeta => c.kind === "table")) {
      for (const col of t.columns.slice(0, 6)) {
        S.setState({ selected: t.id, selectedCol: { card: t.id, col: col.id } });
        await check(`inspect column ${t.name}.${col.name}`, 150);
      }
    }

    // ---- card menus: open each dialog, then confirm the ones that create something
    const runMenu = async (where: string, items: MenuItem[], confirm: boolean, skip: RegExp) => {
      for (const it of items) {
        if (it === "-" || it.disabled || skip.test(it.label)) continue;
        it.onClick();
        await check(`${where} › ${it.label}`, 350);
        const d = S.getState().dialog;
        if (d && confirm && ["reshape", "formula", "format", "prompt"].includes(d.kind)) {
          await check(`${where} › ${it.label} (dialog open)`, 200);
          closeDialog();
        } else if (d) closeDialog();
      }
    };
    await runMenu("mpg menu", tableMenu(byName("mpg") as TableMeta), true, /Delete|Export|Detach|Duplicate/);
    await runMenu("mpg by year menu", tableMenu(byName("mpg by year") as TableMeta), true, /Delete|Export|Detach/);

    // ---- every reshape dialog, filled with defaults and confirmed
    for (const op of ["pivot", "melt", "group_by", "join", "concat", "transpose", "dedupe"]) {
      S.setState({ dialog: { kind: "reshape", op, card: iris.id } });
      await check(`reshape ${op} dialog`, 400);
      // pick a few columns so the dialog can run
      const pick = [...document.querySelectorAll(".dialog .colpick button")] as HTMLButtonElement[];
      if (op === "pivot" && pick.length > 8) {
        pick[4].click(); // columns: species (second pick group)
        await wait(50);
        (([...document.querySelectorAll(".dialog .colpick")][1] as HTMLElement).querySelectorAll("button")[4] as HTMLButtonElement).click();
        (([...document.querySelectorAll(".dialog .colpick")][2] as HTMLElement).querySelectorAll("button")[0] as HTMLButtonElement).click();
      }
      if (op === "melt" || op === "group_by") ((document.querySelector(".dialog .colpick button:nth-child(5)") as HTMLButtonElement) ?? pick[0])?.click();
      await wait(250);
      await clickButton(/Create table|Apply/);
      await check(`reshape ${op} create`, 800);
      closeDialog();
    }

    // ---- column menu items on a source table (types, insert, rename) and a derived table
    const colItems = columnMenu(byName("mpg") as TableMeta, (byName("mpg") as TableMeta).columns.find((c) => c.name === "model_year")!);
    for (const it of colItems) {
      if (it === "-" || it.disabled) continue;
      if (/Delete column/.test(it.label)) continue;
      it.onClick();
      await check(`column menu › ${it.label}`, 400);
      const d = S.getState().dialog;
      if (d?.kind === "prompt") {
        const inp = document.querySelector(".dialog input.input") as HTMLInputElement | null;
        if (inp) {
          const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
          setter.call(inp, /Rename/.test(it.label) ? "model year" : `new ${steps}`);
          inp.dispatchEvent(new Event("input", { bubbles: true }));
        }
        await wait(80);
        await clickButton(/Rename|Insert/);
        await check(`column menu › ${it.label} (confirmed)`, 500);
      }
      if (d?.kind === "filter") {
        await check("filter popover", 400);
        await clickButton(/Apply/);
        await check("filter apply", 500);
      }
      closeDialog();
    }
    // type changes and back
    const myear = () => (byName("mpg") as TableMeta).columns.find((c) => /model.year/.test(c.name))!;
    for (const k of ["text", "float", "bool", "date", "int"]) {
      await cmd("retype_column", { card: mpg.id, col: myear().id, kind: k });
      await check(`retype model_year to ${k}`, 400);
    }
    for (let i = 0; i < 5; i++) await (await import("../store")).undo();
    await check("undo type changes", 600);

    // ---- row menu actions
    const rows = rowMenu(byName("mpg") as TableMeta, [0, 1, 2], (byName("mpg") as TableMeta).columns.slice(0, 2), 0);
    for (const it of rows) {
      if (it === "-" || it.disabled) continue;
      it.onClick();
      await check(`row menu › ${it.label}`, 500);
      closeDialog();
    }

    // ---- conditional formats of every kind
    for (const kind of ["scale", "bars", "threshold", "topn", "duplicates", "formula"]) {
      S.setState({ dialog: { kind: "format", card: iris.id } });
      await wait(250);
      const tab = [...document.querySelectorAll(".dialog .tabs button")].find((b) => b.textContent && new RegExp(
        { scale: "Colour scale", bars: "Data bars", threshold: "Highlight", topn: "Top", duplicates: "Duplicates", formula: "Formula" }[kind]!).test(b.textContent)) as HTMLButtonElement;
      tab?.click();
      await wait(200);
      await clickButton(/Add rule/);
      await check(`format ${kind}`, 500);
      closeDialog();
    }

    // ---- formula column dialog with a typed formula
    S.setState({ dialog: { kind: "formula", card: iris.id } });
    await check("formula dialog", 300);
    closeDialog();
    await cmd("add_formula_column", { card: iris.id, name: "ratio", text: "=[petal_length] / [petal_width]" });
    await check("formula column", 500);
    await cmd("add_formula_column", { card: iris.id, name: "bad", text: "=UPPER([petal_length])" });
    await check("formula column with a runtime type error", 500);

    // ---- calc card: add, edit, rename, delete values
    const calc = cards().find((c) => c.kind === "calc") as CalcMeta;
    await cmd("add_calc_value", { card: calc.id, name: "iris rows", text: "=COUNTA(iris[species])" });
    await cmd("edit_calc_value", { card: calc.id, value: calc.values[0].id, name: "average mpg" });
    await cmd("edit_calc_value", { card: calc.id, value: calc.values[0].id, text: "=MEDIAN(mpg[mpg])" });
    await check("calc edits", 500);
    await cmd("delete_calc_value", { card: calc.id, value: calc.values[calc.values.length - 1].id });
    await check("calc delete value", 500);

    // ---- every plot mark on a plot card, then switch its table
    const plot = cards().find((c) => c.kind === "plot") as PlotMeta;
    S.setState({ selected: plot.id });
    for (const mark of ["point", "line", "bar", "area", "histogram", "box", "heatmap", "pairs"]) {
      await cmd("edit_plot", { card: plot.id, spec: { mark } });
      await check(`plot mark ${mark}`, 500);
    }
    await cmd("set_plot_input", { card: plot.id, input: iris.id });
    await check("plot switched to another table", 700);
    await cmd("new_plot", { card: (byName("mpg by year") as TableMeta).id });
    await check("new plot", 700);

    // ---- other dialogs and the palette
    for (const kind of ["console", "prefs"] as const) {
      S.setState({ dialog: { kind } });
      await check(`${kind} dialog`, 400);
      closeDialog();
    }
    S.setState({ paletteOpen: true });
    await check("palette", 300);
    closeDialog();
    const sc = await kernel.call("export_script", {});
    if (!sc?.text?.includes("import pandas")) problems.push("script export: no script text");
    S.setState({ dialog: { kind: "script", text: sc.text } });
    await check("script dialog", 300);
    closeDialog();

    // ---- preferences at their extremes, both themes, layout
    const p = usePrefs.getState();
    for (const [k, v] of [
      ["uiScale", 1.5], ["uiScale", 0.8], ["uiScale", 1], ["digits", 3], ["digits", 12],
      ["statsByDefault", true], ["minimap", false], ["snapToGrid", true], ["zoomSpeed", 2],
    ] as const) {
      p.setPref(k as any, v as any);
      await check(`pref ${k}=${v}`, 300);
    }
    setTheme("light");
    await check("light theme", 500);
    setTheme("dark");
    window.dispatchEvent(new Event("st-arrange"));
    await check("arrange", 1000);
    for (let z = 0; z < 6; z++) window.dispatchEvent(new CustomEvent("st-zoom", { detail: z < 3 ? "in" : "out" }));
    await check("zoom keys", 400);
    p.reset();
    await check("reset prefs", 300);

    // ---- undo everything, then redo a little
    for (let i = 0; i < 60 && S.getState().board.can_undo; i++) await (await import("../store")).undo();
    await check("undo all", 1500);
    for (let i = 0; i < 5 && S.getState().board.can_redo; i++) await (await import("../store")).redo();
    await check("redo", 1000);

    // ---- duplicate and delete cards last
    await cmd("duplicate_card", { card: (byName("iris") as TableMeta).id });
    await check("duplicate card", 500);
    const copy = cards().find((c) => c.name.startsWith("iris copy"));
    if (copy) await cmd("delete_card", { card: copy.id });
    await check("delete card", 500);
  } catch (e) {
    problems.push("harness: " + (e as Error).message);
  } finally {
    console.error = origError;
    window.removeEventListener("error", onErr);
    unsub();
    S.setState({ dialog: null, menu: null, paletteOpen: false });
  }
  return { steps, problems };
}
