// Where to write the names of loading arrows so that they stay inside the panel and do not
// cover each other.
export interface Tip {
  x: number; // px from the panel's left edge
  y: number; // px from its top edge
  dx: number; // the arrow's direction, px
  dy: number;
  text: string;
}
export interface Label {
  align: "left" | "right" | "center";
  dx: number;
  dy: number;
  text: string;
}

const CHAR = 6.3; // px, a generous average at 11 px
const HALF = 7; // half a line

/** A long name cut in the middle, so its end stays readable. */
export const short = (s: string, n = 18) => (s.length <= n ? s : `${s.slice(0, Math.ceil(n / 2) - 1)}…${s.slice(-Math.floor(n / 2))}`);

/** One label per tip, or null where there is no room; the longest arrows choose first. */
export function placeLabels(tips: Tip[], w: number, h: number): (Label | null)[] {
  const out: (Label | null)[] = tips.map(() => null);
  type Box = [number, number, number, number];
  const taken: Box[] = [];
  const heads = tips.map((t): Box => [t.x - 4, t.y - 4, t.x + 4, t.y + 4]);
  const hits = (a: Box, boxes: Box[]) => boxes.some((b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3]);
  const order = tips.map((_, i) => i).sort((a, b) => Math.hypot(tips[b].dx, tips[b].dy) - Math.hypot(tips[a].dx, tips[a].dy));
  for (const i of order) {
    const t = tips[i];
    const text = short(t.text);
    const tw = text.length * CHAR;
    const side = t.dx >= 0 ? 1 : -1;
    const up = t.dy >= 0 ? 1 : -1; // px run downwards
    // beside the tip, then past it, then further along either side
    const tries: [number, number][] = [[side, 0], [0, up * 13], [side, up * 12], [side, -up * 12], [-side, up * 13], [-side, -up * 13], [-side, 0], [0, -up * 13], [side, up * 24], [side, -up * 24], [0, up * 26]];
    const spots = tries
      .map(([s, dy]) => {
        const x0 = t.x + (s === 0 ? -tw / 2 : s > 0 ? 7 : -7 - tw);
        return { s, dy, box: [x0, t.y + dy - HALF, x0 + tw, t.y + dy + HALF] as Box };
      })
      .filter(({ box }) => box[0] >= 0 && box[1] >= 0 && box[2] <= w && box[3] <= h && !hits(box, taken));
    // better a name over another arrow's head than no name
    const spot = spots.find(({ box }) => !hits(box, heads)) ?? spots[0];
    if (!spot) continue;
    taken.push(spot.box);
    out[i] = { align: spot.s === 0 ? "center" : spot.s > 0 ? "left" : "right", dx: spot.s * 7, dy: spot.dy, text };
  }
  return out;
}
