import ELK from "elkjs/lib/elk-api.js";
import workerSource from "elkjs/lib/elk-worker.min.js?raw";
import type { ElkNode } from "elkjs/lib/elk-api";
import { arrows, classOf, packages, parseCls, pkgLine, tree, type Arrow, type VNode } from "./model";
import type { Data } from "./types";

export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
  parent?: string;
}

export interface Pt {
  x: number;
  y: number;
}

/** Where an arrow runs, from the layout, and where its words sit. */
export interface Route {
  points: Pt[];
  label?: Pt;
}

export interface Placed {
  /** every box, with its place inside its parent */
  boxes: Record<string, Box>;
  /** the arrows between boxes of different modules, routed around the boxes */
  routes: Record<string, Route>;
  /** the boxes that were open when this was made */
  open: Set<string>;
  /** arrows between the functions of a big part: routed here without the layout engine, and drawn quietly */
  plain: Set<string>;
}

/**
 * ELK runs in a worker made from its own source, so a big layout does not freeze the page: the panel
 * and the search box keep answering while the map is drawn. One worker serves every layout.
 */
const engines: (InstanceType<typeof ELK> | undefined)[] = [];
/** One worker answers clicks. A second one lays out the boxes a click is likely to open, so a click never waits behind it. */
const engine = (spare = false) =>
  (engines[+spare] ??= new ELK({
    workerFactory: () => new Worker(URL.createObjectURL(new Blob([workerSource], { type: "text/javascript" }))),
  }));

/** What ELK gives back: every box placed and every arrow routed. */
interface Laid {
  id: string;
  x: number;
  y: number;
  width: number;
  height: number;
  children?: Laid[];
  edges?: { id: string; sections?: { startPoint: Pt; endPoint: Pt; bendPoints?: Pt[] }[] }[];
}

/** Height of the title row of an open box. */
export const HEAD = 38;
/** More boxes than this in one package or class are laid out in a grid, not one column. */
const GRID_AT = 10;
/** A part that draws more functions than this is a grid in run order: the calls inside it are not given to the layout engine. */
export const BIG_PART = 40;
const GRID = "grid:";
/** Room kept at the right of an open box, where arrows between its own functions bend out. */
const BEND = 40;

/** The words on an arrow between boxes, such as "4 new · 2 gone". Arrows between functions have none. */
export function arrowWords(a: Arrow) {
  // a plan's arrow has no counts to say; the room is kept for the mark of your answer
  if (a.planned) return "\u2713";
  if (a.s.startsWith("f:") || a.t.startsWith("f:")) return "";
  return [a.added && `${a.added} new`, a.gone && `${a.gone} gone`].filter(Boolean).join(" · ");
}

const MONO = () => getComputedStyle(document.documentElement).getPropertyValue("--mono").trim() || "monospace";
let canvas: CanvasRenderingContext2D | null | undefined;
const widths = new Map<string, number>();

/** How wide the browser draws a text in the monospace font of the boxes, so a box can be made to fit its name. */
function textWidth(text: string, weight: number, px: number): number {
  const key = `${weight} ${px} ${text}`;
  const hit = widths.get(key);
  if (hit !== undefined) return hit;
  if (canvas === undefined) {
    try {
      canvas = document.createElement("canvas").getContext("2d");
    } catch {
      canvas = null;
    }
  }
  let w = text.length * px * 0.62;
  if (canvas) {
    canvas.font = `${weight} ${px}px ${MONO()}`;
    w = canvas.measureText(text).width;
  }
  widths.set(key, w);
  return w;
}

/** The +new −removed ~changed numbers a box shows at its right, as wide as they are drawn. */
function countsWidth(data: Data, mods: string[], only?: (fn: string) => boolean): number {
  const c = { added: 0, removed: 0, changed: 0 };
  for (const id of mods)
    for (const f of data.mods[id]?.fns ?? []) {
      if (f.docs_only || (only && !only(f.name))) continue;
      if (f.kind === "new") c.added++;
      else if (f.kind === "gone") c.removed++;
      else c.changed++;
    }
  const words = [c.added && `+${c.added}`, c.removed && `−${c.removed}`, c.changed && `~${c.changed}`].filter(Boolean) as string[];
  return words.length ? words.reduce((t, w) => t + textWidth(w, 600, 12), 0) + 7 * (words.length - 1) + 8 : 0;
}

