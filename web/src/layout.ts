import ELK from "elkjs/lib/elk.bundled.js";
import { arrows, packages, pkgLine, tree, type VNode } from "./model";
import type { Data } from "./types";

export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
  parent?: string;
}

export type Layout = Record<string, Box>;

/** Height of the title row of an open box. */
export const HEAD = 38;

function size(n: VNode, line = ""): { width: number; height: number } {
  if (n.kind === "pkg") return { width: Math.max(210, n.label.length * 9.5 + 110, line.length * 6.9 + 30), height: 84 };
  if (n.kind === "mod") return { width: Math.max(120, n.label.length * 8.6 + 64), height: 54 };
  return { width: Math.max(120, n.label.length * 7.6 + 46), height: 34 };
}

function elkNode(n: VNode, data: Data): any {
  if (!n.open) return { id: n.id, ...size(n, n.kind === "pkg" ? pkgLine(data, packages(data).get(n.label) ?? []) : "") };
  const kids = n.children.map((c) => elkNode(c, data));
  // functions of one module get one width, so they read as a list
  const widest = Math.max(...n.children.filter((c) => c.kind === "fn").map((c) => size(c).width), 0);
  for (const k of kids) if (k.id.startsWith("f:")) k.width = widest;
  return {
    id: n.id,
    children: kids,
    layoutOptions: {
      "elk.padding": `[top=${HEAD + 8},left=14,bottom=14,right=14]`,
      "elk.nodeSize.constraints": "MINIMUM_SIZE",
      "elk.nodeSize.minimum": `(${Math.round(n.label.length * 8.6 + 190)},${HEAD + 30})`,
    },
  };
}

/**
 * One left-to-right layout of everything on the map, before and now together,
 * so a box keeps its place when the view switches between the two sides.
 */
export async function layout(data: Data, open: Set<string>): Promise<Layout> {
  const top = tree(data, open);
  const links = arrows(data, open, "change");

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

  const elk = new ELK();
  const parts = await Promise.all(
    [...new Set(top.map((n) => find(n.id)))].map((r) =>
      elk.layout({
        id: "root",
        layoutOptions: {
          "elk.algorithm": "layered",
          "elk.direction": "RIGHT",
          "elk.hierarchyHandling": "INCLUDE_CHILDREN",
          "elk.layered.spacing.nodeNodeBetweenLayers": "110",
          "elk.spacing.nodeNode": "18",
          "elk.spacing.edgeNode": "18",
          "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX",
          "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES",
        },
        children: top.filter((n) => find(n.id) === r).map((n) => elkNode(n, data)),
        edges: links.filter((l) => find(home.get(l.s)!) === r).map((l) => ({ id: l.id, sources: [l.s], targets: [l.t] })),
      }) as Promise<any>,
    ),
  );

  // Biggest part first, then fill rows up to a width that gives a screen-shaped picture.
  parts.sort((a, b) => b.width * b.height - a.width * a.height);
  const GAP = 56;
  const area = parts.reduce((n, p) => n + (p.width + GAP) * (p.height + GAP), 0);
  const maxW = Math.max(parts[0]?.width ?? 0, Math.sqrt(area * 1.7));
  const out: Layout = {};
  const place = (c: any, dx: number, dy: number, parent?: string) => {
    out[c.id] = { x: c.x + dx, y: c.y + dy, w: c.width, h: c.height, parent };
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
    x += p.width + GAP;
    rowH = Math.max(rowH, p.height);
  }
  return out;
}
