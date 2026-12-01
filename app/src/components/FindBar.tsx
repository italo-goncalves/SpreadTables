// Find (Ctrl+F): a bar on a table card that steps through the cells whose displayed text
// matches, among the rows the view shows. The kernel searches the whole table in row chunks
// (progress, Stop) and steps between matches; the grid highlights matches on screen itself,
// from the same displayed text.

import { useEffect, useRef, useState } from "react";
import { create } from "zustand";
import { kernel } from "../kernel/client";
import { usePrefs } from "../prefs";
import { recall, remember, useRemembered } from "../remember";
import { card as getCard, reportError, useStore } from "../store";
import type { TableMeta } from "../types";
import { matcher } from "../view";
import { I } from "./icons";

export { matcher };

/** About this many cells per kernel request: formatting numbers costs ~1.5 µs a cell,
 *  so a chunk takes under half a second and Stop answers quickly. */
const CHUNK_CELLS = 300_000;

export interface FindState {
  q: string;
  regex: boolean;
  cols: string[] | null; // null = all columns
  focus: number; // bumped to focus and select the input again
  current: { row: number; col: string } | null; // the match the grid shows as current
}

export const useFind = create<{ bars: Record<string, FindState> }>(() => ({ bars: {} }));

/** The cell selected in each table's grid, in view rows (TableGrid keeps it up to date). */
export const currentCell = new Map<string, { row: number; col: string | null }>();

/** Ask the grid of a card to show and select a view cell. */
export const useGoto = create<{ goto: { card: string; row: number; col: string; n: number } | null }>(() => ({ goto: null }));
let gotoN = 0;

export function openFind(cardId: string) {
  const bars = useFind.getState().bars;
  const cur = bars[cardId];
  useFind.setState({
    bars: {
      ...bars,
      [cardId]: cur
        ? { ...cur, focus: cur.focus + 1 }
        : // reopened: the card's last query, with the remembered toggles
          { q: recall<string>("find.q", cardId) ?? "", regex: !!recall<boolean>("find.regex"), cols: null, focus: 1, current: null },
    },
  });
  useStore.setState({ selected: cardId });
}

export function closeFind(cardId: string) {
  const { [cardId]: _gone, ...rest } = useFind.getState().bars;
  void _gone;
  useFind.setState({ bars: rest });
}

type Status =
  | { kind: "idle" }
  | { kind: "searching"; done: number; found: number }
  | { kind: "stopped"; done: number; found: number }
  | { kind: "ready"; total: number; index: number | null }
  | { kind: "none"; hidden: number }
  | { kind: "error"; text: string };