/** Room for the box's own padding, the marks that may sit beside the name, and a little to spare. */
const SPARE = 40;

function size(n: VNode, data: Data, line = ""): { width: number; height: number } {
  if (n.kind === "part") return { width: 280, height: 124 };
  if (n.kind === "fn" && n.sub) return { width: Math.min(560, Math.max(130, textWidth(n.label, 600, 14) + 60, textWidth(n.sub, 400, 12.5) + 40)), height: 46 };
  if (n.kind === "pkg") {
    const mods = packages(data).get(n.label) ?? [];
    return { width: Math.min(520, Math.max(210, textWidth(n.label, 600, 15.5) + 20 + countsWidth(data, mods) + SPARE, textWidth(line, 400, 12.5) + 30)), height: 84 };
  }
  if (n.kind === "cls") {
    const { mod, cls: name } = parseCls(n.id);
    return { width: Math.min(460, Math.max(190, textWidth(n.label, 600, 14) + 20 + countsWidth(data, [mod], (f) => classOf(f) === name) + SPARE)), height: 62 };
  }
  if (n.kind === "mod") return { width: Math.min(460, Math.max(120, textWidth(n.label, 600, 14) + 20 + countsWidth(data, [n.id]) + SPARE)), height: 54 };
  return { width: Math.min(560, Math.max(120, textWidth(n.label, 600, 14) + 60)), height: 34 };
}

function elkNode(n: VNode, data: Data): ElkNode {
  if (!n.open) return { id: n.id, ...size(n, data, n.kind === "pkg" ? pkgLine(data, packages(data).get(n.label) ?? []) : "") };
  const kids = n.children.map((c) => elkNode(c, data));
  // boxes of one module or class get one width, so they read as a list
  if (n.kind !== "pkg" && n.kind !== "part") {
    const widest = Math.max(...kids.filter((k) => !k.children).map((k) => k.width ?? 0), 0);
    for (const k of kids) if (!k.children) k.width = widest;
  }
  return {
    id: n.id,
    children: kids,
    layoutOptions: {
      "elk.padding": `[top=${HEAD + 8},left=14,bottom=14,right=${n.kind === "pkg" || n.kind === "part" ? 14 : BEND}]`,
      "elk.nodeSize.constraints": "MINIMUM_SIZE",
      "elk.nodeSize.minimum": `(${Math.round(Math.min(n.label.length, 30) * 8.6 + 190)},${HEAD + 30})`,
    },
  };
}

const LABEL_H = 22;
const labelWidth = (text: string) => Math.round(text.length * 6.6 + 18);

type Rect = { x: number; y: number; w: number; h: number };
const touch = (a: Rect, b: Rect) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

/**
 * Put the words of each arrow on a straight run of its own line, where they touch no box,
 * no other arrow and no other words. A run that is long enough is tried first, in the middle.
 */
