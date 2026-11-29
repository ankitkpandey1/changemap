import ELK from "elkjs/lib/elk-api.js";
import workerSource from "elkjs/lib/elk-worker.min.js?raw";
import type { ElkNode } from "elkjs/lib/elk-api";
import { arrows, packages, pkgLine, tree, type Arrow, type VNode } from "./model";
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
}

/**
 * ELK runs in a worker made from its own source, so a big layout does not freeze the page: the panel
 * and the search box keep answering while the map is drawn. One worker serves every layout.
 */
let elk: InstanceType<typeof ELK> | null = null;
const engine = () =>
  (elk ??= new ELK({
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

function size(n: VNode, line = ""): { width: number; height: number } {
  if (n.kind === "pkg") return { width: Math.max(210, n.label.length * 9.5 + 110, line.length * 6.9 + 30), height: 84 };
  if (n.kind === "cls") return { width: Math.max(190, n.label.length * 9.5 + 110), height: 62 };
  if (n.kind === "mod") return { width: Math.max(120, n.label.length * 8.6 + 64), height: 54 };
  return { width: Math.max(120, n.label.length * 7.6 + 46), height: 34 };
}

function elkNode(n: VNode, data: Data): ElkNode {
  if (!n.open) return { id: n.id, ...size(n, n.kind === "pkg" ? pkgLine(data, packages(data).get(n.label) ?? []) : "") };
  const kids = n.children.map((c) => elkNode(c, data));
  // boxes of one module or class get one width, so they read as a list
  if (n.kind !== "pkg") {
    const widest = Math.max(...kids.filter((k) => !k.children).map((k) => k.width ?? 0), 0);
    for (const k of kids) if (!k.children) k.width = widest;
  }
  return {
    id: n.id,
    children: kids,
    layoutOptions: {
      "elk.padding": `[top=${HEAD + 8},left=14,bottom=14,right=${n.kind === "pkg" ? 14 : BEND}]`,
      "elk.nodeSize.constraints": "MINIMUM_SIZE",
      "elk.nodeSize.minimum": `(${Math.round(n.label.length * 8.6 + 190)},${HEAD + 30})`,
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
export async function layout(data: Data, open: Set<string>): Promise<Placed> {
  const top = tree(data, open);
  const links = arrows(data, open, "change").filter((a) => !a.inner);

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
  const spread = (n: VNode) => {
    const kids = n.children.filter((c) => c.kind !== "fn");
    if (n.open && kids.length > GRID_AT) {
      const rows = Math.ceil(Math.sqrt(kids.length / 1.6));
      kids.forEach((k, i) => i + rows < kids.length && grid.push({ id: `${GRID}${k.id}`, sources: [k.id], targets: [kids[i + rows].id] }));
    }
    n.children.forEach(spread);
  };
  top.forEach(spread);

  const parts = await Promise.all(
    [...new Set(top.map((n) => find(n.id)))].map(
      (r) =>
        engine().layout({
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
  const where = absolute(boxes);
  const words = Object.fromEntries(links.map((l) => [l.id, arrowWords(l)]).filter(([, w]) => w));
  placeLabels(routes, words, Object.fromEntries(Object.entries(where).map(([id, b]) => [id, { ...b, leaf: !open.has(id) }])));
  return { boxes, routes, open };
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
