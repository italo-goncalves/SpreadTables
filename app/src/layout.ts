// Automatic board layout: a layered (Sugiyama-style) drawing of the lineage graph.
//
// 1. Break cycles (formula links can point both ways) by dropping DFS back edges.
// 2. Assign layers by longest path, then pull each source next to its first child.
// 3. Split edges that skip layers with dummy nodes, so they take part in ordering.
// 4. Order each layer to reduce crossings: barycentre sweeps down and up, then adjacent
//    swaps (transpose), keeping the best ordering seen.
// 5. Place layers as columns (left to right) and nodes within a column near the average
//    height of their neighbours, without overlaps.
// Disconnected parts are laid out separately and stacked; lone cards share a column.

export interface LNode {
  id: string;
  w: number;
  h: number;
}
export interface LEdge {
  from: string;
  to: string;
}
export interface LayoutOptions {
  gapX?: number;
  gapY?: number;
  x0?: number;
  y0?: number;
  componentGap?: number;
}

interface V {
  id: string;
  w: number;
  h: number;
  dummy: boolean;
  layer: number;
  order: number;
  y: number;
}

export function countCrossings(layers: string[][], edges: [string, string][]): number {
  const pos = new Map<string, number>();
  const layerOf = new Map<string, number>();
  layers.forEach((l, i) => l.forEach((id, j) => (pos.set(id, j), layerOf.set(id, i))));
  let total = 0;
  for (let i = 0; i + 1 < layers.length; i++) {
    const es = edges
      .filter(([a, b]) => layerOf.get(a) === i && layerOf.get(b) === i + 1)
      .map(([a, b]) => [pos.get(a)!, pos.get(b)!] as const);
    for (let p = 0; p < es.length; p++)
      for (let q = p + 1; q < es.length; q++) {
        const [a1, b1] = es[p];
        const [a2, b2] = es[q];
        if ((a1 - a2) * (b1 - b2) < 0) total++;
      }
  }
  return total;
}

function components(ids: string[], edges: LEdge[]): string[][] {
  const parent = new Map(ids.map((i) => [i, i]));
  const find = (x: string): string => {
    while (parent.get(x) !== x) {
      parent.set(x, parent.get(parent.get(x)!)!);
      x = parent.get(x)!;
    }
    return x;
  };
  for (const e of edges) parent.set(find(e.from), find(e.to));
  const groups = new Map<string, string[]>();
  for (const id of ids) {
    const r = find(id);
    if (!groups.has(r)) groups.set(r, []);
    groups.get(r)!.push(id);
  }
  return [...groups.values()];
}

