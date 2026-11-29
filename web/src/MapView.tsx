import { useEffect, useMemo, useRef } from "react";
import { Background, BaseEdge, Controls, Handle, MarkerType, MiniMap, Position, ReactFlow, useReactFlow, useStoreApi, type Edge, type EdgeProps, type Node, type NodeProps } from "@xyflow/react";
import { ChevronDown, ChevronRight, Check, CircleCheck, CircleHelp, CircleX, Flag } from "lucide-react";
import { absolute, arrowWords, type Placed, type Pt } from "./layout";
import { arrows, boxName, classesOf, clsStatus, drawnIn, fnHidden, fnsOf, fnTally, modHidden, parseCls, parseFn, pkgLine, pkgStatus, quiet, tally, tree, type VNode } from "./model";
import type { Verdict } from "./flags";
import type { Mark } from "./watch";
import { WORD, type Data, type Mod, type Mode, type Status } from "./types";

/** What a box or arrow says about the plan against what was built. */
type Drawn = "yes" | "no" | "extra" | "mixed";

const GLYPH: Record<Verdict, string> = { accept: "\u2713", reject: "\u2715", ask: "?" };

/** How a module, or a function, reads against the built code. */
const drawn = (x: { built?: "yes" | "no"; unplanned?: boolean }): Drawn | undefined => (x.unplanned ? "extra" : x.built);

function drawnAll(mods: Mod[]): Drawn | undefined {
  const kinds = new Set(mods.map(drawn));
  return kinds.size === 1 ? [...kinds][0] : kinds.size > 1 ? "mixed" : undefined;
}

const builtLine = (mods: Mod[]) =>
  [
    [mods.filter((m) => drawn(m) === "yes").length, "built"],
    [mods.filter((m) => drawn(m) === "no").length, "missing"],
    [mods.filter((m) => drawn(m) === "extra").length, "not planned"],
  ]
    .filter(([k]) => k)
    .map(([k, w]) => `${k} ${w}`)
    .join(" · ");

const MINI: Record<string, string> = { new: "#3fa565", gone: "#d6534a", changed: "#d9a300", other: "#b8c0cb" };

export interface Badge {
  n: number;
  side: "before" | "now";
}

type BoxData = {
  kind: "pkg" | "mod" | "cls" | "fn";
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
  /** drawn dashed: the plan makes a claim about it */
  dashed: boolean;
  verdict?: Verdict;
  mark?: Mark;
  built?: Drawn;
};

const SAY: Record<Verdict, [typeof CircleCheck, string]> = { accept: [CircleCheck, "accepted"], reject: [CircleX, "rejected"], ask: [CircleHelp, "you asked a question"] };
const BUILT_SAY: Record<Drawn, string> = { yes: "built", no: "not found in the code", extra: "built, not in the plan", mixed: "" };

/** The small marks on a box: your answer to the plan, "looked at", flagged, and just changed. */
function Marks({ d }: { d: BoxData }) {
  const [Icon, word] = d.verdict ? SAY[d.verdict] : [null, ""];
  return (
    <>
      {Icon && <Icon size={14} className={`ans ans-${d.verdict}`} aria-label={word} />}
      {d.seen && !d.verdict && <Check size={12} aria-label="looked at" className="seen" />}
      {d.flagged && <Flag size={13} className="flagged" aria-label="flagged" />}
      {d.mark && (
        <i
          className={`fresh-dot ${d.mark}`}
          role="img"
          aria-label={d.mark === "fresh" ? "just changed" : "changed earlier this session"}
          title={d.mark === "fresh" ? "Just changed" : "Changed earlier this session"}
        />
      )}
    </>
  );
}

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
  const cls = `k-${d.kind} st-${d.status}${d.dim ? " dim" : ""}${d.picked ? " picked" : ""}${d.dashed ? " dashed" : ""}${d.verdict === "reject" ? " rej" : ""}${d.built ? ` b-${d.built}` : ""}`;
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
          <Marks d={{ ...d, seen: false }} />
          <span className="shell-line">{d.line}</span>
        </div>
        {badge}
      </div>
    );
  return (
    <div className={`box ${cls}`} title={[d.line, d.built && BUILT_SAY[d.built]].filter(Boolean).join(" · ") || undefined}>
      {handles}
      <span className="box-top">
        {d.canOpen && <ChevronRight size={14} aria-hidden="true" className="chev" />}
        <span className="box-name">{d.label}</span>
        <Marks d={d} />
        <Counts d={d} />
      </span>
      {(d.kind === "pkg" || d.kind === "cls") && <span className="box-line">{d.line}</span>}
      {(d.kind === "pkg" || d.kind === "cls") && <Bar d={d} />}
      {badge}
    </div>
  );
}

