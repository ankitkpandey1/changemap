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
import { boxLabel, type Layout } from "./layout";
import { counts, WORD, type Data, type Mod, type Mode } from "./types";

const EDGE_COLOR = { before: "var(--red)", now: "var(--green)", both: "var(--edge)" } as const;
const MINI = { new: "#3fa565", gone: "#d6534a", changed: "#d9a300", other: "#b8c0cb" } as const;

type ModData = { mod: Mod; label: string; dim: boolean; picked: boolean; seen: boolean };

function ModNode({ data }: NodeProps<Node<ModData>>) {
  const { mod, label, dim, picked, seen } = data;
  const c = counts(mod);
  const tip =
    `${mod.name} · ${WORD[mod.status]}` +
    (mod.fns.length ? `\n${c.added} functions added, ${c.removed} removed, ${c.changed} changed` : "");
  return (
    <div className={`box st-${mod.status}${dim ? " dim" : ""}${picked ? " picked" : ""}`} title={tip}>
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <div className="box-name">
        {label}
        {seen && <span className="seen" aria-label="looked at">✓</span>}
      </div>
      {mod.fns.length > 0 && (
        <div className="box-counts">
          {c.added > 0 && <span className="c-add">+{c.added}</span>}
          {c.removed > 0 && <span className="c-del">−{c.removed}</span>}
          {c.changed > 0 && <span className="c-chg">~{c.changed}</span>}
        </div>
      )}
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  );
}

function GroupNode({ data }: NodeProps<Node<{ label: string; dim: boolean }>>) {
  return (
    <div className={`group${data.dim ? " dim" : ""}`}>
      <div className="group-name">{data.label}</div>
    </div>
  );
}

const nodeTypes = { mod: ModNode, pkg: GroupNode };

export function hiddenIn(mode: Mode, status: string) {
  return (mode === "before" && status === "new") || (mode === "now" && status === "gone");
}

interface Props {
  data: Data;
  layout: Layout;
  mode: Mode;
  /** ids of boxes and arrows to keep lit; null lights everything */
  focus: Set<string> | null;
  picked: string | null;
  seen: Set<string>;
  /** changes when the map should bring the lit boxes into view */
  fitKey: number;
  onPick: (id: string | null) => void;
}

export function MapView({ data, layout, mode, focus, picked, seen, fitKey, onPick }: Props) {
  const flow = useReactFlow();

  const nodes = useMemo<Node[]>(() => {
    const out: Node[] = [];
    for (const [id, g] of Object.entries(layout.groups)) {
      const kids = Object.keys(layout.mods).filter((k) => layout.mods[k].parent === id);
      const shown = kids.filter((k) => !hiddenIn(mode, data.mods[k].status));
      out.push({
        id,
        type: "pkg",
        position: { x: g.x, y: g.y },
        width: g.w,
        height: g.h,
        data: { label: g.label, dim: !!focus && !shown.some((k) => focus.has(k)) },
        hidden: shown.length === 0,
        selectable: false,
        draggable: false,
        zIndex: -1,
      });
    }
    for (const [id, b] of Object.entries(layout.mods)) {
      const mod = data.mods[id];
      out.push({
        id,
        type: "mod",
        position: { x: b.x, y: b.y },
        parentId: b.parent,
        width: b.w,
        height: b.h,
        data: {
          mod,
          label: boxLabel(data, id),
          dim: !!focus && !focus.has(id),
          picked: picked === id,
          seen: seen.has(id),
        },
        hidden: hiddenIn(mode, mod.status),
        draggable: false,
      });
    }
    return out;
  }, [data, layout, mode, focus, picked, seen]);

  const edges = useMemo<Edge[]>(
    () =>
      Object.entries(data.edges).map(([id, e]) => {
        const color = EDGE_COLOR[e.when];
        const dim = !!focus && !focus.has(id);
        const strong = e.when !== "both";
        return {
          id,
          source: e.a,
          target: e.b,
          hidden: (mode === "before" && e.when === "now") || (mode === "now" && e.when === "before"),
          zIndex: 5,
          interactionWidth: 22,
          style: {
            stroke: color,
            strokeWidth: picked === id ? 4 : strong ? 2.2 : 1.3,
            opacity: dim ? 0.08 : 1,
          },
          markerEnd: { type: MarkerType.ArrowClosed, color, width: 16, height: 16 },
        };
      }),
    [data, mode, focus, picked],
  );

  // Bring what is lit into view, but only when asked: a click on the map must not move it.
  useEffect(() => {
    if (!fitKey) return;
    const ids = focus ? [...focus].filter((id) => data.mods[id] && !hiddenIn(mode, data.mods[id].status)) : [];
    const t = setTimeout(() => {
      flow.fitView({
        nodes: ids.length ? ids.map((id) => ({ id })) : undefined,
        duration: 350,
        padding: ids.length ? 0.3 : 0.08,
        maxZoom: 1.1,
      });
    }, 30);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fitKey]);

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      fitView
      minZoom={0.1}
      maxZoom={2.5}
      nodesDraggable={false}
      nodesConnectable={false}
      elementsSelectable={false}
      proOptions={{ hideAttribution: true }}
      onNodeClick={(_, n) => n.type === "mod" && onPick(n.id)}
      onEdgeClick={(_, e) => onPick(e.id)}
      onPaneClick={() => onPick(null)}
    >
      <Background gap={24} size={1} color="var(--dots)" />
      <Controls showInteractive={false} position="top-right" />
      <MiniMap
        pannable
        zoomable
        position="bottom-right"
        nodeColor={(n) => (n.type === "mod" ? MINI[(n.data as ModData).mod.status] : "transparent")}
        nodeStrokeWidth={0}
        maskColor="var(--mask)"
      />
    </ReactFlow>
  );
}