function layoutComponent(nodes: LNode[], edgesIn: LEdge[], o: Required<LayoutOptions>) {
  const ids = nodes.map((n) => n.id);
  const byId = new Map(nodes.map((n) => [n.id, n]));
  // 1. acyclic: DFS in node order, drop back edges
  const out = new Map<string, string[]>(ids.map((i) => [i, []]));
  const seen = new Set<string>();
  for (const e of edgesIn) {
    const k = e.from + "\u0000" + e.to;
    if (e.from === e.to || seen.has(k)) continue;
    seen.add(k);
    out.get(e.from)!.push(e.to);
  }
  const state = new Map<string, number>();
  const dag: [string, string][] = [];
  const visit = (u: string) => {
    state.set(u, 1);
    for (const v of out.get(u)!) {
      const s = state.get(v);
      if (s === 1) continue; // back edge: ignored for layering
      dag.push([u, v]);
      if (!s) visit(v);
    }
    state.set(u, 2);
  };
  for (const id of ids) if (!state.get(id)) visit(id);

  // 2. layers: longest path from sources
  const preds = new Map<string, string[]>(ids.map((i) => [i, []]));
  const succs = new Map<string, string[]>(ids.map((i) => [i, []]));
  for (const [a, b] of dag) {
    preds.get(b)!.push(a);
    succs.get(a)!.push(b);
  }
  const layer = new Map<string, number>();
  const indeg = new Map(ids.map((i) => [i, preds.get(i)!.length]));
  const queue = ids.filter((i) => indeg.get(i) === 0);
  for (const i of queue) layer.set(i, 0);
  while (queue.length) {
    const u = queue.shift()!;
    for (const v of succs.get(u)!) {
      layer.set(v, Math.max(layer.get(v) ?? 0, layer.get(u)! + 1));
      indeg.set(v, indeg.get(v)! - 1);
      if (indeg.get(v) === 0) queue.push(v);
    }
  }
  // pull sources right, next to their nearest child (shorter edges)
  for (const id of ids)
    if (preds.get(id)!.length === 0 && succs.get(id)!.length) layer.set(id, Math.min(...succs.get(id)!.map((s) => layer.get(s)!)) - 1);

  // 3. dummy nodes for long edges
  const verts = new Map<string, V>();
  for (const id of ids) {
    const n = byId.get(id)!;
    verts.set(id, { id, w: n.w, h: n.h, dummy: false, layer: layer.get(id)!, order: 0, y: 0 });
  }
  const pairs: [string, string][] = [];
  let dn = 0;
  for (const [a, b] of dag) {
    let prev = a;
    for (let l = layer.get(a)! + 1; l < layer.get(b)!; l++) {
      const d = `\u0001d${dn++}`;
      verts.set(d, { id: d, w: 0, h: 16, dummy: true, layer: l, order: 0, y: 0 });
      pairs.push([prev, d]);
      prev = d;
    }
    pairs.push([prev, b]);
  }
  const nLayers = Math.max(...[...verts.values()].map((v) => v.layer)) + 1;
  let layers: string[][] = Array.from({ length: nLayers }, () => []);
  // initial order: DFS order from sources keeps related cards together
  const up = new Map<string, string[]>();
  const down = new Map<string, string[]>();
  for (const v of verts.keys()) (up.set(v, []), down.set(v, []));
  for (const [a, b] of pairs) (down.get(a)!.push(b), up.get(b)!.push(a));
  const placed = new Set<string>();
  const place = (v: string) => {
    if (placed.has(v)) return;
    placed.add(v);
    layers[verts.get(v)!.layer].push(v);
    for (const c of down.get(v)!) place(c);
  };
  for (const id of ids) if (!up.get(id)!.length) place(id);
  for (const v of verts.keys()) place(v);

  // 4. crossing reduction
  const bary = (v: string, nbrs: string[], ref: Map<string, number>) =>
    nbrs.length ? nbrs.reduce((s, n) => s + ref.get(n)!, 0) / nbrs.length : -1;
  const posMap = (ls: string[][]) => {
    const m = new Map<string, number>();
    ls.forEach((l) => l.forEach((v, j) => m.set(v, j)));
    return m;
  };
  const sortLayer = (l: string[], nb: Map<string, string[]>, ref: Map<string, number>) => {
    const keyed = l.map((v, j) => ({ v, j, k: bary(v, nb.get(v)!, ref) }));
    // nodes without neighbours keep their slot
    const fixed = keyed.filter((x) => x.k < 0);
    const movable = keyed.filter((x) => x.k >= 0).sort((a, b) => a.k - b.k || a.j - b.j);
    const res: string[] = new Array(l.length);
    for (const f of fixed) res[f.j] = f.v;
    let mi = 0;
    for (let j = 0; j < res.length; j++) if (res[j] === undefined) res[j] = movable[mi++].v;
    return res;
  };
  let best = layers.map((l) => [...l]);
  let bestC = countCrossings(best, pairs);
  for (let it = 0; it < 24 && bestC > 0; it++) {
    if (it % 2 === 0) for (let i = 1; i < nLayers; i++) layers[i] = sortLayer(layers[i], up, posMap(layers));
    else for (let i = nLayers - 2; i >= 0; i--) layers[i] = sortLayer(layers[i], down, posMap(layers));
    // transpose: swap neighbours while it helps
    let improved = true;
    while (improved) {
      improved = false;
      for (const l of layers)
        for (let j = 0; j + 1 < l.length; j++) {
          const before = countCrossings(layers, pairs);
          [l[j], l[j + 1]] = [l[j + 1], l[j]];
          if (countCrossings(layers, pairs) < before) improved = true;
          else [l[j], l[j + 1]] = [l[j + 1], l[j]];
        }
    }
    const c = countCrossings(layers, pairs);
    if (c < bestC) {
      bestC = c;
      best = layers.map((l) => [...l]);
    }
  }
  layers = best;

  // 5. coordinates
  const colW = layers.map((l) => Math.max(0, ...l.map((v) => verts.get(v)!.w)));
  const colX: number[] = [];
  let x = 0;
  for (let i = 0; i < nLayers; i++) {
    colX.push(x);
    x += colW[i] + (colW[i] > 0 ? o.gapX : o.gapX / 2);
  }
  // initial stacking
  for (const l of layers) {
    let y = 0;
    for (const v of l) {
      verts.get(v)!.y = y;
      y += verts.get(v)!.h + o.gapY;
    }
  }
  const center = (v: string) => verts.get(v)!.y + verts.get(v)!.h / 2;
  const pack = (l: string[]) => {
    // keep order, remove overlaps: push down, then pull up from the bottom
    for (let j = 1; j < l.length; j++) {
      const a = verts.get(l[j - 1])!;
      const b = verts.get(l[j])!;
      b.y = Math.max(b.y, a.y + a.h + o.gapY);
    }
    for (let j = l.length - 2; j >= 0; j--) {
      const a = verts.get(l[j])!;
      const b = verts.get(l[j + 1])!;
      a.y = Math.min(a.y, b.y - a.h - o.gapY);
    }
  };
  for (let it = 0; it < 12; it++) {
    const order = it % 2 === 0 ? layers : [...layers].reverse();
    for (const l of order) {
      for (const v of l) {
        const nb = [...up.get(v)!, ...down.get(v)!];
        if (nb.length) verts.get(v)!.y = nb.reduce((s, n) => s + center(n), 0) / nb.length - verts.get(v)!.h / 2;
      }
      pack(l);
    }
  }
  const real = [...verts.values()].filter((v) => !v.dummy);
  const minY = Math.min(...real.map((v) => v.y), ...[...verts.values()].map((v) => v.y));
  const pos: Record<string, { x: number; y: number }> = {};
  let height = 0;
  for (const v of real) {
    pos[v.id] = { x: Math.round(colX[v.layer]), y: Math.round(v.y - minY) };
    height = Math.max(height, v.y - minY + v.h);
  }
  return { pos, width: x, height, crossings: bestC };
}