type RouteData = { path: string; color: string; text?: string; at?: Pt };

/** An arrow along a path worked out by the layout. */
function RouteEdge({ id, data, style, markerEnd, interactionWidth }: EdgeProps<Edge<RouteData>>) {
  const { path, color, text, at } = data!;
  return (
    <BaseEdge
      id={id}
      path={path}
      style={style}
      markerEnd={markerEnd}
      interactionWidth={interactionWidth}
      label={text}
      labelX={at?.x}
      labelY={at?.y}
      labelShowBg
      labelBgStyle={{ stroke: color }}
      labelBgPadding={[7, 4]}
      labelBgBorderRadius={9}
    />
  );
}

const nodeTypes = { box: BoxNode };
const edgeTypes = { route: RouteEdge };

/** Straight runs joined by rounded corners. */
function rounded(pts: Pt[], r = 12) {
  let d = `M${pts[0].x},${pts[0].y}`;
  for (let i = 1; i < pts.length - 1; i++) {
    const [a, b, c] = [pts[i - 1], pts[i], pts[i + 1]];
    const k = Math.min(r, Math.hypot(b.x - a.x, b.y - a.y) / 2, Math.hypot(c.x - b.x, c.y - b.y) / 2);
    const u = (p: Pt) => {
      const l = Math.hypot(p.x - b.x, p.y - b.y) || 1;
      return { x: b.x + ((p.x - b.x) / l) * k, y: b.y + ((p.y - b.y) / l) * k };
    };
    const [p, q] = [u(a), u(c)];
    d += ` L${p.x},${p.y} Q${b.x},${b.y} ${q.x},${q.y}`;
  }
  const end = pts[pts.length - 1];
  return `${d} L${end.x},${end.y}`;
}

type Rect = { x: number; y: number; w: number; h: number };

/** An arrow between two boxes of one list: out of the right side and back in, clear of the boxes between. */
function bend(a: Rect, b: Rect) {
  const [sx, sy, tx, ty] = [a.x + a.w, a.y + a.h / 2, b.x + b.w, b.y + b.h / 2];
  const x = Math.max(sx, tx) + 16 + Math.min(Math.abs(ty - sy) * 0.04, 16);
  return `M${sx},${sy} C${x},${sy} ${x},${ty} ${tx},${ty}`;
}

/** The smallest zoom at which a function name can still be read. */
const READ = 0.8;
/** The smallest zoom of the whole picture: a bigger picture is read by panning, not by shrinking it until nothing can be read. */
const WHOLE = 0.55;
/** Room kept free around what is brought into view: buttons at the top, the key at the bottom. */
const INSET = { top: 56, right: 72, bottom: 96, left: 28 };

interface Props {
  data: Data;
  layout: Placed;
  /** the boxes open in `layout` */
  open: Set<string>;
  mode: Mode;
  /** ids of boxes to keep lit; null lights everything */
  focus: Set<string> | null;
  picked: string | null;
  /** the box the view is about, kept in sight when everything lit does not fit */
  primary: string | null;
  /** the view is a path: when it does not fit, start with `primary` at the top-left and let the reader follow it */
  trail: boolean;
  /** arrows between boxes of one module are drawn only when listed here */
  inside: Set<string>;
  badges: Map<string, Badge>;
  seen: Set<string>;
  flagged: Set<string>;
  /** the page shows a plan */
  plan: boolean;
  /** your answer to each planned box, by box id */
  verdicts: Map<string, Verdict>;
  /** your answer to each planned arrow, by arrow id; only when every link in it is answered */
  arrowVerdicts: Map<string, Verdict>;
  /** boxes just changed, or changed earlier in a live session */
  fresh: Map<string, Mark>;
  /** changes when the map should bring the lit boxes into view */
  fitKey: number;
  /** false while the layout is older than the open boxes */
  ready: boolean;
  onBox: (id: string) => void;
  onArrow: (id: string) => void;
  onNothing: () => void;
}