function placeLabels(routes: Placed["routes"], words: Record<string, string>, boxes: Record<string, Rect & { leaf: boolean }>) {
  const runs = (id: string) => routes[id].points.slice(1).map((q, i) => [routes[id].points[i], q] as const);
  const lines = Object.keys(routes).map((id) => ({
    id,
    rects: runs(id).map(([a, b]) => ({ x: Math.min(a.x, b.x) - 3, y: Math.min(a.y, b.y) - 3, w: Math.abs(a.x - b.x) + 6, h: Math.abs(a.y - b.y) + 6 })),
  }));
  const solid = Object.values(boxes)
    .filter((b) => b.leaf)
    .map((b) => ({ x: b.x, y: b.y, w: b.w, h: b.h }));
  const placed: Rect[] = [];
  for (const id of Object.keys(words).sort()) {
    if (!routes[id]) continue;
    const w = labelWidth(words[id]);
    const spots = runs(id)
      .map(([a, b]) => ({ len: Math.hypot(b.x - a.x, b.y - a.y), flat: a.y === b.y, a, b }))
      .sort((p, q) => q.len - p.len)
      .flatMap(({ len, flat, a, b }) =>
        [0.5, 0.4, 0.6, 0.3, 0.7, 0.2, 0.8, 0.1, 0.9].filter(() => len >= (flat ? w : LABEL_H) + 24).map((t) => ({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t })),
      );
    // what a spot costs: boxes and other words are worse than crossing another arrow
    const cost = (c: Pt) => {
      const r = { x: c.x - w / 2 - 3, y: c.y - LABEL_H / 2 - 3, w: w + 6, h: LABEL_H + 6 };
      const n = (os: Rect[]) => os.filter((o) => touch(r, o)).length;
      return 100 * (n(solid) + n(placed)) + n(lines.filter((l) => l.id !== id).flatMap((l) => l.rects));
    };
    const mid = runs(id).sort(([a, b], [c, d]) => Math.hypot(d.x - c.x, d.y - c.y) - Math.hypot(b.x - a.x, b.y - a.y))[0];
    const costs = spots.map(cost);
    const at = spots[costs.indexOf(Math.min(...costs))] ?? { x: (mid[0].x + mid[1].x) / 2, y: (mid[0].y + mid[1].y) / 2 };
    routes[id].label = at;
    placed.push({ x: at.x - w / 2, y: at.y - LABEL_H / 2, w, h: LABEL_H });
  }
}

/**
 * One left-to-right layout of everything on the map, before and now together,
 * so a box keeps its place when the view switches between the two sides.
 * Arrows between functions of one module are not part of it: they are drawn only for the
 * function the reader picked, so the boxes of a big module stay in one list.
 */
const made = new WeakMap<Data, Map<string, Placed | Promise<Placed>>>();
/** The layouts kept for each page of data: enough for Back and Forward to be instant for a long walk. */
const KEEP = 40;
const keyOf = (open: Set<string>) => [...open].sort().join(" ");

/** A layout already made for these boxes, or null. Back and Forward find theirs here and draw at once. */
export function peek(data: Data, open: Set<string>): Placed | null {
  const hit = made.get(data)?.get(keyOf(open));
  return hit && !(hit instanceof Promise) ? hit : null;
}

/** The layout for these open boxes: kept when it was made before, so going back does not lay it out again. */
export function layout(data: Data, open: Set<string>, spare = false): Promise<Placed> {
  const per = made.get(data) ?? new Map<string, Placed | Promise<Placed>>();
  made.set(data, per);
  const key = keyOf(open);
  const hit = per.get(key);
  if (hit) {
    // most recently used last
    per.delete(key);
    per.set(key, hit);
    return Promise.resolve(hit);
  }
  const t0 = performance.now();
  const run = lay(data, open, spare).then(
    (l) => {
      per.set(key, l);
      // read in the browser's performance panel, and by the speed checks
      performance.measure("changemap:layout", { start: t0, detail: { boxes: Object.keys(l.boxes).length, routes: Object.keys(l.routes).length } });
      return l;
    },
    (e) => {
      per.delete(key);
      throw e;
    },
  );
  per.set(key, run);
  while (per.size > KEEP) per.delete(per.keys().next().value!);
  return run;
}

