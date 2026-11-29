// Arrows between the boxes of an open part: orthogonal, around every box, never over one.
// A search over the grid of lines that run beside the boxes: shortest, few bends, and a little cost for sharing a stretch with an arrow already drawn.
import type { Pt, Rect } from "./layout";

const BEND = 70;
const SHARED = 30;
/** Lanes beside a column of boxes, from the box out. */
const LANES = [10, 22];

interface Item {
  id: string;
  s: string;
  t: string;
}

const lower = (a: number[], v: number) => {
  let [lo, hi] = [0, a.length];
  while (lo < hi) {
    const m = (lo + hi) >> 1;
    if (a[m] < v) lo = m + 1;
    else hi = m;
  }
  return lo;
};

/** Routes from the right side of each source box to the left side of its target. Edges that cannot be routed are left out. */
export function routeAround(boxes: Record<string, Rect>, items: Item[]): Map<string, Pt[]> {
  const t0 = performance.now();
  const got = route(boxes, items);
  performance.measure("changemap:route", { start: t0, detail: { boxes: Object.keys(boxes).length, items: items.length } });
  return got;
}

function route(boxes: Record<string, Rect>, items: Item[]): Map<string, Pt[]> {
  const out = new Map<string, Pt[]>();
  const ids = [...new Set(items.flatMap((i) => [i.s, i.t]))].filter((id) => boxes[id]);
  if (!ids.length) return out;
  const all = Object.values(boxes);
  const xset = new Set<number>();
  const yset = new Set<number>();
  for (const b of all) {
    xset.add(b.x);
    xset.add(b.x + b.w);
    for (const d of LANES) {
      xset.add(b.x - d);
      xset.add(b.x + b.w + d);
    }
    yset.add(b.y + b.h / 2);
    yset.add(b.y - 9);
    yset.add(b.y + b.h + 9);
  }
  const thin = (s: Set<number>) => [...s].sort((a, b) => a - b).filter((v, i, a) => i === 0 || v - a[i - 1] > 0.5);
  const XS = thin(xset);
  const YS = thin(yset);
  const [nx, ny] = [XS.length, YS.length];
  // blocked stretches: h[j * nx + i] is the stretch from XS[i] to XS[i + 1] on row j, v[i * ny + j] from YS[j] to YS[j + 1] on column i
  const h = new Uint8Array(nx * ny);
  const v = new Uint8Array(nx * ny);
  for (const b of all) {
    const [l, r, t, u] = [b.x, b.x + b.w, b.y, b.y + b.h];
    for (let j = lower(YS, t + 0.01); j < ny && YS[j] < u - 0.01; j++) {
      for (let i = Math.max(0, lower(XS, l) - 1); i < nx - 1 && XS[i] < r; i++) if (XS[i + 1] > l + 0.01 && XS[i] < r - 0.01) h[j * nx + i] = 1;
    }
    for (let i = lower(XS, l - 0.01); i < nx && XS[i] <= r + 0.01; i++) {
      for (let j = Math.max(0, lower(YS, t) - 1); j < ny - 1 && YS[j] < u; j++) if (YS[j + 1] > t + 0.01 && YS[j] < u - 0.01) v[i * ny + j] = 1;
    }
  }
  const used = new Uint8Array(nx * ny * 2);
  let best = new Float64Array(0);
  let from = new Int32Array(0);
  let seen = new Uint32Array(0);
  let stamp = 0;
  let closed = new Uint32Array(0);
  const DX = [1, 0, -1, 0];
  const DY = [0, 1, 0, -1];
  for (const it of items) {
    const a = boxes[it.s];
    const z = boxes[it.t];
    if (!a || !z) continue;
    const [sx, sy] = [lower(XS, a.x + a.w - 0.01), lower(YS, a.y + a.h / 2 - 0.01)];
    const [gx, gy] = [lower(XS, z.x - 0.01), lower(YS, z.y + z.h / 2 - 0.01)];
    const N = nx * ny * 4;
    if (best.length < N) [best, from, seen, closed] = [new Float64Array(N), new Int32Array(N), new Uint32Array(N), new Uint32Array(N)];
    stamp++;
    // a binary heap of [f, state]
    const heap: [number, number][] = [];
    const push = (f: number, s: number) => {
      heap.push([f, s]);
      let k = heap.length - 1;
      while (k > 0) {
        const p = (k - 1) >> 1;
        if (heap[p][0] <= heap[k][0]) break;
        [heap[p], heap[k]] = [heap[k], heap[p]];
        k = p;
      }
    };
    const pop = () => {
      const top = heap[0];
      const last = heap.pop()!;
      if (heap.length) {
        heap[0] = last;
        let k = 0;
        for (;;) {
          const [c1, c2] = [2 * k + 1, 2 * k + 2];
          let m = k;
          if (c1 < heap.length && heap[c1][0] < heap[m][0]) m = c1;
          if (c2 < heap.length && heap[c2][0] < heap[m][0]) m = c2;
          if (m === k) break;
          [heap[m], heap[k]] = [heap[k], heap[m]];
          k = m;
        }
      }
      return top;
    };
    const hh = (x: number, y: number) => 2 * (Math.abs(XS[x] - XS[gx]) + Math.abs(YS[y] - YS[gy]));
    const s0 = (sx * ny + sy) * 4;
    best[s0] = 0;
    seen[s0] = stamp;
    from[s0] = -1;
    push(hh(sx, sy), s0);
    let goal = -1;
    while (heap.length) {
      const [, s] = pop();
      const [d, cell] = [s & 3, s >> 2];
      if (closed[s] === stamp) continue;
      closed[s] = stamp;
      const [x, y] = [Math.floor(cell / ny), cell % ny];
      if (x === gx && y === gy && d === 0) {
        goal = s;
        break;
      }
      for (let nd = 0; nd < 4; nd++) {
        if (nd === ((d + 2) & 3)) continue;
        const [px, py] = [x + DX[nd], y + DY[nd]];
        if (px < 0 || py < 0 || px >= nx || py >= ny) continue;
        // the stretch between (x, y) and (px, py)
        const key = nd === 0 ? y * nx + x : nd === 2 ? y * nx + px : nd === 1 ? x * ny + y : x * ny + py;
        if ((nd & 1 ? v : h)[key]) continue;
        const len = Math.abs(XS[px] - XS[x]) + Math.abs(YS[py] - YS[y]);
        const g = best[s] + len + (nd === d ? 0 : BEND) + (used[(nd & 1 ? nx * ny : 0) + key] ? SHARED : 0);
        const ns = (px * ny + py) * 4 + nd;
        if (seen[ns] !== stamp || g < best[ns]) {
          seen[ns] = stamp;
          best[ns] = g;
          from[ns] = s;
          push(g + hh(px, py), ns);
        }
      }
    }
    if (goal < 0) continue;
    const pts: Pt[] = [];
    for (let s = goal; s >= 0; s = from[s]) {
      const cell = s >> 2;
      const p = { x: XS[Math.floor(cell / ny)], y: YS[cell % ny] };
      const q = pts[pts.length - 1];
      const r = pts[pts.length - 2];
      // drop a point that lies on a straight stretch
      if (q && r && ((q.x === r.x && q.x === p.x) || (q.y === r.y && q.y === p.y))) pts.pop();
      pts.push(p);
      // mark the stretches used
      const pf = from[s];
      if (pf >= 0) {
        const [c1, c2] = [pf >> 2, cell];
        const [x1, y1, x2, y2] = [Math.floor(c1 / ny), c1 % ny, Math.floor(c2 / ny), c2 % ny];
        if (y1 === y2) used[Math.min(x1, x2) + y1 * nx] = 1;
        else used[nx * ny + x1 * ny + Math.min(y1, y2)] = 1;
      }
    }
    out.set(it.id, pts.reverse());
  }
  return out;
}
