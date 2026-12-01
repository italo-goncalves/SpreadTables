// Where a lineage arrow leaves its source card and enters its target card.

export type Side = "left" | "right" | "top" | "bottom";

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface Anchor {
  x: number;
  y: number;
  side: Side;
}

function anchors(r: Rect): Anchor[] {
  return [
    { x: r.x, y: r.y + r.h / 2, side: "left" },
    { x: r.x + r.w, y: r.y + r.h / 2, side: "right" },
    { x: r.x + r.w / 2, y: r.y, side: "top" },
    { x: r.x + r.w / 2, y: r.y + r.h, side: "bottom" },
  ];
}

const OUT: Record<Side, [number, number]> = { left: [-1, 0], right: [1, 0], top: [0, -1], bottom: [0, 1] };

/** The middle of one side of each card, chosen so the arrow is as short as possible. A side
 *  that faces away from the other point is never used (the arrow would cross its own card);
 *  ties go to left-to-right, the board's reading order. Flow coordinates. */
export function nearestSides(source: Rect, target: Rect): { from: Anchor; to: Anchor } {
  let best: { from: Anchor; to: Anchor; d: number } | null = null;
  for (const a of anchors(source))
    for (const b of anchors(target)) {
      const dx = b.x - a.x,
        dy = b.y - a.y;
      const facesA = OUT[a.side][0] * dx + OUT[a.side][1] * dy >= 0;
      const facesB = OUT[b.side][0] * -dx + OUT[b.side][1] * -dy >= 0;
      if (!facesA || !facesB) continue;
      const d = Math.hypot(dx, dy) + (a.side === "right" && b.side === "left" ? -1e-6 : 0);
      if (!best || d < best.d) best = { from: a, to: b, d };
    }
  if (best) return { from: best.from, to: best.to };
  // overlapping cards: every side faces away somewhere; fall back to right to left
  const [, r] = anchors(source);
  const [l] = anchors(target);
  return { from: r, to: l };
}