async function lay(data: Data, open: Set<string>, spare: boolean): Promise<Placed> {
  const top = tree(data, open);
  const every = arrows(data, open, "change").filter((a) => !a.inner);
  // the functions of a big part sit in a grid in run order; the calls between them are routed afterwards
  const big = new Map<string, string>();
  for (const n of top) if (n.kind === "part" && n.open && n.children.length > BIG_PART) for (const c of n.children) big.set(c.id, n.id);
  const plain = every.filter((a) => big.has(a.s) && big.get(a.s) === big.get(a.t));
  const own = new Set(plain.map((a) => a.id));
  const links = every.filter((a) => !own.has(a.id));

  // which top-level box each box sits in
  const home = new Map<string, string>();
  const walk = (n: VNode, t: string) => {
    home.set(n.id, t);
    n.children.forEach((c) => walk(c, t));
  };
  top.forEach((n) => walk(n, n.id));

  // Parts with no call between them are laid out one by one and then packed into rows.
  // Left to itself the layered layout stacks them in one tall column.
  const root = new Map<string, string>(top.map((n) => [n.id, n.id]));
  const find = (x: string): string => (root.get(x) === x ? x : find(root.get(x)!));
  for (const l of links) root.set(find(home.get(l.s)!), find(home.get(l.t)!));

  // A list of many boxes would be one tall column. Edges that are never drawn, from each box to the one a row
  // below, make the layered layout put it in a grid of columns instead.
  const grid: { id: string; sources: string[]; targets: string[] }[] = [];
  // functions inside a part that no arrow joins are laid out in a grid too
  const joined = new Set(links.flatMap((l) => [l.s, l.t]));
  const spread = (n: VNode) => {
    const wide = n.kind === "part" && n.children.length > BIG_PART;
    const kids = n.children.filter((c) => (n.kind === "part" ? wide || !joined.has(c.id) : c.kind !== "fn"));
    if (n.open && kids.length > GRID_AT) {
      // a big part is a screen-shaped grid read down, then across; the rest have a few columns
      const rows = wide ? Math.ceil(Math.sqrt(kids.length * 3)) : Math.ceil(Math.sqrt(kids.length / (n.kind === "part" ? 4 : 1.6)));
      kids.forEach((k, i) => i + rows < kids.length && grid.push({ id: `${GRID}${k.id}`, sources: [k.id], targets: [kids[i + rows].id] }));
    }
    n.children.forEach(spread);
  };
  top.forEach(spread);

  // arrows go to ELK in the order of the boxes they leave and reach, so siblings keep their step order (the layered layout stacks a layer bottom-up, hence the last first)
  const order = new Map<string, number>();
  const note = (n: VNode) => {
    order.set(n.id, order.size);
    n.children.forEach(note);
  };
  top.forEach(note);
  links.sort((a, b) => (order.get(a.s) ?? 0) - (order.get(b.s) ?? 0) || (order.get(b.t) ?? 0) - (order.get(a.t) ?? 0));

  const parts = await Promise.all(
    [...new Set(top.map((n) => find(n.id)))].map(
      (r) =>
        engine(spare).layout({
          id: "root",
          layoutOptions: {
            "elk.algorithm": "layered",
            "elk.direction": "RIGHT",
            "elk.hierarchyHandling": "INCLUDE_CHILDREN",
            "elk.edgeRouting": "ORTHOGONAL",
            "elk.json.edgeCoords": "ROOT",
            "elk.layered.spacing.nodeNodeBetweenLayers": "110",
            "elk.layered.spacing.edgeNodeBetweenLayers": "28",
            "elk.layered.spacing.edgeEdgeBetweenLayers": "30",
            "elk.spacing.nodeNode": "18",
            "elk.spacing.edgeNode": "26",
            "elk.spacing.edgeEdge": "30",
            "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX",
            "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES",
            "elk.layered.crossingMinimization.forceNodeModelOrder": "true",
            "elk.layered.wrapping.strategy": "MULTI_EDGE",
            "elk.aspectRatio": "1.7",
          },
          children: top.filter((n) => find(n.id) === r).map((n) => elkNode(n, data)),
          edges: [...links.map((l) => ({ id: l.id, sources: [l.s], targets: [l.t], home: l.s })), ...grid.map((g) => ({ ...g, home: g.sources[0] }))]
            .filter((l) => find(home.get(l.home)!) === r)
            .map(({ id, sources, targets }) => ({ id, sources, targets })),
        }) as unknown as Promise<Laid>,
    ),
  );

  // Biggest part first, then fill rows up to a width that gives a screen-shaped picture.
  parts.sort((a, b) => b.width * b.height - a.width * a.height);
  const GAP = 56;
  const area = parts.reduce((n, p) => n + (p.width + GAP) * (p.height + GAP), 0);
  const maxW = Math.max(parts[0]?.width ?? 0, Math.sqrt(area * 1.7));
  const boxes: Placed["boxes"] = {};
  const routes: Placed["routes"] = {};
  const place = (c: Laid, dx: number, dy: number, parent?: string) => {
    boxes[c.id] = { x: c.x + dx, y: c.y + dy, w: c.width, h: c.height, parent };
    for (const k of c.children ?? []) place(k, 0, 0, c.id);
  };
  let x = 0;
  let y = 0;
  let rowH = 0;
  for (const p of parts) {
    if (x > 0 && x + p.width > maxW) {
      x = 0;
      y += rowH + GAP;
      rowH = 0;
    }
    for (const c of p.children ?? []) place(c, x, y);
    for (const e of p.edges ?? []) {
      const s = e.sections?.[0];
      if (!s || e.id.startsWith(GRID)) continue;
      routes[e.id] = { points: [s.startPoint, ...(s.bendPoints ?? []), s.endPoint].map((q: Pt) => ({ x: q.x + x, y: q.y + y })) };
    }
    x += p.width + GAP;
    rowH = Math.max(rowH, p.height);
  }
  // Inside a part the boxes of one column go top to bottom in step order, so 3 never sits below 9.
  // The arrows that touch a moved box are drawn again from where the boxes now are.
  const moved = new Set<string>();
  for (const n of top) {
    if (n.kind !== "part" || !n.open || n.children.length > BIG_PART) continue;
    // a column is the boxes whose left edges lie within a box's width of each other (ELK centres a column)
    const layers: string[][] = [];
    let first = -1e9;
    for (const c of n.children.filter((k) => boxes[k.id]).sort((p, q) => boxes[p.id].x - boxes[q.id].x)) {
      if (boxes[c.id].x - first > 60) {
        layers.push([]);
        first = boxes[c.id].x;
      }
      layers[layers.length - 1].push(c.id);
    }
    for (const ids of layers) {
      if (ids.length < 2) continue;
      const ys = ids.map((id) => boxes[id].y).sort((a, b) => a - b);
      [...ids].sort((a, b) => order.get(a)! - order.get(b)!).forEach((id, i) => ((boxes[id].y = ys[i]), moved.add(id)));
    }
  }
  const where = absolute(boxes);
  for (const l of links) if (moved.has(l.s) || moved.has(l.t)) routes[l.id] = { points: elbow(where[l.s], where[l.t]) };
  for (const l of plain) routes[l.id] = { points: elbow(where[l.s], where[l.t]) };
  const words = Object.fromEntries(links.map((l) => [l.id, arrowWords(l)]).filter(([, w]) => w));
  placeLabels(routes, words, Object.fromEntries(Object.entries(where).map(([id, b]) => [id, { ...b, leaf: !open.has(id) }])));
  return { boxes, routes, open, plain: own };
}

