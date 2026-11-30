import ELK from "elkjs/lib/elk-api.js";
import workerSource from "elkjs/lib/elk-worker.min.js?raw";
import type { ElkNode } from "elkjs/lib/elk-api";
import { BY_PART, LOOSE } from "./lens";
import { routeAround } from "./route";
import { arrows, classOf, homeOf, packages, parseCls, pkgLine, tree, type Arrow, type VNode } from "./model";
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
  /** corner radius for drawing: arrows between parts bend smoothly */
  round?: number;
}

export interface Placed {
  /** every box, with its place inside its parent */
  boxes: Record<string, Box>;
  /** the arrows between boxes of different modules, routed around the boxes */
  routes: Record<string, Route>;
  /** the boxes that were open when this was made */
  open: Set<string>;
  /** arrows of a crowded picture that are not the strongest of either box: routed here without the layout engine, and drawn only with a box under the pointer or the picked box */
  plain: Set<string>;
  /** by part: the arrows between parts that are drawn at rest, the strongest two of each part; the others come with the box under the pointer */
  rest?: Set<string>;
  /** by part: words set above the smaller parts and above each folder of them */
  headings?: { x: number; y: number; w: number; text: string; level: 1 | 2 }[];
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
const GRID = "grid:";
/** Room kept at the right of an open box that is a list, where arrows between its own functions bend out. */
export const BEND = 44;
/**
 * A module that draws at most this many boxes is laid out by the calls between its own functions: callers at the
 * left, what they call at the right. A bigger one stays a list, and its own calls are drawn for one function at a time.
 */
export const FLOW_MAX = 120;

/** The open modules that are laid out by their own calls. */
function flowing(top: VNode[]): Set<string> {
  const out = new Set<string>();
  const count = (n: VNode): number => n.children.reduce((t, c) => t + 1 + count(c), 0);
  const walk = (n: VNode) => {
    if (n.kind === "mod" && n.open && count(n) <= FLOW_MAX) out.add(n.id);
    n.children.forEach(walk);
  };
  top.forEach(walk);
  return out;
}

/** The words on an arrow between boxes, such as "4 new · 2 gone". Arrows between functions have none. */
export function arrowWords(a: Arrow) {
  // a plan's arrow has no counts to say; the room is kept for the mark of your answer
  if (a.planned) return "\u2713";
  if (a.s.startsWith("f:") || a.t.startsWith("f:")) return "";
  // an arrow that is only uses of variables says so: nothing is called along it
  const words = [a.added && `${a.added} new`, a.gone && `${a.gone} gone`].filter(Boolean).join(" · ");
  if (!words || !a.uses || a.uses !== a.calls.length) return words;
  // "8 new uses", "1 use gone"; with both, the word goes first so that it reads for both counts
  if (a.added && a.gone) return `uses: ${words}`;
  const k = a.added + a.gone;
  return a.added ? `${k} new ${k === 1 ? "use" : "uses"}` : `${k} ${k === 1 ? "use" : "uses"} gone`;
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

function elkNode(n: VNode, data: Data, flows: Set<string>, joined: Set<string>): ElkNode {
  if (!n.open) return { id: n.id, ...size(n, data, n.kind === "pkg" ? pkgLine(data, packages(data).get(n.label) ?? []) : "") };
  const kids = n.children.map((c) => elkNode(c, data, flows, joined));
  // the boxes of one module or class that stand in columns get one width, so they read as a list: all of a list, and the ones no call joins elsewhere
  if (n.kind !== "pkg" && n.kind !== "part") {
    const listed = kids.filter((k) => !k.children && !joined.has(k.id));
    const widest = Math.max(...listed.map((k) => k.width ?? 0), 0);
    for (const k of listed) k.width = widest;
  }
  return {
    id: n.id,
    children: kids,
    layoutOptions: {
      "elk.padding": `[top=${HEAD + 8},left=14,bottom=14,right=${n.kind === "pkg" || n.kind === "part" || flows.has(n.id) ? 14 : BEND}]`,
      "elk.nodeSize.constraints": "MINIMUM_SIZE",
      "elk.nodeSize.minimum": `(${Math.round(Math.min(n.label.length, 30) * 8.6 + 190)},${HEAD + 30})`,
    },
  };
}

const LABEL_H = 22;
const labelWidth = (text: string) => Math.round(text.length * 6.6 + 18);

export type Rect = { x: number; y: number; w: number; h: number };
const touch = (a: Rect, b: Rect) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

/**
 * Put the words of each arrow on a straight run of its own line, where they touch no box,
 * no other arrow and no other words. A run that is long enough is tried first, in the middle.
 */
function placeLabels(routes: Placed["routes"], words: Record<string, string>, boxes: Record<string, Rect & { leaf: boolean }>, quiet: Set<string> = new Set()) {
  const runs = (id: string) => routes[id].points.slice(1).map((q, i) => [routes[id].points[i], q] as const);
  // the arrows that are drawn at rest; the quiet ones come a few at a time and are not in the way
  const lines: { id: string; r: Rect }[] = [];
  for (const id of Object.keys(routes)) {
    if (quiet.has(id)) continue;
    for (const [a, b] of runs(id)) lines.push({ id, r: { x: Math.min(a.x, b.x) - 3, y: Math.min(a.y, b.y) - 3, w: Math.abs(a.x - b.x) + 6, h: Math.abs(a.y - b.y) + 6 } });
  }
  const solid = Object.values(boxes)
    .filter((b) => b.leaf)
    .map((b) => ({ x: b.x, y: b.y, w: b.w, h: b.h }));
  const placed: Rect[] = [];
  for (const id of Object.keys(words).sort()) {
    if (!routes[id]) continue;
    const w = labelWidth(words[id]);
    const mid = runs(id).sort(([a, b], [c, d]) => Math.hypot(d.x - c.x, d.y - c.y) - Math.hypot(b.x - a.x, b.y - a.y))[0];
    const middle = { x: (mid[0].x + mid[1].x) / 2, y: (mid[0].y + mid[1].y) / 2 };
    if (quiet.has(id)) {
      routes[id].label = middle;
      continue;
    }
    const spots = runs(id)
      .map(([a, b]) => ({ len: Math.hypot(b.x - a.x, b.y - a.y), flat: a.y === b.y, a, b }))
      .sort((p, q) => q.len - p.len)
      .flatMap(({ len, flat, a, b }) =>
        [0.5, 0.4, 0.6, 0.3, 0.7, 0.2, 0.8, 0.1, 0.9].filter(() => len >= (flat ? w : LABEL_H) + 24).map((t) => ({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t })),
      );
    // what a spot costs: boxes and other words are worse than crossing another arrow
    const cost = (c: Pt) => {
      const r = { x: c.x - w / 2 - 3, y: c.y - LABEL_H / 2 - 3, w: w + 6, h: LABEL_H + 6 };
      let [hard, soft] = [0, 0];
      for (const o of solid) if (touch(r, o)) hard++;
      for (const o of placed) if (touch(r, o)) hard++;
      for (const l of lines) if (l.id !== id && touch(r, l.r)) soft++;
      return 100 * hard + soft;
    };
    const costs = spots.map(cost);
    const at = spots[costs.indexOf(Math.min(...costs))] ?? middle;
    routes[id].label = at;
    placed.push({ x: at.x - w / 2, y: at.y - LABEL_H / 2, w, h: LABEL_H });
  }
}

/**
 * One left-to-right layout of everything on the map, before and now together,
 * so a box keeps its place when the view switches between the two sides.
 * The functions of an open module are laid out by the calls between them. A module with more boxes than
 * FLOW_MAX is a list: its own arrows are not part of the layout and are drawn only for the function the reader picked.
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
  if (open.has(BY_PART) && top.length > 1 && top.every((n) => n.kind === "part")) return layParts(data, open, spare, top);
  return layCore(data, open, spare, top);
}

/** Layout of the boxes `top`, with everything inside them. */
async function layCore(data: Data, open: Set<string>, spare: boolean, top: VNode[]): Promise<Placed> {
  const inTop = new Set<string>();
  const seen = (n: VNode) => {
    inTop.add(n.id);
    n.children.forEach(seen);
  };
  top.forEach(seen);
  const flows = flowing(top);
  const links = arrows(data, open, "change").filter((a) => inTop.has(a.s) && inTop.has(a.t) && (!a.inner || flows.has(homeOf(a.s)!) || flows.has(homeOf(a.t)!)));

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
    // where the calls shape the picture, the boxes no call joins are a grid beside the ones that are joined; a list is a grid of all its boxes
    const byCalls = n.kind === "part" || flows.has(n.id) || (n.kind === "cls" && flows.has(parseCls(n.id).mod));
    const kids = byCalls ? n.children.filter((c) => !joined.has(c.id)) : n.children;
    if (n.open && kids.length > GRID_AT) {
      // a part is wide and short; packages are a few columns; functions are read down a column, in a screen-shaped block
      const rows = Math.ceil(Math.sqrt(n.kind === "part" ? kids.length / 4 : n.kind === "pkg" ? kids.length / 1.6 : kids.length * 1.7));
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

  // A crowded picture: with hundreds of arrows the layout engine takes minutes and the result is a mat of lines.
  // The strongest arrows of each box shape the layers and are drawn; the others are routed here and come with a box.
  const plain = new Set<string>();
  if (links.length > CROWDED) {
    const weight = (a: Arrow) => a.added + a.gone + a.kept;
    const kept = new Map<string, number>();
    for (const a of [...links].sort((p, q) => weight(q) - weight(p) || p.id.localeCompare(q.id))) {
      if ((kept.get(a.s) ?? 0) >= STRONGEST && (kept.get(a.t) ?? 0) >= STRONGEST) plain.add(a.id);
      else {
        kept.set(a.s, (kept.get(a.s) ?? 0) + 1);
        kept.set(a.t, (kept.get(a.t) ?? 0) + 1);
      }
    }
  }
  const shaping = links.filter((l) => !plain.has(l.id));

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
            "elk.aspectRatio": "1.7",
          },
          children: top.filter((n) => find(n.id) === r).map((n) => elkNode(n, data, flows, joined)),
          edges: [...shaping.map((l) => ({ id: l.id, sources: [l.s], targets: [l.t], home: l.s })), ...grid.map((g) => ({ ...g, home: g.sources[0] }))]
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
  const sortColumns = (n: VNode) => {
    n.children.forEach(sortColumns);
    if (!n.open) return;
    const layers: string[][] = [];
    let first = -1e9;
    for (const c of n.children.filter((k) => k.kind === "fn" && boxes[k.id]).sort((p, q) => boxes[p.id].x - boxes[q.id].x)) {
      // a column is the boxes whose left edges lie within a box's width of each other
      if (boxes[c.id].x - first > 60) {
        layers.push([]);
        first = boxes[c.id].x;
      }
      layers[layers.length - 1].push(c.id);
    }
    for (const ids of layers) {
      const ys = ids.map((id) => boxes[id].y).sort((p, q) => p - q);
      [...ids].sort((p, q) => order.get(p)! - order.get(q)!).forEach((id, i) => (boxes[id].y = ys[i]));
    }
  };
  if (open.has(BY_PART)) top.forEach(sortColumns);
  // In a module the functions no call joins fill their columns in the order the panel lists them: down one, then the next.
  const inOrder = (n: VNode) => {
    n.children.forEach(inOrder);
    if (!n.open || (n.kind !== "mod" && n.kind !== "cls")) return;
    const free = n.children.filter((c) => c.kind === "fn" && !joined.has(c.id) && boxes[c.id]);
    const slots = free.map((c) => ({ x: boxes[c.id].x, y: boxes[c.id].y })).sort((p, q) => (Math.abs(p.x - q.x) > 30 ? p.x - q.x : p.y - q.y));
    free.forEach((c, i) => Object.assign(boxes[c.id], slots[i]));
  };
  if (!open.has(BY_PART)) top.forEach(inOrder);
  const where = absolute(boxes);
  if (open.has(BY_PART)) {
    // between the functions of a part the arrows go round every box
    const parents = new Set(Object.values(boxes).map((b) => b.parent));
    const leaf = Object.fromEntries(Object.entries(where).filter(([id]) => !parents.has(id) && !open.has(id)));
    const around = routeAround(
      leaf,
      links.filter((k) => leaf[k.s] && leaf[k.t]),
    );
    for (const [id, points] of around) routes[id] = { points, round: 10 };
  }
  if (plain.size) {
    const parents = new Set(Object.values(boxes).map((b) => b.parent));
    const leaf = Object.fromEntries(Object.entries(where).filter(([id]) => !parents.has(id) && !open.has(id)));
    // these come a few at a time, with one box: a plain elbow each, since finding a way round every box for hundreds of them takes many seconds
    for (const k of links) if (plain.has(k.id) && leaf[k.s] && leaf[k.t]) routes[k.id] = { points: elbow(leaf[k.s], leaf[k.t]), round: 10 };
  }
  const words = Object.fromEntries(links.map((l) => [l.id, arrowWords(l)]).filter(([, w]) => w));
  placeLabels(routes, words, Object.fromEntries(Object.entries(where).map(([id, b]) => [id, { ...b, leaf: !open.has(id) }])), plain);
  return { boxes, routes, open, plain };
}

/** A line from the side of one box to the side of another with two bends. It does not look for a way round the boxes between. */
export function elbow(s: Rect, t: Rect): Pt[] {
  const [sy, ty] = [s.y + s.h / 2, t.y + t.h / 2];
  if (s.x + s.w + 24 <= t.x) {
    const mx = (s.x + s.w + t.x) / 2;
    return [
      { x: s.x + s.w, y: sy },
      { x: mx, y: sy },
      { x: mx, y: ty },
      { x: t.x, y: ty },
    ];
  }
  if (t.x + t.w + 24 <= s.x) {
    const mx = (t.x + t.w + s.x) / 2;
    return [
      { x: s.x, y: sy },
      { x: mx, y: sy },
      { x: mx, y: ty },
      { x: t.x + t.w, y: ty },
    ];
  }
  // one above the other: out of the right side of both
  const out = Math.max(s.x + s.w, t.x + t.w) + 26;
  return [
    { x: s.x + s.w, y: sy },
    { x: out, y: sy },
    { x: out, y: ty },
    { x: t.x + t.w, y: ty },
  ];
}

/** More arrows than this between the boxes of one picture and it is crowded: only the strongest of each box are drawn at rest. */
const CROWDED = 160;
const STRONGEST = 2;
const PART_W = 290;
/** The card of a smaller part. */
const SMALL_W = 236;
const SMALL_H = 62;
/** The heaviest calls of each part that are drawn at rest and shape the layers. */
const BACKBONE = 1;
const pairKey = (s?: string, t?: string) => (!s || !t ? "" : s < t ? `${s}>${t}` : `${t}>${s}`);
const PART_H = 112;

type Side = "l" | "r" | "t" | "b";

/** The point `dist` along a line of points, from its end (negative: from its start). */
function along(pts: Pt[], dist: number): Pt {
  const seg = pts.slice(1).map((q, i) => ({ a: pts[i], b: q, len: Math.hypot(q.x - pts[i].x, q.y - pts[i].y) }));
  let left = dist >= 0 ? dist : -dist;
  const order = dist >= 0 ? [...seg].reverse() : seg;
  for (const { a, b, len } of order) {
    const [from, to] = dist >= 0 ? [b, a] : [a, b];
    if (left <= len) return { x: from.x + ((to.x - from.x) * left) / (len || 1), y: from.y + ((to.y - from.y) * left) / (len || 1) };
    left -= len;
  }
  return dist >= 0 ? pts[0] : pts[pts.length - 1];
}

/**
 * The picture by part: the parts that call each other are laid out in layers, callers at the left and what they share at
 * the right, by the layout engine; parts nothing joins are packed in a grid below, and the separate edits come last.
 * Between parts there is one arrow for each pair, leaving the box where its neighbours are, in the order of where they go.
 */
async function layParts(data: Data, open: Set<string>, spare: boolean, top: VNode[]): Promise<Placed> {
  const subs = new Map<string, Placed>();
  await Promise.all(top.filter((n) => n.open).map(async (n) => subs.set(n.id, await layCore(data, open, spare, [n]))));
  const dims = (n: VNode) => {
    const b = subs.get(n.id)?.boxes[n.id];
    return n.small && !n.open ? { width: SMALL_W, height: SMALL_H } : { width: b?.w ?? PART_W, height: b?.h ?? PART_H };
  };
  const smalls = top.filter((n) => n.small && !n.open);
  const isSmall = new Set(smalls.map((n) => n.id));
  const every = arrows(data, open, "change").filter((a) => !a.inner);
  const home = new Map<string, string>();
  const walk = (n: VNode, t: string) => {
    home.set(n.id, t);
    n.children.forEach((c) => walk(c, t));
  };
  top.forEach((n) => walk(n, n.id));

  // one edge for each pair of parts, pointing the way most of its calls go; the separate edits are not part of the calls
  const pairs = new Map<string, { a: string; b: string; w: number; fwd: number }>();
  for (const l of every) {
    const [s, t] = [home.get(l.s), home.get(l.t)];
    if (!s || !t || s === t || s === LOOSE || t === LOOSE || isSmall.has(s) || isSmall.has(t)) continue;
    const [a, b] = s < t ? [s, t] : [t, s];
    const p = pairs.get(`${a}>${b}`) ?? { a, b, w: 0, fwd: 0 };
    p.w += l.calls.length;
    if (s === a) p.fwd += l.calls.length;
    pairs.set(`${a}>${b}`, p);
  }
  // the layout follows the strongest calls only, the two heaviest of each part; fewer lines make shallower, calmer layers
  const kept = new Map<string, number>();
  const backbone = new Set<string>();
  for (const [id, p] of [...pairs].sort(([, p], [, q]) => q.w - p.w || (p.a + p.b).localeCompare(q.a + q.b))) {
    if ((kept.get(p.a) ?? 0) >= BACKBONE && (kept.get(p.b) ?? 0) >= BACKBONE) continue;
    kept.set(p.a, (kept.get(p.a) ?? 0) + 1);
    kept.set(p.b, (kept.get(p.b) ?? 0) + 1);
    backbone.add(id);
  }
  const linked = new Set([...pairs].filter(([id]) => backbone.has(id)).flatMap(([, p]) => [p.a, p.b]));
  const wired = top.filter((n) => linked.has(n.id));
  const alone = top.filter((n) => !linked.has(n.id) && n.id !== LOOSE && !isSmall.has(n.id));
  const rest = top.find((n) => n.id === LOOSE);

  const at = new Map<string, Pt>();
  const bends = new Map<string, { from: string; pts: Pt[] }>();
  // each group of parts that call each other is laid out alone: callers at the left, what they share at the right
  const root = new Map<string, string>(wired.map((n) => [n.id, n.id]));
  const find = (x: string): string => (root.get(x) === x ? x : find(root.get(x)!));
  for (const [id, p] of pairs) if (backbone.has(id)) root.set(find(p.a), find(p.b));
  const groups = [...new Set(wired.map((n) => find(n.id)))].map((r) => wired.filter((n) => find(n.id) === r));
  const laids = await Promise.all(
    groups.map(
      (g) =>
        engine(spare).layout({
          id: "root",
          layoutOptions: {
            "elk.algorithm": "layered",
            "elk.direction": "RIGHT",
            "elk.edgeRouting": "POLYLINE",
            "elk.json.edgeCoords": "ROOT",
            "elk.layered.spacing.nodeNodeBetweenLayers": "110",
            "elk.layered.spacing.edgeNodeBetweenLayers": "30",
            "elk.spacing.nodeNode": "28",
            "elk.spacing.edgeNode": "24",
            "elk.layered.cycleBreaking.strategy": "GREEDY",
            "elk.layered.layering.strategy": "NETWORK_SIMPLEX",
            "elk.layered.crossingMinimization.strategy": "LAYER_SWEEP",
            "elk.layered.thoroughness": "30",
            "elk.layered.nodePlacement.strategy": "BRANDES_KOEPF",
            "elk.layered.nodePlacement.favorStraightEdges": "true",
          },
          children: g.map((n) => ({ id: n.id, ...dims(n) })),
          edges: [...pairs]
            .filter(([id, p]) => backbone.has(id) && find(p.a) === find(g[0].id))
            .map(([, p]) => p)
            .map((p) => ({ id: `${p.a}>${p.b}`, ...(p.fwd * 2 >= p.w ? { sources: [p.a], targets: [p.b] } : { sources: [p.b], targets: [p.a] }) })),
        }) as unknown as Promise<Laid>,
    ),
  );
  const GAP = 56;
  // the group that holds the first part comes first, as the panel lists them: the biggest part of a change, the first part of a plan.
  // Then rows up to a width that makes the picture screen-shaped
  const rank = new Map(top.map((n, i) => [n.id, i]));
  const lead = (l: Laid) => Math.min(...(l.children ?? []).map((c) => rank.get(c.id) ?? top.length));
  laids.sort((p, q) => lead(p) - lead(q));
  const area = laids.reduce((t, l) => t + (l.width + GAP) * (l.height + GAP), 0);
  const maxW = Math.max(...laids.map((l) => l.width), Math.sqrt(area * 1.6));
  let [x, y, rowH, right] = [0, 0, 0, 0];
  for (const l of laids) {
    if (x > 0 && x + l.width > maxW) [x, y, rowH] = [0, y + rowH + GAP, 0];
    for (const c of l.children ?? []) at.set(c.id, { x: c.x + x, y: c.y + y });
    for (const e of l.edges ?? []) {
      const sec = e.sections?.[0];
      if (sec) bends.set(e.id, { from: (e as { sources?: string[] }).sources?.[0] ?? "", pts: (sec.bendPoints ?? []).map((q) => ({ x: q.x + x, y: q.y + y })) });
    }
    right = Math.max(right, x + l.width);
    x += l.width + GAP;
    rowH = Math.max(rowH, l.height);
  }
  const bottom = laids.length ? y + rowH : 0;

  // the rest in rows as wide as the layered part, or as a screen when that is narrow
  // three across fits beside the open panel on a laptop at a size that can be read; four ran under the panel
  const wide = Math.max(right, 3 * (PART_W + GAP));
  [x, y, rowH] = [0, wired.length ? bottom + 70 : 0, 0];
  const row = (n: VNode) => {
    const d = dims(n);
    if (x > 0 && x + d.width > wide) [x, y, rowH] = [0, y + rowH + GAP, 0];
    at.set(n.id, { x, y });
    x += d.width + GAP;
    rowH = Math.max(rowH, d.height);
  };
  alone.sort((p, q) => dims(q).width * dims(q).height - dims(p).width * dims(p).height).forEach(row);
  // the parts come biggest first: the block that holds the first of them is drawn at the top, so the eye lands on it
  const head = top.find((n) => n.id !== LOOSE && !isSmall.has(n.id));
  if (wired.length && alone.length && head && !linked.has(head.id)) {
    const start = bottom + 70;
    const down = y + rowH - start + 70;
    for (const n of alone) at.set(n.id, { x: at.get(n.id)!.x, y: at.get(n.id)!.y - start });
    for (const n of wired) at.set(n.id, { x: at.get(n.id)!.x, y: at.get(n.id)!.y + down });
    for (const b of bends.values()) b.pts = b.pts.map((q) => ({ x: q.x, y: q.y + down }));
    y = down + bottom - rowH;
  }
  // the smaller parts: a compact grid under the picture, a heading for the lot and one for each folder, the most changed folder first
  const headings: NonNullable<Placed["headings"]> = [];
  if (smalls.length) {
    const folders = new Map<string, VNode[]>();
    for (const n of smalls) (folders.get(n.folder ?? "other") ?? folders.set(n.folder ?? "other", []).get(n.folder ?? "other")!).push(n);
    const order = [...folders].sort((p, q) => q[1].length - p[1].length || p[0].localeCompare(q[0]));
    y += alone.length || wired.length ? rowH + 90 : 0;
    const all = smalls.find((n) => n.smallTotal)?.smallTotal ?? smalls.length;
    headings.push({
      x: 0,
      y,
      w: wide,
      text:
        all > smalls.length
          ? `${all.toLocaleString()} smaller parts · the ${smalls.length} biggest are drawn. Search and By folder reach the others.`
          : `${smalls.length} smaller part${smalls.length === 1 ? "" : "s"}`,
      level: 1,
    });
    y += 44;
    const cols = Math.max(1, Math.floor((wide + 16) / (SMALL_W + 16)));
    for (const [name, list] of order) {
      const inFolder = list[0]?.folderTotal ?? list.length;
      headings.push({ x: 0, y, w: wide, text: inFolder > list.length ? `${name} · ${list.length} of ${inFolder.toLocaleString()}` : `${name} · ${list.length}`, level: 2 });
      y += 30;
      list.forEach((n, i) => at.set(n.id, { x: (i % cols) * (SMALL_W + 16), y: y + Math.floor(i / cols) * (SMALL_H + 14) }));
      y += Math.ceil(list.length / cols) * (SMALL_H + 14) + 22;
    }
    rowH = 0;
    y -= 22;
  }
  if (rest) {
    [x, y] = [0, y + (alone.length || smalls.length ? (smalls.length ? 60 : rowH + 70) : 0)];
    row(rest);
  }

  const boxes: Placed["boxes"] = {};
  const routes: Placed["routes"] = {};
  const plain = new Set<string>();
  for (const n of top) {
    const p = at.get(n.id)!;
    const sub = subs.get(n.id);
    if (!sub) {
      const d = dims(n);
      boxes[n.id] = { x: p.x, y: p.y, w: d.width, h: d.height };
      continue;
    }
    const [ox, oy] = [p.x - sub.boxes[n.id].x, p.y - sub.boxes[n.id].y];
    for (const [id, b] of Object.entries(sub.boxes)) boxes[id] = b.parent ? b : { ...b, x: b.x + ox, y: b.y + oy };
    for (const [id, r] of Object.entries(sub.routes)) routes[id] = { ...r, points: r.points.map((q) => ({ x: q.x + ox, y: q.y + oy })), label: r.label && { x: r.label.x + ox, y: r.label.y + oy } };
    sub.plain.forEach((id) => plain.add(id));
  }
  const where = absolute(boxes);

  // the arrows between parts: ports along the side of a box, in the order of where the other end is
  type Plan = { a: Arrow; s: Side; t: Side; fwd: boolean };
  const plans: Plan[] = [];
  for (const a of every) {
    if (routes[a.id] || !where[a.s] || !where[a.t]) continue;
    const [rs, rt] = [where[a.s], where[a.t]];
    const [hs, ht] = [home.get(a.s), home.get(a.t)];
    const wide = hs !== LOOSE && ht !== LOOSE;
    if (wide && rs.x + rs.w + 20 <= rt.x) plans.push({ a, s: "r", t: "l", fwd: true });
    else if (rt.x + rt.w + 20 <= rs.x) plans.push({ a, s: "l", t: "r", fwd: false });
    else if (rt.y + rt.h / 2 >= rs.y + rs.h / 2) plans.push({ a, s: "b", t: "t", fwd: false });
    else plans.push({ a, s: "t", t: "b", fwd: false });
  }
  const ends = new Map<string, { plan: Plan; end: "s" | "t"; key: number }[]>();
  const list = (id: string, side: Side, plan: Plan, end: "s" | "t", other: Rect) => {
    const k = `${id}|${side}`;
    const horizontal = side === "l" || side === "r";
    (ends.get(k) ?? ends.set(k, []).get(k)!).push({ plan, end, key: horizontal ? other.y + other.h / 2 : other.x + other.w / 2 });
  };
  for (const p of plans) {
    list(p.a.s, p.s, p, "s", where[p.a.t]);
    list(p.a.t, p.t, p, "t", where[p.a.s]);
  }
  const port = (plan: Plan, end: "s" | "t"): Pt => {
    const id = end === "s" ? plan.a.s : plan.a.t;
    const side = end === "s" ? plan.s : plan.t;
    const group = ends.get(`${id}|${side}`)!.sort((p, q) => p.key - q.key || p.plan.a.id.localeCompare(q.plan.a.id));
    const f = 0.18 + (0.64 * (group.findIndex((g) => g.plan === plan && g.end === end) + 0.5)) / group.length;
    const r = where[id];
    return side === "l" ? { x: r.x, y: r.y + r.h * f } : side === "r" ? { x: r.x + r.w, y: r.y + r.h * f } : side === "t" ? { x: r.x + r.w * f, y: r.y } : { x: r.x + r.w * f, y: r.y + r.h };
  };
  const placed: Rect[] = Object.values(where);
  const labels: Rect[] = [];
  // an arrow that leaves or reaches a function inside an open part goes round the boxes of it
  const parents = new Set(Object.values(boxes).map((b) => b.parent));
  const leaf = Object.fromEntries(Object.entries(where).filter(([id]) => !parents.has(id) && !open.has(id)));
  const inner = routeAround(
    leaf,
    plans.filter((p) => home.get(p.a.s) !== p.a.s || home.get(p.a.t) !== p.a.t).map((p) => ({ id: p.a.id, s: p.a.s, t: p.a.t })),
  );
  for (const plan of plans) {
    const [p0, p1] = [port(plan, "s"), port(plan, "t")];
    let pts: Pt[];
    const pair = (() => {
      const [s, t] = [home.get(plan.a.s)!, home.get(plan.a.t)!];
      const [a, b] = s < t ? [s, t] : [t, s];
      return bends.get(`${a}>${b}`);
    })();
    if (inner.has(plan.a.id)) pts = inner.get(plan.a.id)!;
    else if (plan.fwd) {
      // the bends the layout engine found run clear of the boxes between; they are read from the source to the target
      const mid = pair ? (pair.from === home.get(plan.a.s) ? pair.pts : [...pair.pts].reverse()) : [];
      pts = [p0, { x: p0.x + 26, y: p0.y }, ...mid, { x: p1.x - 26, y: p1.y }, p1];
      if (!mid.length) {
        const mx = (p0.x + p1.x) / 2;
        pts = [p0, { x: mx, y: p0.y }, { x: mx, y: p1.y }, p1];
      }
    } else if (plan.s === "l" || plan.s === "r") {
      const mx = (p0.x + p1.x) / 2;
      pts = [p0, { x: mx, y: p0.y }, { x: mx, y: p1.y }, p1];
    } else {
      const my = (p0.y + p1.y) / 2;
      pts = [p0, { x: p0.x, y: my }, { x: p1.x, y: my }, p1];
    }
    const route: Route = { points: pts, round: inner.has(plan.a.id) ? 10 : 40 };
    const words = arrowWords(plan.a);
    if (words) {
      const w = labelWidth(words);
      const len = pts.slice(1).reduce((t, q, i) => t + Math.hypot(q.x - pts[i].x, q.y - pts[i].y), 0);
      const tries = [90, 130, 170, 60, 210].filter((d) => d < len - 30);
      const hit = (c: Pt) => {
        const r = { x: c.x - w / 2 - 3, y: c.y - LABEL_H / 2 - 3, w: w + 6, h: LABEL_H + 6 };
        return placed.filter((b) => touch(r, b)).length * 10 + labels.filter((b) => touch(r, b)).length * 100;
      };
      const spots = tries.map((d) => along(pts, d));
      const costs = spots.map(hit);
      const c = spots[costs.indexOf(Math.min(...costs))] ?? along(pts, Math.min(60, len / 2));
      route.label = c;
      labels.push({ x: c.x - w / 2, y: c.y - LABEL_H / 2, w, h: LABEL_H });
    }
    routes[plan.a.id] = route;
  }
  const restIds = new Set(every.filter((a) => routes[a.id] && backbone.has(pairKey(home.get(a.s), home.get(a.t))) && home.get(a.s) !== home.get(a.t)).map((a) => a.id));
  return { boxes, routes, open, plain, rest: restIds, headings };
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