export function MapView({
  data,
  layout,
  open,
  mode,
  focus,
  picked,
  primary,
  trail,
  inside,
  badges,
  seen,
  flagged,
  plan,
  verdicts,
  arrowVerdicts,
  fresh,
  fitKey,
  ready,
  onBox,
  onArrow,
  onNothing,
}: Props) {
  const flow = useReactFlow();
  const store = useStoreApi();
  const first = useRef(true);
  const boxes = useMemo(() => absolute(layout.boxes), [layout]);

  const { nodes, lit, hidden } = useMemo(() => {
    const nodes: Node<BoxData>[] = [];
    const lit = new Set<string>();
    const hidden = new Set<string>();
    const add = (n: VNode, parent?: string): boolean => {
      const b = layout.boxes[n.id];
      if (!b) return false;
      let d: Omit<BoxData, "dim" | "picked" | "seen" | "flagged" | "badge" | "kind" | "label" | "open" | "verdict" | "mark">;
      let gone: boolean;
      if (n.kind === "pkg") {
        const ids = Object.keys(data.mods).filter((k) => data.mods[k].group === n.label);
        const mods = ids.map((k) => data.mods[k]);
        const t = tally(mods);
        const all = (s: Status) => mods.every((m) => m.status === s);
        const calm = plan && (mode === "before" || mode === "built");
        const status: Status = calm ? "other" : all("new") ? "new" : all("gone") ? "gone" : "other";
        d = {
          status,
          mini: calm ? "other" : pkgStatus(mods),
          canOpen: true,
          line: [
            mode === "built" ? builtLine(mods) : plan && mode === "before" ? `${mods.length} module${mods.length === 1 ? "" : "s"}` : pkgLine(data, ids),
            // a package of hundreds of modules draws the most edited ones only
            n.open && drawnIn(data, open, n.label).drawn < ids.length ? `${drawnIn(data, open, n.label).drawn} of ${ids.length} drawn` : "",
          ]
            .filter(Boolean)
            .join(" · "),
          dashed: plan && status === "new" && mode !== "before",
          built: mode === "built" ? drawnAll(mods) : undefined,
          ...t,
        };
        gone = mods.every((m) => modHidden(mode, m.status));
      } else if (n.kind === "cls") {
        const { mod, cls } = parseCls(n.id);
        const fns = classesOf(data, mod).get(cls)!;
        const all = (k: string) => fns.every((f) => f.kind === k);
        d = {
          status: all("new") ? "new" : all("gone") ? "gone" : "other",
          mini: clsStatus(fns),
          canOpen: true,
          line: `${fns.length} method${fns.length === 1 ? "" : "s"}`,
          dashed: false,
          ...fnTally(fns),
        };
        gone = fns.every((f) => fnHidden(mode, f.kind)) || modHidden(mode, data.mods[mod].status);
      } else if (n.kind === "mod") {
        const m = data.mods[n.id];
        const t = tally([m]);
        const fns = fnsOf(data, n.id).length;
        // Today shows the code as it is: a plan colours nothing there
        const status: Status = quiet(m) || (plan && (mode === "before" || mode === "built")) ? "other" : m.status;
        const line =
          m.planned && m.why
            ? m.why
            : m.status === "other"
              ? "not edited"
              : m.status === "new"
                ? "new module"
                : m.status === "gone"
                  ? "deleted module"
                  : quiet(m)
                    ? "only comments changed"
                    : "changed module";
        d = { status, mini: status, canOpen: fns > 0, line, dashed: plan && !!m.planned && (mode === "now" || mode === "change"), built: mode === "built" ? drawn(m) : undefined, ...t };
        gone = modHidden(mode, m.status);
      } else {
        const { mod, fn } = parseFn(n.id);
        const f = fnsOf(data, mod).find((x) => x.name === fn)!;
        const m = data.mods[mod];
        const real = m.fns.find((x) => x.name === fn);
        const status: Status = f.kind === "same" || f.docs || (plan && (mode === "before" || mode === "built")) ? "other" : f.kind === "new" ? "new" : f.kind === "gone" ? "gone" : "changed";
        d = {
          status,
          mini: status,
          canOpen: false,
          line: f.docs ? "only comments changed" : f.kind === "same" ? "not edited" : "",
          dashed: plan && !!m.planned && !real?.unplanned && (mode === "now" || mode === "change"),
          built: mode === "built" && real ? drawn(real) : undefined,
          added: 0,
          removed: 0,
          changed: 0,
        };
        gone = fnHidden(mode, f.kind) || modHidden(mode, data.mods[mod].status);
      }
      const at = nodes.length;
      nodes.push({
        id: n.id,
        type: "box",
        position: { x: b.x, y: b.y },
        parentId: parent,
        width: b.w,
        height: b.h,
        hidden: gone,
        ariaLabel: `${{ pkg: "Package", mod: "Module", cls: "Class", fn: "Function" }[n.kind]} ${n.label}, ${WORD[d.status]}${d.line ? `. ${d.line}` : ""}`,
        draggable: false,
        zIndex: { pkg: 0, mod: 1, cls: 2, fn: 3 }[n.kind],
        data: {
          ...d,
          kind: n.kind,
          label: n.label,
          open: n.open,
          dim: false,
          picked: picked === n.id,
          seen: seen.has(n.id),
          flagged: flagged.has(n.id),
          badge: badges.get(n.id),
          verdict: verdicts.get(n.id),
          mark: fresh.get(n.id),
        },
      });
      // a box is lit when it, or anything inside it, is in focus
      let on = !focus || focus.has(n.id);
      for (const c of n.children) on = add(c, n.id) || on;
      nodes[at].data.dim = !on;
      if (gone) hidden.add(n.id);
      else if (on) lit.add(n.id);
      return on;
    };
    tree(data, open).forEach((n) => add(n));
    return { nodes, lit, hidden };
  }, [data, layout, open, mode, focus, picked, badges, seen, flagged, plan, verdicts, fresh]);

  const edges = useMemo<Edge[]>(() => {
    return arrows(data, open, mode)
      .filter((a) => (a.inner ? inside.has(a.id) && boxes[a.s] && boxes[a.t] : layout.routes[a.id]))
      .map((a) => {
        const kind = a.added && a.gone ? "mixed" : a.added ? "now" : a.gone ? "before" : "both";
        const built =
          mode === "built"
            ? a.extra && !a.yes && !a.no
              ? "extra"
              : a.no && !a.yes && !a.extra
                ? "no"
                : a.yes && !a.no && !a.extra
                  ? "yes"
                  : a.yes || a.no || a.extra
                    ? "mixed"
                    : undefined
            : undefined;
        const color = built
          ? { extra: "var(--blue)", no: "var(--ink)", yes: "var(--green)", mixed: "var(--amber-line)" }[built]
          : { mixed: "var(--amber-line)", now: "var(--green)", before: "var(--red)", both: "var(--edge)" }[kind];
        const verdict = arrowVerdicts.get(a.id);
        const dashed = built ? built === "no" : plan ? a.planned > 0 && mode !== "before" && kind !== "both" : kind === "before" && mode === "change";
        const on = !focus || (focus.has(a.s) && focus.has(a.t)) || (lit.has(a.s) && lit.has(a.t));
        const route = layout.routes[a.id];
        const words = plan ? (verdict ? GLYPH[verdict] : "") : mode === "change" ? arrowWords(a) : "";
        return {
          id: a.id,
          ariaLabel: `Arrow: ${boxName(data, a.s)} ${a.refs > 0 && a.refs === a.calls.length ? "refers to" : "calls"} ${boxName(data, a.t)}`,
          type: "route",
          source: a.s,
          target: a.t,
          zIndex: 5,
          interactionWidth: 22,
          data: { path: a.inner ? bend(boxes[a.s], boxes[a.t]) : rounded(route.points), color, text: words || undefined, at: route?.label },
          className: `arrow a-${kind}${on ? "" : " dim"}${picked === a.id ? " picked" : ""}${verdict === "reject" ? " rej" : ""}`,
          style: {
            stroke: color,
            strokeWidth: picked === a.id ? 4 : kind === "both" ? 1.3 : 2.2,
            strokeDasharray: a.refs > 0 && a.refs === a.calls.length ? "10 3 2 3" : dashed ? "6 5" : a.guessed === a.calls.length ? "1.5 5" : undefined,
            strokeLinecap: a.guessed === a.calls.length ? "round" : undefined,
          },
          markerEnd: { type: MarkerType.ArrowClosed, color, width: 16, height: 16 },
        };
      });
  }, [data, layout, boxes, open, mode, focus, picked, lit, inside, plan, arrowVerdicts]);

  // Bring what is lit into view, but only when asked: a click on the map must not move it.
  // The picture is as large as the area allows. Lit boxes that cannot fit at a readable size
  // give way to the box the view is about, and that gives way to its top-left corner.
  useEffect(() => {
    if (!ready) return;
    const t = setTimeout(() => {
      const { width: W, height: H } = store.getState();
      if (!W || !H) return;
      const room = { w: W - INSET.left - INSET.right, h: H - INSET.top - INSET.bottom };
      const around = (ids: string[]): Rect | null => {
        const rs = ids.filter((id) => boxes[id] && !hidden.has(id)).map((id) => boxes[id]);
        if (!rs.length) return null;
        const [x, y] = [Math.min(...rs.map((r) => r.x)), Math.min(...rs.map((r) => r.y))];
        return { x, y, w: Math.max(...rs.map((r) => r.x + r.w)) - x, h: Math.max(...rs.map((r) => r.y + r.h)) - y };
      };
      const zoomFor = (r: Rect, most: number) => Math.min(most, room.w / r.w, room.h / r.h);
      let r = around(focus ? [...focus] : Object.keys(boxes).filter((id) => !layout.boxes[id].parent));
      if (!r) return;
      const most = focus ? 1.15 : 1.25;
      let zoom = zoomFor(r, most);
      let corner = false;
      if (!focus && zoom < WHOLE) [zoom, corner] = [WHOLE, true];
      if (focus && zoom < READ) {
        r = (primary && around([primary])) || r;
        zoom = zoomFor(r, most);
        if (zoom < READ || trail) [zoom, corner] = [READ, true];
      }
      const x = INSET.left - r.x * zoom + (corner ? 24 : (room.w - r.w * zoom) / 2);
      const y = INSET.top - r.y * zoom + (corner ? 24 : (room.h - r.h * zoom) / 2);
      flow.setViewport({ x, y, zoom }, { duration: first.current || matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 350 });
      first.current = false;
    }, 60);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fitKey, layout, ready]);

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      edgeTypes={edgeTypes}
      minZoom={0.1}
      maxZoom={2.5}
      nodesDraggable={false}
      aria-label="Map of the change"
      nodesConnectable={false}
      elementsSelectable={false}
      proOptions={{ hideAttribution: true }}
      onNodeClick={(_, n) => onBox(n.id)}
      onKeyDown={(e) => {
        // Tab reaches every box and arrow; Enter or Space on one does what a click does
        const el = e.target instanceof Element ? e.target.closest<HTMLElement>(".react-flow__node, .react-flow__edge") : null;
        if (!el || (e.key !== "Enter" && e.key !== " ")) return;
        e.preventDefault();
        if (el.classList.contains("react-flow__node")) onBox(el.dataset.id!);
        else onArrow(el.dataset.id!);
      }}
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
