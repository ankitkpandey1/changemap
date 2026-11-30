import { createContext, useContext, useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import {
  Background,
  BaseEdge,
  ControlButton,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  useReactFlow,
  useReactFlowStoreApi,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import { Bot, Check, ChevronDown, ChevronRight, CircleCheck, CircleHelp, CirclePlus, CircleX, Eye, Flag, Undo2, Variable } from "lucide-react";
import { absolute, arrowWords, BEND, elbow, HEAD, type Placed, type Pt } from "./layout";
import { n as count } from "./common";
import { BY_PART, LOOSE } from "./lens";
import { builtWords, flowBoxOf, partOfBox } from "./parts";
import { partDone } from "./nav";
import { arrows, boxName, classesOf, clsStatus, drawnIn, fnHidden, fnsOf, fnTally, modHidden, parseCls, parseFn, pkgLine, pkgStatus, quiet, tally, things, tree, valueOf, type VNode } from "./model";
import type { Mark } from "./watch";
import { WORD, type Data, type Mod, type Mode, type Status, type Verdict } from "./types";

/** What a box or arrow says about the plan against what was built. */
type Drawn = "yes" | "no" | "extra" | "mixed";

const GLYPH: Record<Verdict, string> = { accept: "\u2713", reject: "\u2715", ask: "?", more: "+" };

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

/** What a part says about itself on the picture by part. */
type PartCard = {
  n: number;
  done: boolean;
  agent: boolean;
  planned: boolean;
  skim: boolean;
  loose: boolean;
  small: boolean;
  count: string;
  lines: [number, number] | null;
  more: string;
  built?: string;
};

type BoxData = {
  kind: "part" | "pkg" | "mod" | "cls" | "fn";
  /** a function box in a part names its module; a variable box says its value */
  sub?: string;
  /** a variable, not a function */
  isVar?: boolean;
  part?: PartCard;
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
  /** the picked box calls this one: where the flow goes next */
  next?: boolean;
  /** the next step of the flow being walked: it says so */
  nextStep?: boolean;
  /** a step of an open part: how many other parts call it, how many it calls, and whether those calls are all new or all removed */
  outside?: { from: number; to: number; tone: "now" | "before" | "" };
  /** a part's card, while a step is picked: this part calls the step, or the step calls into it */
  link?: "calls" | "called";
  seen: boolean;
  flagged: boolean;
  badge?: Badge;
  /** drawn dashed: the plan makes a claim about it */
  dashed: boolean;
  verdict?: Verdict;
  mark?: Mark;
  built?: Drawn;
};

const SAY: Record<Verdict, [typeof CircleCheck, string]> = {
  accept: [CircleCheck, "you said OK"],
  reject: [CircleX, "you said it is not needed"],
  ask: [CircleHelp, "you asked a question"],
  more: [CirclePlus, "you asked for more detail"],
};
const MARK_SAY: Record<Mark, string> = {
  fresh: "Just changed",
  earlier: "Changed earlier this session",
  new: "New since you last sent your answers",
  changed: "Changed since you last sent your answers",
};
const BUILT_SAY: Record<Drawn, string> = { yes: "built", no: "not found in the code", extra: "built, not in the plan", mixed: "" };

/** The small marks on a box: your answer to the plan, "looked at", flagged, and just changed. */
function Marks({ d }: { d: BoxData }) {
  const [Icon, word] = d.verdict ? SAY[d.verdict] : [null, ""];
  return (
    <>
      {Icon && <Icon size={14} className={`ans ans-${d.verdict}`} aria-label={word} />}
      {d.seen && !d.verdict && <Eye size={12} aria-label="looked at" className="seen" />}
      {d.flagged && <Flag size={13} className="flagged" aria-label="flagged" />}
      {d.mark && <i className={`fresh-dot ${d.mark}`} role="img" aria-label={MARK_SAY[d.mark]} title={MARK_SAY[d.mark]} />}
    </>
  );
}

/** A part's place in the order the change is read in; a tick when every change of it was opened. */
function PartNo({ c }: { c: PartCard }) {
  if (!c.n && !c.done) return null;
  return c.done ? (
    <span
      className="part-n done"
      role="img"
      aria-label={c.n ? `Part ${c.n}, gone through` : "Gone through"}
      title={c.n ? `Part ${c.n}: you opened every change of it` : "You opened every change here"}
    >
      <Check size={12} strokeWidth={3} aria-hidden="true" />
    </span>
  ) : (
    <span className="part-n" title={`Part ${c.n} in reading order`}>
      {c.n.toLocaleString()}
    </span>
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

/** True when a part card's count row is too long for one row: functions, variables, lines and the three counts. */
function longFoot(d: BoxData): boolean {
  const c = d.part;
  if (!c || c.built || !c.lines || !c.count.includes(",")) return false;
  const words = `${c.count} · +${c.lines[0].toLocaleString()} −${c.lines[1].toLocaleString()}`.length;
  const counts = [d.added, d.removed, d.changed].filter((n) => n > 0);
  const digits = counts.reduce((sum, n) => sum + String(n).length + 1, 0) + Math.max(0, counts.length - 1);
  // about 6.4px a letter of the words, 7.8px a letter of the counts, 8px between them, in a card 290px wide
  return words * 6.4 + digits * 7.8 + 8 > 268;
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

/** A box is moved by dragging it; an open box by its title row. The map hands this down to every box. */
const Drag = createContext<{ move: (id: string, dx: number, dy: number) => void; size: (id: string, dx: number, dy: number) => void; end: () => void } | null>(null);
/** The pointer travels this far before a press is a drag and not a click. */
const DRAG_AFTER = 5;

function useDrag(id: string, what: "move" | "size" = "move") {
  const ctx = useContext(Drag);
  const flow = useReactFlow();
  return (e: ReactPointerEvent) => {
    if (!ctx || e.button !== 0) return;
    const [x0, y0] = [e.clientX, e.clientY];
    let on = false;
    const move = (ev: PointerEvent) => {
      if (!on && Math.hypot(ev.clientX - x0, ev.clientY - y0) < DRAG_AFTER) return;
      // no text is selected while a box is dragged
      if (!on) document.body.classList.add("dragging-box");
      on = true;
      const zoom = flow.getZoom() || 1;
      ctx[what](id, (ev.clientX - x0) / zoom, (ev.clientY - y0) / zoom);
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
      document.body.classList.remove("dragging-box");
      if (on) ctx.end();
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
  };
}

function BoxNode({ id, data: d }: NodeProps<Node<BoxData>>) {
  const grab = useDrag(id);
  const stretch = useDrag(id, "size");
  // the corner that makes a box larger or smaller: a long name is read in full in a wider box
  const grip = (
    <span
      className="box-grip nopan nodrag"
      title="Drag to make this box larger or smaller"
      aria-hidden="true"
      onPointerDown={(e) => {
        e.stopPropagation();
        stretch(e);
      }}
      onClick={(e) => e.stopPropagation()}
    />
  );
  const cls = `k-${d.kind} st-${d.status}${d.dim ? " dim" : ""}${d.picked ? " picked" : ""}${d.next ? " next" : ""}${d.dashed ? " dashed" : ""}${d.verdict === "reject" ? " rej" : ""}${d.built ? ` b-${d.built}` : ""}`;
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
        <div className="shell-head nopan" title="Click to close. Drag to move." onPointerDown={grab}>
          <ChevronDown size={15} aria-hidden="true" />
          <span className="box-name">{d.label}</span>
          <Counts d={d} />
          <Marks d={{ ...d, seen: false }} />
          <span className="shell-line">{d.line}</span>
        </div>
        {badge}
        {grip}
      </div>
    );
  if (d.kind === "part" && d.part!.small) {
    const c = d.part!;
    return (
      <div className={`box nopan ${cls} small`} title={d.label} onPointerDown={grab}>
        {handles}
        <span className="box-top">
          <PartNo c={c} />
          <span className="box-name part-name">{d.label}</span>
        </span>
        <span className="part-foot">
          <span className="mut">
            <span className="nb">{c.count}</span>
            <wbr />
            {c.lines ? <span className="nb">{` · +${c.lines[0].toLocaleString()} −${c.lines[1].toLocaleString()}`}</span> : ""}
          </span>
          <Counts d={d} />
        </span>
        {grip}
      </div>
    );
  }
  if (d.kind === "part") {
    const c = d.part!;
    return (
      <div className={`box nopan ${cls}${c.skim ? " skim" : ""}${longFoot(d) ? " long-foot" : ""}`} title={d.label} onPointerDown={grab}>
        {handles}
        <span className="box-top">
          <PartNo c={c} />
          <span className="box-name part-name">{d.label}</span>
          <Marks d={{ ...d, seen: false }} />
        </span>
        <span className="box-line">
          {c.agent && !c.planned && (
            <span className="by-agent">
              <Bot size={11} aria-hidden="true" /> {c.built ? "from the plan" : "agent, not checked"}
            </span>
          )}
          {c.skim && " · safe to skim · "}
          {d.line}
        </span>
        <span className="part-foot">
          <span className="mut">
            {c.built ?? <span className="nb">{c.count}</span>}
            <wbr />
            {c.lines && (!c.built || c.lines[0] || c.lines[1]) ? (
              <span className="nb">{` · +${c.lines[0].toLocaleString()} −${c.lines[1].toLocaleString()}${c.count.includes(",") ? "" : " lines"}`}</span>
            ) : (
              ""
            )}
          </span>
          {!c.built && <Counts d={d} />}
        </span>
        {!c.built && <Bar d={d} />}
        {c.more && <span className="mut small">{c.more}</span>}
        {badge}
        {d.link && <span className="next-tag link-tag">{d.link === "calls" ? "calls this step" : "this step calls it"}</span>}
        {grip}
      </div>
    );
  }
  return (
    <div
      className={`box nopan ${cls}${d.isVar ? " is-var" : ""}`}
      title={[d.isVar ? `Variable ${d.label}` : d.label, d.isVar && d.sub, d.line, d.built && BUILT_SAY[d.built]].filter(Boolean).join(" · ") || undefined}
      onPointerDown={grab}
    >
      {handles}
      <span className="box-top">
        {d.canOpen && <ChevronRight size={14} aria-hidden="true" className="chev" />}
        {d.isVar && <Variable size={13} aria-hidden="true" className="var-mark" />}
        <span className="box-name">{d.label}</span>
        <Marks d={d} />
        <Counts d={d} />
      </span>
      {(d.sub || d.outside) && (
        <span className="box-line with-out">
          <span className="box-sub">{d.sub}</span>
          {d.outside && (
            <span
              className={`outside o-${d.outside.tone}`}
              title={[
                d.outside.from && `Called from ${count(d.outside.from, "other part")}`,
                d.outside.to && `Calls into ${count(d.outside.to, "other part")}`,
                "No line is drawn for these. Click the step: the calls are listed in the panel, and the parts are marked on the map.",
              ]
                .filter(Boolean)
                .join(". ")}
            >
              {d.outside.from > 0 && `← ${count(d.outside.from, "part")}`}
              {d.outside.from > 0 && d.outside.to > 0 && " · "}
              {d.outside.to > 0 && `→ ${count(d.outside.to, "part")}`}
            </span>
          )}
        </span>
      )}
      {(d.kind === "pkg" || d.kind === "cls") && <span className="box-line">{d.line}</span>}
      {(d.kind === "pkg" || d.kind === "cls") && <Bar d={d} />}
      {badge}
      {d.nextStep && <span className="next-tag">next</span>}
      {grip}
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

/** The box at the top of the picture that holds this one: a part, or the box itself when it is one. */
function topOf(l: Placed, id: string) {
  let cur = id;
  for (let b = l.boxes[cur]; b?.parent; b = l.boxes[cur]) cur = b.parent;
  return cur;
}

/** Words above the smaller parts and above each folder of them. */
function HeadingNode({ data }: NodeProps<Node<{ text: string; level: 1 | 2 }>>) {
  return data.level === 1 ? <h2 className="more-head">{data.text}</h2> : <h3 className="more-folder">{data.text}</h3>;
}

const nodeTypes = { box: BoxNode, heading: HeadingNode };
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

/**
 * An arrow between two boxes of a list that stands in columns, kept in the gaps between the boxes: out of the
 * caller into the gap beside it, along the gap above or below the row it goes to, and in from the gap beside that box.
 */
function throughGaps(a: Rect, b: Rect): Pt[] {
  const [sy, ty] = [a.y + a.h / 2, b.y + b.h / 2];
  const left = b.x < a.x;
  const [sx, tx] = left ? [a.x, b.x + b.w] : [a.x + a.w, b.x];
  const [x1, x2] = left ? [sx - 12, tx + 12] : [sx + 12, tx - 12];
  if (left ? x1 - x2 < 4 : x2 - x1 < 4) {
    const x = (x1 + x2) / 2;
    return [
      { x: sx, y: sy },
      { x, y: sy },
      { x, y: ty },
      { x: tx, y: ty },
    ];
  }
  const y = b.y > a.y ? b.y - 14 : b.y + b.h + 14;
  return [
    { x: sx, y: sy },
    { x: x1, y: sy },
    { x: x1, y },
    { x: x2, y },
    { x: x2, y: ty },
    { x: tx, y: ty },
  ];
}

/** How far apart the lanes are that arrows of one list run in, and how many fit beside it. */
const LANE = 9;
const LANES = Math.floor((BEND - 14) / LANE);

/**
 * An arrow between two boxes of one list, in a lane of its own at the right of the list: out of the caller, along
 * the lane, into the box it calls. A box that calls and is called uses two places on its side, so the lines do not meet.
 */
function bracket(a: Rect, b: Rect, lane: number): Pt[] {
  const down = b.y >= a.y;
  const [sy, ty] = [a.y + a.h / 2 + (down ? 6 : -6), b.y + b.h / 2 + (down ? -6 : 6)];
  const x = Math.max(a.x + a.w, b.x + b.w) + 12 + Math.min(lane, LANES - 1) * LANE;
  return [
    { x: a.x + a.w, y: sy },
    { x, y: sy },
    { x, y: ty },
    { x: b.x + b.w, y: ty },
  ];
}

/** The middle of the longest straight run of a line: where its words go. */
function middle(pts: Pt[]): Pt {
  let best = 0;
  for (let i = 1; i < pts.length - 1; i++) if (Math.hypot(pts[i + 1].x - pts[i].x, pts[i + 1].y - pts[i].y) > Math.hypot(pts[best + 1].x - pts[best].x, pts[best + 1].y - pts[best].y)) best = i;
  return { x: (pts[best].x + pts[best + 1].x) / 2, y: (pts[best].y + pts[best + 1].y) / 2 };
}

/** The line from a part to the part read after it: straight across in a row, and through the gap above the next row. */
function nextLine(a: Rect, b: Rect): Pt[] {
  if (b.y >= a.y + a.h + 16 && b.x < a.x + a.w) {
    const gy = b.y - Math.min(28, (b.y - a.y - a.h) / 2);
    const [sx, tx] = [a.x + a.w / 2, b.x + b.w / 2];
    return [
      { x: sx, y: a.y + a.h },
      { x: sx, y: gy },
      { x: tx, y: gy },
      { x: tx, y: b.y },
    ];
  }
  return elbow(a, b);
}

/** The size of an arrowhead for a line this thick. The head is drawn in units of the line, so a thick line gets a smaller number and the same head. */
const head = (width: number) => 16 * Math.min(1, 2.2 / width);
/** Where the reader left a box, and its size when they changed that too. */
type Kept = Pt & { w?: number; h?: number };
const NOT_MOVED = new Map<string, Kept>();
/** Boxes the reader dragged or resized, by layout: going back to a picture finds them as they were left. */
const movedIn = new WeakMap<Placed, Map<string, Kept>>();
/** The smallest a box can be made. */
const [MIN_W, MIN_H] = [120, 34];

/** The box nearest to `from` on the side an arrow key points to: boxes straight ahead win over boxes far to the side. */
function boxToward(from: HTMLElement, key: string): HTMLElement | null {
  const [dx, dy] = key === "ArrowLeft" ? [-1, 0] : key === "ArrowRight" ? [1, 0] : key === "ArrowUp" ? [0, -1] : [0, 1];
  const mid = (el: Element) => {
    const r = el.getBoundingClientRect();
    return [r.left + r.width / 2, r.top + r.height / 2];
  };
  const [x, y] = mid(from);
  let best: HTMLElement | null = null;
  let least = Infinity;
  from
    .closest(".react-flow")
    ?.querySelectorAll<HTMLElement>(".react-flow__node")
    .forEach((el) => {
      if (el === from || el.tabIndex < 0) return;
      const [mx, my] = mid(el);
      const ahead = (mx - x) * dx + (my - y) * dy;
      const aside = Math.abs((mx - x) * dy) + Math.abs((my - y) * dx);
      // a box that holds this one, or sits inside it, has its middle close by: it counts only when it is really on that side
      if (ahead < 8) return;
      const cost = ahead + 2.5 * aside;
      if (cost < least) [best, least] = [el, cost];
    });
  return best;
}

/** The smallest zoom at which a function name can still be read. */
const READ = 0.9;
/** The smallest zoom of the whole picture: a bigger picture is read by panning, not by shrinking it until nothing can be read (a name is 11 px here). */
const WHOLE = 0.8;
/** The boxes open and the arrows open; they are not moved or deleted, so the reader is not told they can be. */
const ARIA = {
  "node.a11yDescription.default": "Press Enter or Space to open this box.",
  "node.a11yDescription.keyboardDisabled": "",
  "node.a11yDescription.ariaLiveMessage": () => "",
  "edge.a11yDescription.default": "Press Enter or Space to open this arrow.",
};

/** By part the names are the picture, so it is never drawn smaller than they can be read; the minimap shows the rest. */
const PARTS_READ = 0.85;
/** Room kept free around what is brought into view: buttons at the top and on the right. */
const INSET = { top: 56, right: 72, bottom: 24, left: 28 };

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
  /** boxes next to the picked one in a flow, brought into view with it */
  near: string[];
  /** the box of the next step of the flow being walked */
  nextStep: string | null;
  /** pairs of function boxes the agent says call each other, which the script did not find */
  claims: [string, string][];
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
  near,
  nextStep,
  claims,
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
  const store = useReactFlowStoreApi();
  const first = useRef(true);
  const [moved, setMoved] = useState(() => movedIn.get(layout) ?? NOT_MOVED);
  const [movedFor, setMovedFor] = useState(layout);
  if (movedFor !== layout) {
    setMovedFor(layout);
    setMoved(movedIn.get(layout) ?? NOT_MOVED);
  }
  const [dragging, setDragging] = useState(false);
  const dragFrom = useRef<{ id: string; at: Kept; how: "move" | "size" } | null>(null);
  const dragged = useRef(false);
  const drag = useMemo(
    () => ({
      move: (id: string, dx: number, dy: number) => {
        const b = layout.boxes[id];
        if (!b) return;
        if (dragFrom.current?.id !== id || dragFrom.current.how !== "move") {
          dragFrom.current = { id, at: movedIn.get(layout)?.get(id) ?? { x: b.x, y: b.y }, how: "move" };
          setDragging(true);
        }
        const kept = dragFrom.current.at;
        const [w, h] = [kept.w ?? b.w, kept.h ?? b.h];
        let [x, y] = [dragFrom.current.at.x + dx, dragFrom.current.at.y + dy];
        // a box inside an open one stays inside it
        const par = b.parent ? layout.boxes[b.parent] : null;
        if (par) [x, y] = [Math.max(6, Math.min(x, par.w - w - 6)), Math.max(HEAD + 2, Math.min(y, par.h - h - 6))];
        const next = new Map(movedIn.get(layout) ?? NOT_MOVED).set(id, { ...kept, x, y });
        movedIn.set(layout, next);
        setMoved(next);
      },
      size: (id: string, dx: number, dy: number) => {
        const b = layout.boxes[id];
        if (!b) return;
        if (dragFrom.current?.id !== id || dragFrom.current.how !== "size") {
          dragFrom.current = { id, at: movedIn.get(layout)?.get(id) ?? { x: b.x, y: b.y }, how: "size" };
          setDragging(true);
        }
        const kept = dragFrom.current.at;
        let [w, h] = [Math.max(MIN_W, (kept.w ?? b.w) + dx), Math.max(MIN_H, (kept.h ?? b.h) + dy)];
        // a box inside an open one stays inside it
        const par = b.parent ? layout.boxes[b.parent] : null;
        if (par) [w, h] = [Math.min(w, Math.max(MIN_W, par.w - kept.x - 6)), Math.min(h, Math.max(MIN_H, par.h - kept.y - 6))];
        const next = new Map(movedIn.get(layout) ?? NOT_MOVED).set(id, { x: kept.x, y: kept.y, w, h });
        movedIn.set(layout, next);
        setMoved(next);
      },
      end: () => {
        dragFrom.current = null;
        setDragging(false);
        // the click that ends a drag is not a click on the box
        dragged.current = true;
        setTimeout(() => (dragged.current = false), 0);
      },
    }),
    [layout],
  );
  const base = useMemo(() => absolute(layout.boxes), [layout]);
  const boxes = useMemo(() => {
    if (!moved.size) return base;
    const at = { ...layout.boxes };
    for (const [id, p] of moved) if (at[id]) at[id] = { ...at[id], x: p.x, y: p.y, w: p.w ?? at[id].w, h: p.h ?? at[id].h };
    return absolute(at);
  }, [layout, base, moved]);
  // an arrow that only says "this was already there" is drawn for the box under the pointer, so a big picture stays readable;
  // a use of a changed variable is drawn always: the function that reads the value is what the change reaches
  const [hover, setHover] = useState<string | null>(null);
  const partsLens = open.has(BY_PART);
  const calm = !plan && !partsLens;
  // the box the pointer is on, or the picked one: its arrows and neighbours are lit and the rest recedes
  const hot = hover ?? picked ?? null;
  const hotTop = hot && layout.boxes[hot] ? topOf(layout, hot) : null;
  const hotBox = partsLens && hot && layout.open.has(hot) ? null : hot;

  // by part, a line between two parts is drawn at rest only when it is among the strongest; the rest come with the box
  const rest = useMemo(() => new Set([...(layout.rest ?? [])].filter((id) => !id.startsWith(LOOSE) && !id.includes(`>${LOOSE}`))), [layout]);
  const neighbours = useMemo(() => {
    const out = new Set<string>();
    if (!partsLens || !hotTop) return out;
    for (const a of arrows(data, open, mode)) {
      const [x, y] = [topOf(layout, a.s), topOf(layout, a.t)];
      if (x === hotTop) out.add(y);
      if (y === hotTop) out.add(x);
    }
    return out;
  }, [data, open, mode, layout, partsLens, hotTop]);
  // when a function is picked: the boxes it calls (where the flow goes next) and the ones that call it
  const around = useMemo(() => {
    const next = new Set<string>();
    const from = new Set<string>();
    if (!picked || !picked.startsWith("f:")) return { next, from };
    for (const a of arrows(data, open, mode)) {
      if (a.s === picked && a.t !== picked) next.add(a.t);
      if (a.t === picked && a.s !== picked) from.add(a.s);
    }
    return { next, from };
  }, [data, open, mode, picked]);

  // by part, a step says how many other parts call it and how many it calls: no line has to cross the map to say so
  const outside = useMemo(() => {
    const out = new Map<string, { from: Set<string>; to: Set<string>; tones: Set<string> }>();
    if (!partsLens) return out;
    const at = (id: string) => out.get(id) ?? out.set(id, { from: new Set(), to: new Set(), tones: new Set() }).get(id)!;
    for (const a of arrows(data, open, mode)) {
      if (!layout.boxes[a.s] || !layout.boxes[a.t]) continue;
      const [x, y] = [topOf(layout, a.s), topOf(layout, a.t)];
      if (x === y) continue;
      const tone = a.added && a.gone ? "" : a.added ? "now" : a.gone ? "before" : "";
      if (a.t !== y) {
        at(a.t).from.add(x);
        at(a.t).tones.add(tone);
      }
      if (a.s !== x) {
        at(a.s).to.add(y);
        at(a.s).tones.add(tone);
      }
    }
    return out;
  }, [data, open, mode, layout, partsLens]);

  const headings = useMemo(
    () =>
      (layout.headings ?? []).map((h, i): Node<{ text: string; level: 1 | 2 }> => ({
        id: `more:${i}`,
        type: "heading",
        position: { x: h.x, y: h.y },
        width: h.w,
        height: h.level === 1 ? 34 : 24,
        data: { text: h.text, level: h.level },
        draggable: false,
        selectable: false,
        focusable: false,
        zIndex: 0,
      })),
    [layout],
  );
  const { nodes, lit, hidden, counts } = useMemo(() => {
    // Before and Now show a variable's value on that side, where What changed shows "0.2 → 0.25"
    const sideValue = (id: string, sub: string | undefined, isVar: boolean) => {
      if (!isVar || !sub || (mode !== "before" && mode !== "now") || !id.startsWith("f:")) return sub;
      const { mod, fn } = parseFn(id);
      const f = data.mods[mod]?.fns.find((x) => x.var && x.name === fn);
      const both = f && valueOf(f);
      return f && both && sub.endsWith(both) ? sub.slice(0, sub.length - both.length) + valueOf(f, mode) : sub;
    };
    const nodes: Node<BoxData>[] = [];
    const lit = new Set<string>();
    const hidden = new Set<string>();
    const add = (n: VNode, parent?: string, within = false): boolean => {
      const b = layout.boxes[n.id];
      if (!b) return false;
      let d: Omit<BoxData, "dim" | "picked" | "seen" | "flagged" | "badge" | "kind" | "label" | "open" | "verdict" | "mark" | "sub">;
      let gone: boolean;
      if (n.kind === "part") {
        const p = partOfBox(data, open, n.id)!;
        const real = p.fns.filter((f) => f.index >= 0 && !f.docs);
        const all = (k: string) => real.length > 0 && real.every((f) => f.kind === k);
        const judged = mode === "built" && !!p.built;
        const status: Status = judged ? "other" : all("new") ? "new" : all("gone") ? "gone" : "changed";
        // a flow drawn as a list of its own that has no step on the side shown says so on its card
        const none = !n.open && flowBoxOf(data, open)?.id === n.id;
        d = {
          status: none ? "other" : status,
          mini: none ? "other" : status,
          canOpen: !none,
          line: none ? (mode === "before" ? "Did not exist before the change." : "Does not run after the change.") : p.starts,
          dashed: plan && !data.built && mode !== "before",
          added: p.added,
          removed: p.removed,
          changed: p.changed,
          part: {
            n: p.n,
            // a plan is answered, not ticked: there the answers say what is left
            done: !(plan && !data.built) && partDone(p, seen),
            agent: p.by === "agent",
            planned: plan && !data.built,
            skim: p.skim,
            loose: p.by === "loose",
            small: !!n.small && !n.open,
            // the box is narrow: with variables the two counts are set apart by a comma
            count: things(real.length - p.vars, p.vars).replace(" and ", ", "),
            lines: p.lines,
            more: p.fns.length > p.drawn.size ? `Draws ${p.drawn.size} of ${p.fns.length}; the panel lists all.` : "",
            built: judged ? builtWords(p.built!) : undefined,
          },
          // against the built code a part is drawn by what was found of it
          built:
            judged && p.built
              ? p.built.no && !p.built.yes && !p.built.extra
                ? "no"
                : p.built.extra && !p.built.yes && !p.built.no
                  ? "extra"
                  : p.built.no || p.built.extra
                    ? "mixed"
                    : p.built.yes
                      ? "yes"
                      : undefined
              : undefined,
        };
        gone = !none && p.fns.length > 0 && p.fns.every((f) => fnHidden(mode, f.kind));
      } else if (n.kind === "pkg") {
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
      // Today is the code as it is: no planned counts on a box, and a part says how much of it is there already
      if (plan && !data.built && mode === "before") {
        d = { ...d, added: 0, removed: 0, changed: 0 };
        if (n.kind === "part" && d.part) {
          const p = partOfBox(data, open, n.id)!;
          const real = p.fns.filter((f) => f.index >= 0 && !f.docs);
          const there = p.fns.filter((f) => f.kind !== "new").length;
          const planned = real.filter((f) => f.kind === "new").length;
          d = {
            ...d,
            status: "other",
            mini: "other",
            part: { ...d.part, built: `${there} function${there === 1 ? "" : "s"} of it ${there === 1 ? "is" : "are"} in the code today${planned ? `, ${planned} to add` : ""}` },
          };
        }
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
        ariaLabel: `${n.var ? "Variable" : { part: "Part", pkg: "Package", mod: "Module", cls: "Class", fn: "Function" }[n.kind]} ${n.label}, ${WORD[d.status]}${n.var && n.sub ? `. ${n.sub}` : ""}${d.line ? `. ${d.line}` : ""}`,
        draggable: false,
        zIndex: n.kind === "part" ? (n.open ? 0 : 30) : { pkg: 0, mod: 1, cls: 2, fn: 30 }[n.kind],
        data: {
          ...d,
          kind: n.kind,
          label: n.label,
          sub: sideValue(n.id, n.sub, !!n.var),
          isVar: !!n.var,
          open: n.open,
          dim: false,
          picked: picked === n.id,
          next: around.next.has(n.id),
          nextStep: nextStep === n.id,
          outside:
            n.kind === "fn" && outside.has(n.id)
              ? { from: outside.get(n.id)!.from.size, to: outside.get(n.id)!.to.size, tone: outside.get(n.id)!.tones.size === 1 ? ([...outside.get(n.id)!.tones][0] as "now" | "before" | "") : "" }
              : undefined,
          link: partsLens && n.kind === "part" && !n.open ? (around.from.has(n.id) ? "calls" : around.next.has(n.id) ? "called" : undefined) : undefined,
          seen: seen.has(n.id),
          flagged: flagged.has(n.id),
          badge: badges.get(n.id),
          verdict: verdicts.get(n.id),
          mark: fresh.get(n.id),
        },
      });
      // a box is lit when it, anything inside it, or the open box it is in, is in focus
      let on = !focus || focus.has(n.id) || within;
      for (const c of n.children) on = add(c, n.id, on && !!focus && (within || focus.has(n.id))) || on;
      nodes[at].data.dim =
        !on ||
        (n.kind === "fn" && (around.next.size > 0 || around.from.size > 0) && n.id !== picked && !around.next.has(n.id) && !around.from.has(n.id)) ||
        (partsLens && n.kind === "part" && !n.open && !!hotTop && n.id !== hotTop && !neighbours.has(n.id));
      if (gone) hidden.add(n.id);
      else if (on) lit.add(n.id);
      return on;
    };
    tree(data, open).forEach((n) => add(n));
    return { nodes, lit, hidden, counts: new Map(nodes.map((n) => [n.id, n.data.added + n.data.removed + n.data.changed])) };
  }, [data, layout, open, mode, focus, picked, badges, seen, flagged, plan, verdicts, fresh, around, partsLens, hotTop, neighbours, nextStep, outside]);
  // a box that was moved lies on top of the boxes it was dropped on; an open box keeps its place under what it holds
  const shown = useMemo(
    () => [
      ...(moved.size
        ? nodes.map((n) => {
            const p = moved.get(n.id);
            if (!p) return n;
            return {
              ...n,
              position: { x: p.x, y: p.y },
              width: p.w ?? n.width,
              height: p.h ?? n.height,
              // a box made larger shows its whole name, on as many lines as it has room for
              className: p.w !== undefined ? "sized" : undefined,
              ...(layout.open.has(n.id) ? {} : { zIndex: (n.zIndex ?? 0) + 2 }),
            };
          })
        : nodes),
      ...headings,
    ],
    [nodes, headings, moved, layout],
  );

  // The arrows leaving the picked box each get a port of their own on its right side, ordered by where the target is,
  // and a vertical run of their own, so no two share a segment and each can be followed by eye to its target.
  const wayRoutes = useMemo(() => {
    const out = new Map<string, { pts: Pt[]; label?: string; at?: Pt; stub?: boolean }>();
    const from = picked ? boxes[picked] : null;
    if (!from || !around.next.size) return out;
    const mine = arrows(data, open, mode)
      .filter((a) => a.s === picked && around.next.has(a.t) && boxes[a.t])
      .sort((a, b) => boxes[a.t].y + boxes[a.t].h / 2 - (boxes[b.t].y + boxes[b.t].h / 2));
    const gap = 14;
    // calls that leave this part get no line: the step says how many parts it calls, and those parts are marked
    const stays = mine.filter((a) => layout.boxes[a.t].parent === layout.boxes[picked!].parent);
    const ports = stays.map((_, i) => from.y + (from.h * (i + 1)) / (stays.length + 1));
    const sx = from.x + from.w;
    stays.forEach((a, i) => {
      const t = boxes[a.t];
      const ty = t.y + t.h / 2;
      const down = ty >= ports[i];
      // targets below the port: the lowest uses the column nearest the box; above: the highest
      const group = stays.filter((b, j) => (down ? boxes[b.t].y + boxes[b.t].h / 2 >= ports[j] : boxes[b.t].y + boxes[b.t].h / 2 < ports[j]));
      const rank = group.indexOf(a);
      const col = down ? group.length - 1 - rank : rank;
      const left = Math.min(...stays.map((b) => boxes[b.t].x));
      const mx = Math.min(sx + 18 + col * gap, left - 14);
      if (t.x >= sx + 24)
        out.set(a.id, {
          pts: [
            { x: sx, y: ports[i] },
            { x: mx, y: ports[i] },
            { x: mx, y: ty },
            { x: t.x, y: ty },
          ],
        });
    });
    return out;
  }, [data, open, mode, picked, boxes, around, layout]);

  const edges = useMemo<Edge[]>(() => {
    // an open part that is picked lights no arrow: its outline is read as it stands, and a step lights its own arrows
    const lit0 = (a: ReturnType<typeof arrows>[number]) => !!hotBox && (a.s === hotBox || a.t === hotBox);
    const between = (a: ReturnType<typeof arrows>[number]) => topOf(layout, a.s) !== topOf(layout, a.t);
    const drawn = (a: ReturnType<typeof arrows>[number]): boolean =>
      partsLens && between(a)
        ? // a line from a step to another part crosses the whole map: the step says the count and the parts are marked instead
          (lit0(a) && !hotBox!.startsWith("f:")) ||
          picked === a.id ||
          (rest.has(a.id) && !a.s.startsWith("f:") && !a.t.startsWith("f:") && topOf(layout, a.s) !== LOOSE && topOf(layout, a.t) !== LOOSE)
        : (!layout.plain.has(a.id) && (!calm || a.added > 0 || a.gone > 0 || a.uses > 0)) ||
          picked === a.id ||
          (a.s === picked && around.next.has(a.t)) ||
          [picked, hover].some((x) => x && (a.s === x || a.t === x)) ||
          (trail && !(partsLens && layout.plain.has(a.id)) && !!focus && focus.has(a.s) && focus.has(a.t));
    const claimed: Edge[] = claims
      .filter(([a, b]) => boxes[a] && boxes[b] && !hidden.has(a) && !hidden.has(b))
      .map(([a, b]): Edge => ({
        id: `claim:${a}>${b}`,
        ariaLabel: `Arrow: ${boxName(data, a)} calls ${boxName(data, b)}, as the agent says; the script did not find this call`,
        type: "route",
        source: a,
        target: b,
        zIndex: 5,
        interactionWidth: 22,
        data: {
          path:
            boxes[b].x > boxes[a].x + boxes[a].w
              ? `M${boxes[a].x + boxes[a].w},${boxes[a].y + boxes[a].h / 2} C${boxes[a].x + boxes[a].w + 60},${boxes[a].y + boxes[a].h / 2} ${boxes[b].x - 60},${boxes[b].y + boxes[b].h / 2} ${boxes[b].x},${boxes[b].y + boxes[b].h / 2}`
              : bend(boxes[a], boxes[b]),
          color: "var(--claim)",
          text: "agent says",
        },
        className: "arrow a-claimed",
        style: { stroke: "var(--claim)", strokeWidth: 2.4, strokeDasharray: "2 7", strokeLinecap: "round" },
        markerEnd: { type: MarkerType.ArrowClosed, color: "var(--claim)", width: 16, height: 16 },
      }));
    // By part: where no call joins a part and the part read after it, a faint dotted line says only "this one is next".
    const pk = (a: string, b: string) => (a < b ? `${a}>${b}` : `${b}>${a}`);
    const joined = new Set(
      partsLens && layout.path
        ? arrows(data, open, mode)
            .filter((a) => layout.routes[a.id] && rest.has(a.id) && boxes[a.s] && boxes[a.t])
            .map((a) => pk(topOf(layout, a.s), topOf(layout, a.t)))
        : [],
    );
    const order: Edge[] = (partsLens ? (layout.path ?? []) : [])
      .filter(([a, b]) => boxes[a] && boxes[b] && !joined.has(pk(a, b)))
      .map(([a, b]): Edge => ({
        id: `order:${a}>${b}`,
        ariaLabel: `${boxName(data, b)} is read after ${boxName(data, a)}. The code shows no call between them.`,
        type: "route",
        source: a,
        target: b,
        zIndex: 1,
        selectable: false,
        focusable: false,
        data: { path: rounded(nextLine(boxes[a], boxes[b]), 14), color: "var(--mut)" },
        className: "arrow a-order",
        style: { stroke: "var(--mut)", strokeWidth: 1.6, strokeDasharray: "1 7", strokeLinecap: "round" },
        markerEnd: { type: MarkerType.Arrow, color: "var(--mut)", width: 13, height: 13, strokeWidth: 1.4 },
      }));
    // A flow drawn as a list of its own: a step that was not edited stands under the step that runs it, joined by a
    // plain line. The data has no changed call between the two, so the line has no colour and no count.
    const tree: Edge[] = (layout.tree ?? [])
      .filter(([a, b]) => boxes[a] && boxes[b] && !hidden.has(a) && !hidden.has(b))
      .map(([a, b]): Edge => ({
        id: `tree:${a}>${b}`,
        ariaLabel: `${boxName(data, a)} runs ${boxName(data, b)}. This call was not changed.`,
        type: "route",
        source: a,
        target: b,
        zIndex: 1,
        selectable: false,
        focusable: false,
        data: {
          path: rounded(
            [
              { x: boxes[a].x + 11, y: boxes[a].y + boxes[a].h },
              { x: boxes[a].x + 11, y: boxes[b].y + boxes[b].h / 2 },
              { x: boxes[b].x, y: boxes[b].y + boxes[b].h / 2 },
            ],
            7,
          ),
          color: "var(--mut)",
        },
        className: "arrow a-tree",
        style: { stroke: "var(--mut)", strokeWidth: 1.4 },
        markerEnd: { type: MarkerType.ArrowClosed, color: "var(--mut)", width: 12, height: 12 },
      }));
    // Where an arrow runs. One the layout placed keeps its line; when a box at an end of it was dragged, the line
    // moves with the boxes if both ends moved alike, else it is drawn again from one box to the other.
    const shift = (id: string) => (boxes[id] && base[id] ? { x: boxes[id].x - base[id].x, y: boxes[id].y - base[id].y } : { x: 0, y: 0 });
    const line = (a: ReturnType<typeof arrows>[number]): { pts: Pt[]; round?: number; label?: Pt } | null => {
      const r = layout.routes[a.id];
      if (!r) return null;
      if (!moved.size) return { pts: r.points, round: r.round, label: r.label };
      const [ds, dt] = [shift(a.s), shift(a.t)];
      // an arrow to a box whose size was changed is drawn again, to the edge the box has now
      const sized = [a.s, a.t].some((id) => moved.get(id)?.w !== undefined);
      if (!sized && !ds.x && !ds.y && !dt.x && !dt.y) return { pts: r.points, round: r.round, label: r.label };
      if (!sized && Math.abs(ds.x - dt.x) < 0.5 && Math.abs(ds.y - dt.y) < 0.5)
        return { pts: r.points.map((q) => ({ x: q.x + ds.x, y: q.y + ds.y })), round: r.round, label: r.label && { x: r.label.x + ds.x, y: r.label.y + ds.y } };
      const pts = elbow(boxes[a.s], boxes[a.t]);
      return { pts, round: 10, label: r.label && middle(pts) };
    };
    // The arrows of a list, which the layout did not place: each in a lane of its own, the shortest nearest the boxes.
    const listed = arrows(data, open, mode).filter((a) => a.inner && !layout.routes[a.id] && inside.has(a.id) && boxes[a.s] && boxes[a.t] && drawn(a));
    const lanes = new Map<string, number>();
    const used = new Map<string, number>();
    for (const a of [...listed].sort((p, q) => Math.abs(boxes[p.s].y - boxes[p.t].y) - Math.abs(boxes[q.s].y - boxes[q.t].y) || p.id.localeCompare(q.id))) {
      const list = layout.boxes[a.s].parent ?? "";
      lanes.set(a.id, used.get(list) ?? 0);
      used.set(list, (used.get(list) ?? 0) + 1);
    }
    const listLine = (a: ReturnType<typeof arrows>[number]) =>
      Math.abs(boxes[a.s].x - boxes[a.t].x) < 30 ? rounded(bracket(boxes[a.s], boxes[a.t], lanes.get(a.id) ?? 0), 7) : rounded(throughGaps(boxes[a.s], boxes[a.t]), 7);
    return [
      ...arrows(data, open, mode)
        // an arrow between the functions of one module is drawn when the layout placed it, or for the picked function in a list
        .filter((a) => (layout.routes[a.id] ? a.inner || drawn(a) : lanes.has(a.id)))
        .map((a): Edge => {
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
          const color0 = built
            ? { extra: "var(--blue)", no: "var(--ink)", yes: "var(--green)", mixed: "var(--amber-line)" }[built]
            : { mixed: "var(--amber-line)", now: "var(--green)", before: "var(--red)", both: "var(--edge)" }[kind];
          const way = a.s === picked && around.next.has(a.t);
          const into = a.t === picked && !!picked?.startsWith("f:");
          // the way forward is heavy; a call that is not new or removed gets the ink colour so it is as plain as a new one
          const color = (way || into) && kind === "both" ? "var(--ink)" : color0;
          const verdict = arrowVerdicts.get(a.id);
          const dashed = built ? built === "no" : plan ? a.planned > 0 && mode !== "before" && kind !== "both" : kind === "before" && mode === "change";
          const sel = around.next.size > 0 || around.from.size > 0;
          // the step picked: the arrows into it and out of it are strong, every other arrow recedes
          const touching = partsLens && lit0(a);
          const on = partsLens && !sel ? !hotBox || touching || picked === a.id : way || (sel ? a.t === picked : !focus || (focus.has(a.s) && focus.has(a.t)) || (lit.has(a.s) && lit.has(a.t)));
          const strong = way || into || (partsLens && !!hotBox && touching);
          const w = a.calls.length;
          const thin = partsLens && !strong && picked !== a.id;
          const route = line(a);
          const words = plan ? (verdict ? GLYPH[verdict] : "") : mode === "change" ? arrowWords(a) : "";
          // every line of this arrow is a use of a variable, and none is a call
          const uses = a.uses > 0 && a.uses === a.calls.length;
          const thick = way
            ? wayRoutes.get(a.id)?.stub
              ? 1.8
              : 3
            : into
              ? 2.8
              : picked === a.id
                ? 4
                : partsLens
                  ? strong
                    ? 2 + Math.min(2.2, Math.log2(1 + w) * 0.6)
                    : (kind === "both" ? 1 : 1.4) + Math.min(1.2, Math.log2(1 + w) * 0.35)
                  : kind === "both"
                    ? 1.3
                    : 2.2;
          return {
            id: a.id,
            ariaLabel: `Arrow: ${boxName(data, a.s)} ${uses ? "uses" : a.refs > 0 && a.refs === a.calls.length ? "refers to" : "calls"} ${boxName(data, a.t)}`,
            type: "route",
            source: a.s,
            target: a.t,
            zIndex: way ? 9 : into ? 8 : thin ? 3 : 6,
            interactionWidth: 22,
            data: {
              path: wayRoutes.has(a.id) ? rounded(wayRoutes.get(a.id)!.pts, 8) : route ? rounded(route.pts, route.round) : listLine(a),
              color,
              // between parts the count is said on the line from a part to the next, on the strong lines and on the ones of the box in focus
              text: wayRoutes.has(a.id) ? wayRoutes.get(a.id)!.label : partsLens && thin && w < 3 && !rest.has(a.id) ? undefined : words || undefined,
              at: wayRoutes.has(a.id) ? wayRoutes.get(a.id)!.at : route?.label,
            },
            className: `arrow a-${kind}${way ? " way" : ""}${thin ? " thin" : ""}${on ? "" : " dim"}${picked === a.id ? " picked" : ""}${verdict === "reject" ? " rej" : ""}`,
            style: {
              stroke: color,
              strokeWidth: thick,
              strokeDasharray: a.refs > 0 && a.refs === a.calls.length ? "10 3 2 3" : dashed ? "6 5" : a.guessed === a.calls.length ? "1.5 5" : undefined,
              strokeLinecap: a.guessed === a.calls.length ? "round" : undefined,
            },
            // a use of a variable has an open head: nothing is called
            markerEnd: { type: uses ? MarkerType.Arrow : MarkerType.ArrowClosed, color, width: head(thick), height: head(thick), ...(uses ? { strokeWidth: 1.6 } : {}) },
          };
        }),
      ...claimed,
      ...order,
      ...tree,
    ];
  }, [data, layout, boxes, base, moved, open, mode, focus, picked, lit, inside, plan, arrowVerdicts, calm, hover, trail, claims, hidden, around, wayRoutes, partsLens, rest, hotBox]);

  // Bring what is lit into view, but only when asked: a click on the map must not move it.
  // The picture is as large as the area allows. Lit boxes that cannot fit at a readable size
  // give way to the box the view is about, and that gives way to its top-left corner.
  useEffect(() => {
    if (!ready) return;
    const t = setTimeout(() => {
      const { width: W, height: H } = store.viewportStore.getState();
      if (!W || !H) return;
      // the buttons over the map take two rows when the note about more arrows does not fit beside them: the picture starts under them
      const bar = document.querySelector(".map-top");
      const topIn = Math.max(INSET.top, bar ? Math.round(bar.getBoundingClientRect().height) + 22 : 0);
      const room = { w: W - INSET.left - INSET.right, h: H - topIn - INSET.bottom };
      const around = (ids: string[]): Rect | null => {
        const rs = ids.filter((id) => boxes[id] && !hidden.has(id)).map((id) => boxes[id]);
        if (!rs.length) return null;
        const [x, y] = [Math.min(...rs.map((r) => r.x)), Math.min(...rs.map((r) => r.y))];
        // a little air round the boxes: the tag on a next box and the arrowheads stick out of it
        const pad = 26;
        return { x: x - pad, y: y - pad, w: Math.max(...rs.map((r) => r.x + r.w)) - x + 2 * pad, h: Math.max(...rs.map((r) => r.y + r.h)) - y + 2 * pad };
      };
      const zoomFor = (r: Rect, most: number) => Math.min(most, room.w / r.w, room.h / r.h);
      const hit = new Set<string>();
      // by part the first screen is the layered picture; the smaller parts and the separate edits below it are for scrolling and the minimap
      const grid = new Set(
        partsLens
          ? tree(data, open)
              .filter((n) => n.small || n.id === LOOSE)
              .map((n) => n.id)
          : [],
      );
      let r = around(focus ? [...focus] : Object.keys(boxes).filter((id) => !layout.boxes[id].parent && !grid.has(id))) ?? around(Object.keys(boxes).filter((id) => !layout.boxes[id].parent));
      if (!r) return;
      const most = focus ? 1.15 : 1.25;
      // the steps of one open part: the part is framed whole, with its name, when it fits at a size that can be read
      if (focus && partsLens) {
        const homes = new Set([...focus].filter((id) => boxes[id] && !hidden.has(id)).map((id) => layout.boxes[id].parent ?? id));
        const whole = homes.size === 1 ? around([...homes]) : null;
        if (whole && zoomFor(whole, most) >= READ) r = whole;
      }
      let zoom = zoomFor(r, most);
      let corner = false;
      const floor = partsLens ? PARTS_READ : WHOLE;
      if (!focus && zoom < floor) [zoom, corner] = [floor, true];
      if (focus && zoom < READ) {
        // what does not fit gives way to what the view is about: the picked box with its neighbours in a flow,
        // else the most edited boxes inside a container, so the picture is never an empty corner
        const kids = primary
          ? Object.keys(boxes)
              .filter((id) => layout.boxes[id].parent === primary && !hidden.has(id))
              .sort((a, b) => (counts.get(b) ?? 0) - (counts.get(a) ?? 0))
          : [];
        let inner: Rect | null = null;
        for (const id of kids) {
          const u = around(inner ? [id, ...kids.filter((k) => hit.has(k))] : [id]);
          if (!u || (inner && zoomFor(u, most) < READ)) break;
          inner = u;
          hit.add(id);
        }
        // a module or package that is in several boxes: the one with the most edits of it, centred
        const lit = [...focus].filter((id) => boxes[id] && !hidden.has(id)).sort((a, b) => (counts.get(b) ?? 0) - (counts.get(a) ?? 0));
        r = (near.length && around(near)) || inner || (primary && around([primary])) || (lit[0] && around([lit[0]])) || r;
        zoom = zoomFor(r, most);
        if (zoom < READ || (trail && !near.length)) [zoom, corner] = [READ, true];
      }
      let x = INSET.left - r.x * zoom + (corner && !(partsLens && !focus && r.w * zoom < room.w - 48) ? 24 : (room.w - r.w * zoom) / 2);
      let y = topIn - r.y * zoom + (corner || (partsLens && !focus) ? 24 : (room.h - r.h * zoom) / 2);
      // what the view is about is never off screen: if the picture chosen above leaves it out, it is centred alone
      const pb = primary && !hidden.has(primary) ? boxes[primary] : null;
      if (pb) {
        const [sx, sy] = [x + pb.x * zoom, y + pb.y * zoom];
        if (sx < INSET.left || sy < topIn || sx + pb.w * zoom > W - INSET.right || sy + pb.h * zoom > H - INSET.bottom) {
          zoom = Math.max(READ, Math.min(most, zoomFor(pb, most)));
          x = INSET.left - pb.x * zoom + (room.w - pb.w * zoom) / 2;
          y = topIn - pb.y * zoom + (room.h - pb.h * zoom) / 2;
          // a box taller than the room keeps its top in view
          if (pb.h * zoom > room.h) y = topIn - pb.y * zoom + 12;
        }
      }
      flow.setViewport({ x, y, zoom }, { duration: first.current || matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 350 });
      first.current = false;
    }, 60);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fitKey, layout, ready]);

  return (
    <Drag.Provider value={drag}>
      <ReactFlow
        className={dragging ? "moving" : undefined}
        ariaLabelConfig={ARIA}
        nodes={shown}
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
        onNodeClick={(_, n) => !dragged.current && onBox(n.id)}
        onNodeMouseEnter={(_, n) => (calm || partsLens || layout.plain.size > 0) && setHover(n.id)}
        onNodeMouseLeave={() => (calm || partsLens || layout.plain.size > 0) && setHover(null)}
        onKeyDown={(e) => {
          // Tab reaches every box and arrow; Enter or Space on one does what a click does
          const el = e.target instanceof Element ? e.target.closest<HTMLElement>(".react-flow__node, .react-flow__edge") : null;
          if (el?.classList.contains("react-flow__node") && e.key.startsWith("Arrow") && !e.altKey && !e.ctrlKey && !e.metaKey) {
            // an arrow key moves to the nearest box on that side, so the map is walked without counting Tabs
            const to = boxToward(el, e.key);
            e.preventDefault();
            to?.focus();
            return;
          }
          if (!el || (e.key !== "Enter" && e.key !== " ")) return;
          e.preventDefault();
          if (el.classList.contains("react-flow__node")) onBox(el.dataset.id!);
          else onArrow(el.dataset.id!);
        }}
        onEdgeClick={(_, e) => !e.id.startsWith("order:") && onArrow(e.id)}
        onPaneClick={() => !dragged.current && onNothing()}
      >
        <Background gap={24} size={1} color="var(--dots)" />
        <Controls showInteractive={false} position="top-right">
          {moved.size > 0 && (
            <ControlButton
              onClick={() => {
                movedIn.delete(layout);
                setMoved(NOT_MOVED);
              }}
              title="Put the boxes back where the page drew them, at the size it drew them"
              aria-label="Put the boxes back where the page drew them, at the size it drew them"
            >
              <Undo2 size={14} aria-hidden="true" />
            </ControlButton>
          )}
        </Controls>
        {/* a handful of boxes needs no overview, and it would sit on top of them */}
        {Object.keys(boxes).length > 16 && (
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
        )}
      </ReactFlow>
    </Drag.Provider>
  );
}