export function FindBar({ cardId }: { cardId: string }) {
  const st = useFind((s) => s.bars[cardId]);
  const selCol = useStore((s) => (s.selectedCol?.card === cardId ? s.selectedCol.col : null));
  const meta = useStore((s) => s.board.cards.find((c) => c.id === cardId)) as TableMeta | undefined;
  const digits = usePrefs((p) => p.digits);
  // limit to the selected column: an option, remembered for the session
  const [inCol, setInCol] = useRemembered("find.inColumn", true);
  const [status, setStatus] = useState<Status>({ kind: "idle" });
  const input = useRef<HTMLInputElement>(null);
  const run = useRef(0); // bumped to cancel a search in progress
  const searched = useRef<string | null>(null); // the search the kernel holds results for

  const colName = selCol ? meta?.columns.find((c) => c.id === selCol)?.name : undefined;
  const cols = inCol && colName ? [selCol!] : null;

  const update = (p: Partial<FindState>) => useFind.setState((s) => ({ bars: { ...s.bars, [cardId]: { ...s.bars[cardId], ...p } } }));

  useEffect(() => {
    input.current?.focus();
    input.current?.select();
  }, [st?.focus]);

  // keep the grid's highlight in step with the column scope
  useEffect(() => {
    if (st && JSON.stringify(st.cols) !== JSON.stringify(cols)) update({ cols });
  }, [JSON.stringify(cols), !!st]);

  const params = () => ({ card: cardId, q: st.q, regex: st.regex, cols, digits });
  const searchKey = () => JSON.stringify([params(), meta?.version, meta?.view]);

  /** Search the whole view in chunks. Returns false when stopped or failed. */
  const search = async (): Promise<boolean> => {
    const my = ++run.current;
    const p = params();
    const ncols = cols?.length ?? meta?.columns.length ?? 1;
    const step = Math.max(1000, Math.floor(CHUNK_CELLS / Math.max(1, ncols)));
    searched.current = null;
    let r0 = 0;
    let n = meta?.nview ?? 0;
    try {
      for (;;) {
        const r = await kernel.call("find", { ...p, r0, r1: r0 + step });
        if (my !== run.current) return false;
        n = r.nview;
        r0 = Math.min(r0 + step, n);
        if (r.done) break;
        setStatus({ kind: "searching", done: r0 / Math.max(1, n), found: r.found });
      }
    } catch (e) {
      if (my === run.current) setStatus({ kind: "error", text: (e as Error).message });
      return false;
    }
    searched.current = searchKey();
    return true;
  };

  const step = async (backward: boolean, again = true) => {
    if (!st?.q) return;
    if (matcher(st.q, st.regex) === null) {
      setStatus({ kind: "error", text: "This is not a valid regular expression." });
      return;
    }
    if (searched.current !== searchKey() && status.kind !== "stopped") {
      if (!(await search())) return;
    }
    const from = currentCell.get(cardId) ?? { row: -1, col: null };
    try {
      const r = await kernel.call("find_step", { ...params(), row: from.row, col: from.col, backward });
      if (r.stale) {
        searched.current = null;
        if (again) return step(backward, false);
        return;
      }
      if (!r.total) {
        const m = getCard(cardId) as TableMeta | undefined;
        const filtered = !!m && (Object.keys(m.view.filters).length > 0 || !!m.view.rows);
        const hidden = filtered ? (await kernel.call("find_hidden", params())).hidden : 0;
        setStatus({ kind: "none", hidden });
        update({ current: null });
        return;
      }
      setStatus((s) => (s.kind === "stopped" ? s : { kind: "ready", total: r.total, index: r.index }));
      update({ current: { row: r.row, col: r.col } });
      useGoto.setState({ goto: { card: cardId, row: r.row, col: r.col, n: ++gotoN } });
    } catch (e) {
      reportError(e);
    }
  };

  // search as you type (debounced), then go to the first match after the selected cell
  useEffect(() => {
    if (!st) return;
    run.current++;
    searched.current = null;
    if (!st.q) {
      setStatus({ kind: "idle" });
      return;
    }
    const t = setTimeout(() => step(false), 250);
    return () => clearTimeout(t);
  }, [st?.q, st?.regex, JSON.stringify(cols), digits]);

  if (!st || !meta) return null;

  const close = () => {
    run.current++;
    closeFind(cardId);
  };
  let info = "";
  if (status.kind === "searching") info = `Searching… ${Math.round(status.done * 100)}%`;
  else if (status.kind === "stopped") info = `Stopped at ${Math.round(status.done * 100)}%: ${status.found.toLocaleString()} found`;
  else if (status.kind === "ready") info = `${status.index?.toLocaleString() ?? "–"} of ${status.total.toLocaleString()}`;
  else if (status.kind === "none") info = status.hidden ? `No matches (${status.hidden.toLocaleString()} in rows hidden by filters)` : "No matches";
  else if (status.kind === "error") info = status.text;

  return (
    <div className="find-bar nodrag nowheel" onKeyDown={(e) => e.stopPropagation()}>
      <I.search />
      <input
        ref={input}
        className="input"
        placeholder={colName && inCol ? `Find in ${colName}` : "Find in table"}
        value={st.q}
        aria-label="Find"
        onChange={(e) => {
          update({ q: e.target.value });
          remember("find.q", e.target.value, cardId);
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            step(e.shiftKey);
          } else if (e.key === "Escape") {
            e.preventDefault();
            close();
          } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
            e.preventDefault();
            input.current?.select();
          }
        }}
      />
      <span className={`find-info small${status.kind === "error" ? " err" : ""}`} aria-live="polite">
        {info}
      </span>
      {status.kind === "searching" && (
        <button
          className="btn"
          onClick={() => {
            run.current++;
            setStatus({ kind: "stopped", done: status.done, found: status.found });
          }}
        >
          Stop
        </button>
      )}
      <button
        className={`btn toggle${st.regex ? " on" : ""}`}
        title="Regular expression"
        aria-pressed={st.regex}
        onClick={() => {
          update({ regex: !st.regex });
          remember("find.regex", !st.regex);
        }}
      >
        .*
      </button>
      {colName && (
        <button className={`btn toggle${inCol ? " on" : ""}`} title={`Only in the selected column, ${colName}`} aria-pressed={inCol} onClick={() => setInCol(!inCol)}>
          in {colName}
        </button>
      )}
      <button className="btn icon" title="Previous match (Shift+Enter)" aria-label="Previous match" onClick={() => step(true)}>
        ↑
      </button>
      <button className="btn icon" title="Next match (Enter)" aria-label="Next match" onClick={() => step(false)}>
        ↓
      </button>
      <button className="btn icon" title="Close (Esc)" aria-label="Close find" onClick={close}>
        <I.close />
      </button>
    </div>
  );
}
