// Dialog choices remembered until the app closes (never saved, and not kept across restarts).
//
// Options (tabs, toggles, settings) are remembered per dialog kind and apply on every card.
// Column choices are remembered per board and card, so a dialog never offers a column the table
// does not have: callers pass `clean` to drop columns deleted since.

import { Dispatch, SetStateAction, useCallback, useState } from "react";
import { useStore } from "./store";
import type { TableMeta } from "./types";

const memory = new Map<string, unknown>();

function fullKey(key: string, card?: string) {
  return card ? `${useStore.getState().board.board_id ?? ""}|${card}|${key}` : key;
}

export function recall<T>(key: string, card?: string): T | undefined {
  return memory.get(fullKey(key, card)) as T | undefined;
}

export function remember<T>(key: string, value: T, card?: string) {
  memory.set(fullKey(key, card), value);
}

export function forget(key: string, card?: string) {
  memory.delete(fullKey(key, card));
}

/** useState whose value is remembered for the session. Only changes the user makes are
 *  remembered (not the initial value). With `fresh`, the remembered value is not used, for
 *  example when a dialog edits something that already exists. */
export function useRemembered<T>(
  key: string,
  initial: T | (() => T),
  opts: { card?: string; fresh?: boolean; clean?: (v: T) => T | undefined } = {},
): [T, Dispatch<SetStateAction<T>>] {
  const k = fullKey(key, opts.card);
  const [v, setV] = useState<T>(() => {
    const init = () => (typeof initial === "function" ? (initial as () => T)() : initial);
    if (opts.fresh || !memory.has(k)) return init();
    const m = memory.get(k) as T;
    const c = opts.clean ? opts.clean(m) : m;
    return c === undefined ? init() : c;
  });
  const set = useCallback<Dispatch<SetStateAction<T>>>(
    (x) =>
      setV((prev) => {
        const next = typeof x === "function" ? (x as (p: T) => T)(prev) : x;
        memory.set(k, next);
        return next;
      }),
    [k],
  );
  return [v, set];
}

// ---- cleaners for remembered column choices ----

const has = (meta: TableMeta | undefined, id: string | null | undefined) => !!meta && !!id && meta.columns.some((c) => c.id === id);

/** Column ids that still exist. */
export const keepCols = (meta: TableMeta | undefined) => (ids: string[]) => ids.filter((id) => has(meta, id));

/** A single column id, or undefined (use the default) when it no longer exists. */
export const keepCol =
  (meta: TableMeta | undefined) =>
  <T extends string | null>(id: T): T | undefined =>
    id === null || has(meta, id) ? id : undefined;
