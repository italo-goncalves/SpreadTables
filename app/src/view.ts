// Pure helpers for a table's view (sort, filters, Find), kept apart from the grid so they can be tested.

/** The sort after a click on a column's sort toggle. A click cycles ascending → descending
 *  → off and replaces the sort; Shift adds the column as the next key, or flips it. */
export function nextSort(sort: [string, boolean][], col: string, shift: boolean): [string, boolean][] {
  const cur = sort.find(([k]) => k === col);
  if (shift) return cur ? sort.map(([k, a]) => [k, k === col ? !a : a]) : [...sort, [col, true]];
  if (!cur) return [[col, true]];
  return cur[1] ? [[col, false]] : [];
}

/** Does a cell's displayed text match? Same rule as the kernel: case-insensitive substring
 *  or regular expression; empty cells never match. Returns null for an invalid pattern. */
export function matcher(q: string, regex: boolean): ((text: string | null | undefined) => boolean) | null {
  if (!q) return null;
  if (regex) {
    try {
      const re = new RegExp(q, "i");
      return (t) => !!t && re.test(t);
    } catch {
      return null;
    }
  }
  const lq = q.toLowerCase();
  return (t) => !!t && t.toLowerCase().includes(lq);
}