/** A line from one box to another that bends twice: out of the side facing the other box, or the bottom or top when they share a column. */
function elbow(a: Rect, b: Rect): Pt[] {
  if (b.x >= a.x + a.w + 8) {
    const [y1, y2, mx] = [a.y + a.h / 2, b.y + b.h / 2, (a.x + a.w + b.x) / 2];
    return [
      { x: a.x + a.w, y: y1 },
      { x: mx, y: y1 },
      { x: mx, y: y2 },
      { x: b.x, y: y2 },
    ];
  }
  if (a.x >= b.x + b.w + 8) {
    const [y1, y2, mx] = [a.y + a.h / 2, b.y + b.h / 2, (b.x + b.w + a.x) / 2];
    return [
      { x: a.x, y: y1 },
      { x: mx, y: y1 },
      { x: mx, y: y2 },
      { x: b.x + b.w, y: y2 },
    ];
  }
  const down = b.y >= a.y;
  const [x1, x2] = [a.x + a.w * 0.7, b.x + b.w * 0.7];
  const [y1, y2] = down ? [a.y + a.h, b.y] : [a.y, b.y + b.h];
  const my = (y1 + y2) / 2;
  return [
    { x: x1, y: y1 },
    { x: x1, y: my },
    { x: x2, y: my },
    { x: x2, y: y2 },
  ];
}

/** Every box with its place on the whole map, not inside its parent. */
export function absolute(boxes: Placed["boxes"]) {
  const out: Record<string, { x: number; y: number; w: number; h: number }> = {};
  const at = (id: string): { x: number; y: number; w: number; h: number } => {
    const b = boxes[id];
    if (out[id]) return out[id];
    const p = b.parent ? at(b.parent) : { x: 0, y: 0 };
    return (out[id] = { x: b.x + p.x, y: b.y + p.y, w: b.w, h: b.h });
  };
  for (const id of Object.keys(boxes)) at(id);
  return out;
}
