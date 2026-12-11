/**
 * Numbers typed by people: "2,5" and "2.5" are the same value, and so are "1.234,5" and "1,234.5"
 * (when both separators appear, the last one is the decimal mark). Returns null for anything that
 * is not a finite number, including an empty field.
 */
export function parseNumber(text: string): number | null {
  let s = text.trim().replace(/[\s  ]/g, "");
  if (s === "") return null;
  const comma = s.lastIndexOf(",");
  const dot = s.lastIndexOf(".");
  if (comma >= 0 && dot >= 0) s = comma > dot ? s.replace(/\./g, "").replace(",", ".") : s.replace(/,/g, "");
  else if (comma >= 0) {
    if (s.indexOf(",") !== comma) return null;
    s = s.replace(",", ".");
  }
  if (!/^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(s)) return null;
  const v = Number(s);
  return Number.isFinite(v) ? v : null;
}

export interface NumberLimits {
  min?: number;
  max?: number;
  integer?: boolean;
}

/** The value brought inside the limits: rounded first when only whole numbers are allowed. */
export function clampNumber(v: number, { min, max, integer }: NumberLimits): number {
  let x = integer ? Math.round(v) : v;
  if (min !== undefined) x = Math.max(min, x);
  if (max !== undefined) x = Math.min(max, x);
  return x;
}

/** True when the value is already inside the limits, so it can be used while the person is still typing. */
export function withinLimits(v: number, { min, max, integer }: NumberLimits): boolean {
  return (!integer || Number.isInteger(v)) && (min === undefined || v >= min) && (max === undefined || v <= max);
}
