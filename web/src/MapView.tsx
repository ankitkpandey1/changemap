import { useEffect, useMemo } from "react";
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  useReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import { ChevronDown, ChevronRight, Check, Flag } from "lucide-react";
import type { Layout } from "./layout";
import { arrows, fnHidden, fnsOf, isFn, modHidden, parseFn, pkgLine, pkgStatus, quiet, tally, tree, type VNode } from "./model";
import type { Data, Mode, Status } from "./types";

const MINI: Record<string, string> = { new: "#3fa565", gone: "#d6534a", changed: "#d9a300", other: "#b8c0cb" };

export interface Badge {
  n: number;
  side: "before" | "now";
}

type BoxData = {
  kind: "pkg" | "mod" | "fn";
  label: string;
  status: Status;
  /** colour on the minimap; a closed package takes the status that dominates inside it */
  mini: Status;
  open: boolean;
  canOpen: boolean;
  line: string;
  added: number;
  removed: number;
  changed: number;
  dim: boolean;
  picked: boolean;
  seen: boolean;
  flagged: boolean;
  badge?: Badge;
};

function Counts({ d }: { d: BoxData }) {
  if (!d.added && !d.removed && !d.changed) return null;
  return (
    <span className="box-counts">
      {d.added > 0 && <span className="c-add">+{d.added}</span>}
      {d.removed > 0 && <span className="c-del">−{d.removed}</span>}
      {d.changed > 0 && <span className="c-chg">~{d.changed}</span>}
    </span>
  );
}

function Bar({ d }: { d: BoxData }) {
  const total = d.added + d.removed + d.changed;
  if (!total) return null;
  return (
    <span className="bar" aria-hidden="true">
      {d.added > 0 && <i className="b-add" style={{ flexGrow: d.added }} />}
      {d.removed > 0 && <i className="b-del" style={{ flexGrow: d.removed }} />}
      {d.changed > 0 && <i className="b-chg" style={{ flexGrow: d.changed }} />}
    </span>
  );
}

function BoxNode({ data: d }: NodeProps<Node<BoxData>>) {
  const cls = `k-${d.kind} st-${d.status}${d.dim ? " dim" : ""}${d.picked ? " picked" : ""}`;
  const handles = (
    <>
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </>
  );
  const badge = d.badge && <span className={`step-no s-${d.badge.side}`}>{d.badge.n}</span>;
  if (d.open)
    return (
      <div className={`shell ${cls}`}>
        {handles}
        <div className="shell-head" title="Click to close">
          <ChevronDown size={15} aria-hidden="true" />
          <span className="box-name">{d.label}</span>
          <Counts d={d} />
          {d.flagged && <Flag size={13} className="flagged" aria-label="flagged" />}
          <span className="shell-line">{d.line}</span>
        </div>
        {badge}
      </div>
    );
  return (
    <div className={`box ${cls}`} title={d.line || undefined}>
      {handles}
      <span className="box-top">
        {d.canOpen && <ChevronRight size={14} aria-hidden="true" className="chev" />}
        <span className="box-name">{d.label}</span>
        {d.seen && <Check size={12} aria-label="looked at" className="seen" />}
        {d.flagged && <Flag size={13} className="flagged" aria-label="flagged" />}
        <Counts d={d} />
      </span>
      {d.kind === "pkg" && <span className="box-line">{d.line}</span>}
      {d.kind === "pkg" && <Bar d={d} />}
      {badge}
    </div>
  );
}

const nodeTypes = { box: BoxNode };

interface Props {
  data: Data;
  layout: Layout;
  open: Set<string>;
  mode: Mode;
  /** ids of boxes to keep lit; null lights everything */
  focus: Set<string> | null;
  picked: string | null;
  badges: Map<string, Badge>;
  seen: Set<string>;
  flagged: Set<string>;
  /** changes when the map should bring the lit boxes into view */
  fitKey: number;
  onBox: (id: string) => void;
  onArrow: (id: string) => void;
  onNothing: () => void;
}