export function layoutBoard(nodes: LNode[], edges: LEdge[], opts: LayoutOptions = {}) {
  const o: Required<LayoutOptions> = { gapX: 120, gapY: 56, x0: 40, y0: 40, componentGap: 96, ...opts };
  const ids = new Set(nodes.map((n) => n.id));
  const es = edges.filter((e) => ids.has(e.from) && ids.has(e.to) && e.from !== e.to);
  const comps = components(
    nodes.map((n) => n.id),
    es,
  );
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const groups = comps.filter((c) => c.length > 1).sort((a, b) => b.length - a.length);
  const singles = comps.filter((c) => c.length === 1).map((c) => c[0]);
  const out: Record<string, { x: number; y: number }> = {};
  let y = o.y0;
  let crossings = 0;
  for (const g of groups) {
    const set = new Set(g);
    const r = layoutComponent(
      g.map((id) => byId.get(id)!),
      es.filter((e) => set.has(e.from)),
      o,
    );
    crossings += r.crossings;
    for (const [id, p] of Object.entries(r.pos)) out[id] = { x: o.x0 + p.x, y: y + p.y };
    y += r.height + o.componentGap;
  }
  // lone cards: a row under everything else
  let x = o.x0;
  let rowH = 0;
  const maxW = Math.max(1600, ...Object.keys(out).map((id) => out[id].x + byId.get(id)!.w));
  for (const id of singles) {
    const n = byId.get(id)!;
    if (x > o.x0 && x + n.w > maxW) {
      x = o.x0;
      y += rowH + o.gapY;
      rowH = 0;
    }
    out[id] = { x, y };
    x += n.w + o.gapX / 2;
    rowH = Math.max(rowH, n.h);
  }
  return { positions: out, crossings };
}
