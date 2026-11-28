import ELK from "elkjs/lib/elk.bundled.js";
import type { Data } from "./types";

export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
  parent?: string;
}

export interface Layout {
  mods: Record<string, Box>;
  groups: Record<string, Box & { label: string }>;
}

export const groupId = (name: string) => "g:" + name;

/** Text shown in a module's box: inside a group the group name is not repeated. */
export function boxLabel(data: Data, id: string) {
  const m = data.mods[id];
  return m.group ? m.leaf : m.name;
}

/**
 * One layered left-to-right layout of everything, before and after together,
 * so a box keeps its place when the view switches.
 */
export async function layout(data: Data): Promise<Layout> {
  const children: any[] = [];
  const groups = new Map<string, any>();
  for (const id of Object.keys(data.mods).sort()) {
    const m = data.mods[id];
    const big = Math.min(4, Math.floor(m.fns.length / 8));
    const node = {
      id,
      width: Math.max(96, boxLabel(data, id).length * (8.4 + big * 0.5) + 40),
      height: (m.fns.length ? 56 : 40) + big * 3,
    };
    if (!m.group) {
      children.push(node);
      continue;
    }
    let g = groups.get(m.group);
    if (!g) {
      g = {
        id: groupId(m.group),
        children: [],
        layoutOptions: { "elk.padding": "[top=40,left=16,bottom=16,right=16]" },
      };
      groups.set(m.group, g);
      children.push(g);
    }
    g.children.push(node);
  }
  // Parts with no call between them are laid out one by one and then packed into rows.
  // Left to itself the layered layout stacks them in one tall column.
  const top = new Map<string, string>();
  for (const c of children) for (const k of c.children ?? [c]) top.set(k.id, c.id);
  const root = new Map<string, string>(children.map((c) => [c.id, c.id]));
  const find = (x: string): string => (root.get(x) === x ? x : find(root.get(x)!));
  const edgeIds = Object.keys(data.edges).sort();
  for (const id of edgeIds) root.set(find(top.get(data.edges[id].a)!), find(top.get(data.edges[id].b)!));

  const elk = new ELK();
  const parts = await Promise.all(
    [...new Set(children.map((c) => find(c.id)))].map((r) =>
      elk.layout({
        id: "root",
        layoutOptions: {
          "elk.algorithm": "layered",
          "elk.direction": "RIGHT",
          "elk.hierarchyHandling": "INCLUDE_CHILDREN",
          "elk.layered.spacing.nodeNodeBetweenLayers": "90",
          "elk.spacing.nodeNode": "22",
          "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX",
          "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES",
        },
        children: children.filter((c) => find(c.id) === r),
        edges: edgeIds
          .filter((id) => find(top.get(data.edges[id].a)!) === r)
          .map((id) => ({ id, sources: [data.edges[id].a], targets: [data.edges[id].b] })),
      }) as Promise<any>,
    ),
  );

  // Biggest part first, then fill rows up to a width that gives a screen-shaped picture.
  parts.sort((a, b) => b.width * b.height - a.width * a.height);
  const GAP = 48;
  const area = parts.reduce((n, p) => n + (p.width + GAP) * (p.height + GAP), 0);
  const maxW = Math.max(parts[0]?.width ?? 0, Math.sqrt(area * 1.6));
  const result: Layout = { mods: {}, groups: {} };
  let x = 0;
  let y = 0;
  let rowH = 0;
  for (const p of parts) {
    if (x > 0 && x + p.width > maxW) {
      x = 0;
      y += rowH + GAP;
      rowH = 0;
    }
    for (const c of p.children ?? []) {
      if (c.children) {
        result.groups[c.id] = { x: x + c.x, y: y + c.y, w: c.width, h: c.height, label: c.id.slice(2) };
        for (const k of c.children) result.mods[k.id] = { x: k.x, y: k.y, w: k.width, h: k.height, parent: c.id };
      } else {
        result.mods[c.id] = { x: x + c.x, y: y + c.y, w: c.width, h: c.height };
      }
    }
    x += p.width + GAP;
    rowH = Math.max(rowH, p.height);
  }
  return result;
}