export function MapView({ data, layout, open, mode, focus, picked, badges, seen, flagged, fitKey, onBox, onArrow, onNothing }: Props) {
  const flow = useReactFlow();

  const { nodes, lit } = useMemo(() => {
    const nodes: Node<BoxData>[] = [];
    const lit = new Set<string>();
    const add = (n: VNode, parent?: string): boolean => {
      const b = layout[n.id];
      if (!b) return false;
      let d: Omit<BoxData, "dim" | "picked" | "seen" | "flagged" | "badge" | "kind" | "label" | "open">;
      let hidden = false;
      if (n.kind === "pkg") {
        const ids = Object.keys(data.mods).filter((k) => data.mods[k].group === n.label);
        const mods = ids.map((k) => data.mods[k]);
        const t = tally(mods);
        const all = (s: Status) => mods.every((m) => m.status === s);
        d = { status: all("new") ? "new" : all("gone") ? "gone" : "other", mini: pkgStatus(mods), canOpen: true, line: pkgLine(data, ids), ...t };
        hidden = mods.every((m) => modHidden(mode, m.status));
      } else if (n.kind === "mod") {
        const m = data.mods[n.id];
        const t = tally([m]);
        const fns = fnsOf(data, n.id).length;
        const status: Status = quiet(m) ? "other" : m.status;
        d = { status, mini: status, canOpen: fns > 0, line: m.status === "other" ? "not edited" : m.status === "new" ? "new module" : m.status === "gone" ? "deleted module" : quiet(m) ? "only comments changed" : "changed module", ...t };
        hidden = modHidden(mode, m.status);
      } else {
        const { mod, fn } = parseFn(n.id);
        const f = fnsOf(data, mod).find((x) => x.name === fn)!;
        const status: Status = f.kind === "same" || f.docs ? "other" : f.kind === "new" ? "new" : f.kind === "gone" ? "gone" : "changed";
        d = { status, mini: status, canOpen: false, line: f.docs ? "only comments changed" : f.kind === "same" ? "not edited" : "", added: 0, removed: 0, changed: 0 };
        hidden = fnHidden(mode, f.kind) || modHidden(mode, data.mods[mod].status);
      }
      const at = nodes.length;
      nodes.push({
        id: n.id,
        type: "box",
        position: { x: b.x, y: b.y },
        parentId: parent,
        width: b.w,
        height: b.h,
        hidden,
        draggable: false,
        zIndex: n.kind === "pkg" ? 0 : n.kind === "mod" ? 1 : 2,
        data: { ...d, kind: n.kind, label: n.label, open: n.open, dim: false, picked: picked === n.id, seen: seen.has(n.id), flagged: flagged.has(n.id), badge: badges.get(n.id) },
      });
      // a box is lit when it, or anything inside it, is in focus
      let on = !focus || focus.has(n.id);
      for (const c of n.children) on = add(c, n.id) || on;
      nodes[at].data.dim = !on;
      if (on && !hidden) lit.add(n.id);
      return on;
    };
    tree(data, open).forEach((n) => add(n));
    return { nodes, lit };
  }, [data, layout, open, mode, focus, picked, badges, seen, flagged]);

  const edges = useMemo<Edge[]>(() => {
    return arrows(data, open, mode)
      .filter((a) => layout[a.s] && layout[a.t])
      .map((a) => {
        const kind = a.added && a.gone ? "mixed" : a.added ? "now" : a.gone ? "before" : "both";
        const color = { mixed: "var(--amber-line)", now: "var(--green)", before: "var(--red)", both: "var(--edge)" }[kind];
        const on = !focus || (focus.has(a.s) && focus.has(a.t)) || (lit.has(a.s) && lit.has(a.t));
        const words = [a.added && `${a.added} new`, a.gone && `${a.gone} gone`].filter(Boolean).join(" · ");
        const both = !isFn(a.s) && !isFn(a.t);
        return {
          id: a.id,
          source: a.s,
          target: a.t,
          zIndex: 5,
          interactionWidth: 22,
          label: both && words && mode === "change" ? words : undefined,
          labelShowBg: true,
          labelBgPadding: [7, 4] as [number, number],
          labelBgBorderRadius: 9,
          className: `arrow a-${kind}${on ? "" : " dim"}${picked === a.id ? " picked" : ""}`,
          style: {
            stroke: color,
            strokeWidth: picked === a.id ? 4 : kind === "both" ? 1.3 : 2.2,
            strokeDasharray: kind === "before" && mode === "change" ? "6 5" : a.guessed === a.calls.length ? "1.5 5" : undefined,
            strokeLinecap: a.guessed === a.calls.length ? "round" : undefined,
          },
          markerEnd: { type: MarkerType.ArrowClosed, color, width: 16, height: 16 },
        };
      });
  }, [data, layout, open, mode, focus, picked, lit]);

  // Bring what is lit into view, but only when asked: a click on the map must not move it.
  useEffect(() => {
    const ids = focus ? [...focus].filter((id) => layout[id]) : [];
    const t = setTimeout(() => {
      flow.fitView({ nodes: ids.length ? ids.map((id) => ({ id })) : undefined, duration: 350, padding: ids.length ? 0.3 : 0.12, maxZoom: 1.15, minZoom: ids.length ? 0.6 : 0.1 });
    }, 60);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fitKey, layout]);

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      fitView
      fitViewOptions={{ padding: 0.12, maxZoom: 1.15 }}
      minZoom={0.1}
      maxZoom={2.5}
      nodesDraggable={false}
      nodesConnectable={false}
      elementsSelectable={false}
      proOptions={{ hideAttribution: true }}
      onNodeClick={(_, n) => onBox(n.id)}
      onEdgeClick={(_, e) => onArrow(e.id)}
      onPaneClick={onNothing}
    >
      <Background gap={24} size={1} color="var(--dots)" />
      <Controls showInteractive={false} position="top-right" />
      <MiniMap
        pannable
        zoomable
        position="bottom-right"
        nodeColor={(n) => {
          const d = n.data as BoxData;
          return d.open ? "transparent" : MINI[d.mini];
        }}
        nodeStrokeWidth={0}
        maskColor="var(--mask)"
      />
    </ReactFlow>
  );
}
