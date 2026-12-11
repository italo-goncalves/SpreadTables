/** The board's grid, in board units (the dotted background and "snap to grid" use the same step). */
export const GRID = 24;

export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}

/**
 * A resized card with every edge on the grid: the edges, not the size, are rounded, so a card
 * that started off the grid lines up with its neighbours. Never smaller than the minimum size.
 */
export function snapBox({ x, y, w, h }: Box, minW: number, minH: number, step = GRID): Box {
  const r = (v: number) => Math.round(v / step) * step;
  const left = r(x);
  const top = r(y);
  return { x: left, y: top, w: Math.max(minW, r(x + w) - left), h: Math.max(minH, r(y + h) - top) };
}
