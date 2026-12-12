// Sort by several columns: a small box next to the format bar's sort button. Each row is one
// sort key, most important first; Apply sends them all as one sort (the "sort" command).
import { useEffect, useRef, useState } from "react";
import { card as getCard, cmd, useStore } from "../store";
import type { TableMeta } from "../types";
import { I } from "./icons";

type Key = [col: string, asc: boolean];

const close = () => useStore.setState({ dialog: null });

export function SortPopover({ cardId, cols, x, y }: { cardId: string; cols?: string[]; x: number; y: number }) {
  const meta = getCard(cardId) as TableMeta | undefined;
  const box = useRef<HTMLDivElement>(null);
  // start from the sort in use; else from the selected columns, ascending
  const [keys, setKeys] = useState<Key[]>(() => {
    if (meta?.view.sort.length) return meta.view.sort.map(([c, a]) => [c, a] as Key);
    const start = (cols ?? []).filter((c) => meta?.columns.some((m) => m.id === c));
    return (start.length ? start : meta?.columns[0] ? [meta.columns[0].id] : []).map((c) => [c, true] as Key);
  });
  useEffect(() => {
    box.current?.querySelector<HTMLElement>("select")?.focus();
  }, []);
  if (!meta) return null;
  const used = new Set(keys.map(([c]) => c));
  const free = meta.columns.filter((c) => !used.has(c.id));
  const setKey = (i: number, k: Key) => setKeys(keys.map((x, j) => (j === i ? k : x)));
  const move = (i: number) => {
    const next = [...keys];
    [next[i - 1], next[i]] = [next[i], next[i - 1]];
    setKeys(next);
  };
  const apply = async (next: Key[]) => {
    await (next.length ? cmd("sort", { card: cardId, keys: next }) : cmd("clear_sort", { card: cardId }));
    close();
  };
  const left = Math.max(8, Math.min(x, window.innerWidth - 340));
  const top = Math.max(8, Math.min(y, window.innerHeight - 120 - keys.length * 36));
  return (
    <div className="scrim" style={{ background: "transparent", display: "block" }} onMouseDown={(e) => e.target === e.currentTarget && close()}>
      <div
        ref={box}
        className="popover sort-pop"
        role="dialog"
        aria-label={`Sort ${meta.name}`}
        style={{ left, top }}
        onKeyDown={(e) => {
          e.stopPropagation();
          if (e.key === "Escape") close();
          else if (e.key === "Enter" && !(e.target as HTMLElement).matches("button")) {
            e.preventDefault();
            apply(keys);
          }
        }}
      >
        <div style={{ fontWeight: 600, marginBottom: 8 }}>Sort by several columns</div>
        {keys.length === 0 && <div className="muted small">No sort: rows keep the table's own order.</div>}
        <ol className="sort-keys">
          {keys.map(([col, asc], i) => (
            <li key={i}>
              <span className="muted small">{i === 0 ? "By" : "then"}</span>
              <select className="input" aria-label={`Sort column ${i + 1}`} value={col} onChange={(e) => setKey(i, [e.target.value, asc])}>
                {meta.columns
                  .filter((c) => c.id === col || !used.has(c.id))
                  .map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
              </select>
              <select className="input sort-dir" aria-label={`Order of sort column ${i + 1}`} value={asc ? "asc" : "desc"} onChange={(e) => setKey(i, [col, e.target.value === "asc"])}>
                <option value="asc">A→Z, 1→9</option>
                <option value="desc">Z→A, 9→1</option>
              </select>
              <button className="btn icon" title="Sort by this one earlier" aria-label="Move up" disabled={i === 0} onClick={() => move(i)}>
                ↑
              </button>
              <button className="btn icon" title="Remove this column from the sort" aria-label="Remove" onClick={() => setKeys(keys.filter((_, j) => j !== i))}>
                <I.close />
              </button>
            </li>
          ))}
        </ol>
        <button className="btn" disabled={!free.length} title={free.length ? undefined : "Every column is in the sort"} onClick={() => setKeys([...keys, [free[0].id, true]])}>
          <I.plus /> Add column
        </button>
        <div style={{ display: "flex", gap: 6, justifyContent: "flex-end", marginTop: 10 }}>
          <button className="btn" disabled={!meta.view.sort.length} title={meta.view.sort.length ? undefined : "This table is not sorted"} onClick={() => apply([])}>
            Clear sort
          </button>
          <button className="btn primary" onClick={() => apply(keys)}>
            Apply sort
          </button>
        </div>
      </div>
    </div>
  );
}
