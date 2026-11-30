import { LOOSE, NO_AGENT, NONE, BY_PART, partBox, sideOf } from "./lens";
import { allCalls, callHidden, fnId, things, valueOf, type Arrow, type Call, type VNode } from "./model";
import { span } from "./source";
import type { Data, Flow, FnKind, Mode } from "./types";

/** A flow made of changed functions that call each other, or one an agent wrote. An entry point is neither. */
export const isPartFlow = (f: Flow) => f.kind === "group" || f.by === "agent";
export const isAgent = (f: Flow) => f.by === "agent";

const key = (mod: string, fn: string) => `${mod}\u0000${fn}`;

/** A function of a changed module by an id such as "module:Function", the form `loose`, `unclaimed` and steps use. */
export function fnById(data: Data, id: string): { mod: string; index: number } | null {
  let all = ids.get(data);
  if (!all) {
    all = new Map();
    for (const [mod, m] of Object.entries(data.mods)) m.fns.forEach((f, index) => all!.set(`${m.module ?? m.name}:${f.name}`, { mod, index }));
    ids.set(data, all);
  }
  return all.get(id) ?? null;
}
const ids = new WeakMap<Data, Map<string, { mod: string; index: number }>>();

export interface PartFn {
  mod: string;
  name: string;
  /** position in the module's list of changed functions, or -1 when it was not edited */
  index: number;
  kind: FnKind | "same";
  docs: boolean;
  /** a variable, not a function */
  var?: boolean;
  /** the file of a function that was not edited, when its box on the map is its whole package */
  file?: string;
}

/** One box of the picture by part: changed functions that belong together. */
export interface Part {
  id: string;
  /** its place in the one order the whole change is read in, from 1; 0 for the separate edits, which are read in their place and have no number */
  n: number;
  /** the flow it is made from; null for the separate edits */
  flow: number | null;
  title: string;
  by: "agent" | "computed" | "loose";
  /** the functions are in one file or class and call no other changed function; or it is the changed variables that no one part uses */
  together?: "module" | "class" | "variables";
  /** drawn as a compact card among the smaller parts, not in the layered picture */
  small?: boolean;
  /** the folder it is grouped under among the smaller parts */
  folder?: string;
  skim: boolean;
  why?: string;
  /** how it is started, in words */
  starts: string;
  /** the entry points that run it */
  entries: number[];
  fns: PartFn[];
  /** the functions drawn when the box is open, and how many of the rest there are */
  drawn: Set<string>;
  added: number;
  removed: number;
  changed: number;
  /** how many of the changed things are variables; the rest are functions */
  vars: number;
  /** lines added and removed, when the data says */
  lines: [number, number] | null;
  mods: string[];
  reached: number;
  unknown: string[];
  claimed: number;
  /** plan against built: its functions the plan named and the code has, named and not found, and changed without being named */
  built?: { yes: number; no: number; extra: number; vars: { yes: number; no: number; extra: number } };
}

/** A part's functions against the built code, in words: "4 built · 1 not found · 1 not planned". */
export const builtWords = (b: NonNullable<Part["built"]>) => {
  // a part with variables says how many of its things are functions and how many are variables
  const say = (k: "yes" | "no" | "extra", word: string) => (b.vars.yes + b.vars.no + b.vars.extra ? b[k] && `${things(b[k] - b.vars[k], b.vars[k])} ${word}` : b[k] && `${b[k]} ${word}`);
  return [say("yes", "built"), say("no", "not found"), say("extra", "not planned")].filter(Boolean).join(" · ") || "nothing of it changed";
};

export interface Parts {
  list: Part[];
  /** the part that draws a function, by module id and name */
  home: Map<string, Part>;
  /** the data has flows an agent wrote */
  agent: boolean;
  /** computed flows left out because an agent's flow covers them */
  covered: number[];
  /** small computed groups that are drawn with the separate edits, so the picture keeps to a readable number of boxes */
  folded: number[];
  /** the smaller parts the map draws; a very large change has more of them than it can draw */
  smallDrawn: Set<string>;
  /** every changed function worth reading */
  total: number;
  /** how many of them are in a part */
  inParts: number;
}

/** A part that is open draws this many functions; the panel lists the rest. */
export const PART_MAX = 120;
/** The map shows at most this many computed parts besides the separate edits (about two screens at the fit zoom, with the minimap); the smallest groups join the separate edits, which open grouped by module. */
export const MAX_PARTS = 24;
/** The top folder of a part: where its biggest module lives, two levels down. */
const folderOf = (data: Data, mods: string[]) => {
  const file = data.mods[mods[0]]?.file ?? data.mods[mods[0]]?.name ?? "";
  const at = file.split("/").slice(0, -1);
  return at.slice(0, 2).join("/") || "other";
};

const entryName = (f: Flow) => (f.kind === "main" ? f.label : f.label.split(" · ")[0]);
const NOUN: Record<string, string> = { command: "command ", event: "", route: "", main: "", task: "task " };

/** A function's name as a title wants it: its last part, with the one before it when that is too short to say anything. */
const plainName = (name: string) => {
  const at = name.split(".");
  return at.length > 1 && at[at.length - 1].length < 9 ? at.slice(-2).join(".") : at[at.length - 1];
};

const n = (k: number, one: string) => `${k} ${k === 1 ? one : one + "s"}`;

/** A module name without its package, as a title wants it: "src.t_hash" is "t_hash". */
/** Names for a list of modules; one that repeats is said once, with how many. */
const nameList = (names: string[]) => {
  const count = new Map<string, number>();
  for (const x of names) count.set(x, (count.get(x) ?? 0) + 1);
  return [...count].map(([x, k]) => (k > 1 ? `${x} ×${k}` : x)).join(", ");
};

const short = (name: string) => {
  const at = name.split(".");
  return /^(__init__|index|mod|main)$/.test(at[at.length - 1]) && at.length > 1 ? at.slice(-2).join(".") : at[at.length - 1];
};

function and(names: string[], more: number) {
  return names.join(", ") + (more > 0 ? ` and ${more} more` : "");
}

const cache = new WeakMap<Data, [Parts | null, Parts | null]>();

/** The parts of a change, and the separate edits that are in none. Null when the data has no flow to make parts from. */
export function partsOf(data: Data, withAgent = true): Parts | null {
  const hit = cache.get(data) ?? [undefined as unknown as null, undefined as unknown as null];
  const at = withAgent ? 0 : 1;
  if (hit[at] !== undefined) return hit[at];
  cache.set(data, hit);
  return (hit[at] = build(data, withAgent));
}

/** The functions and variables of some steps, each once, in the order the steps name them. */
function fnsOf(mods: Data["mods"], steps: Flow["now"], into: PartFn[], have: Set<string>) {
  for (const s of steps) {
    if (!s.m || !mods[s.m] || have.has(key(s.m, s.fn))) continue;
    have.add(key(s.m, s.fn));
    const index = mods[s.m].fns.findIndex((x) => x.name === s.fn);
    const f = index >= 0 ? mods[s.m].fns[index] : null;
    into.push({
      mod: s.m,
      name: s.fn,
      index,
      kind: f ? f.kind : "same",
      docs: !!f?.docs_only,
      ...(f?.var ? { var: true } : {}),
      ...(mods[s.m].status === "other" && s.mod ? { file: s.mod.split(".").pop() } : {}),
    });
  }
}

/** A part with its counts worked out from its functions. */
function make(data: Data, p: Omit<Part, "n" | "added" | "removed" | "changed" | "vars" | "mods" | "drawn" | "lines" | "built">, lines: Part["lines"]): Part {
  const judged = !!data.plan && !!data.built;
  const real = p.fns.filter((f) => f.index >= 0 && !f.docs);
  const fn = (f: PartFn) => data.mods[f.mod].fns[f.index];
  const sum = real.reduce((t, f) => [t[0] + (data.mods[f.mod].fns[f.index].lines?.[0] ?? 0), t[1] + (data.mods[f.mod].fns[f.index].lines?.[1] ?? 0)], [0, 0]) as [number, number];
  return {
    ...p,
    n: 0,
    added: real.filter((f) => f.kind === "new").length,
    removed: real.filter((f) => f.kind === "gone").length,
    changed: real.filter((f) => f.kind === "sig" || f.kind === "body").length,
    vars: real.filter((f) => f.var).length,
    mods: [...new Set(p.fns.map((f) => f.mod))],
    drawn: new Set(p.fns.slice(0, PART_MAX).map((f) => key(f.mod, f.name))),
    lines: lines ?? (real.some((f) => data.mods[f.mod].fns[f.index].lines) ? sum : null),
    ...(judged
      ? {
          built: {
            yes: real.filter((f) => fn(f).built === "yes").length,
            no: real.filter((f) => fn(f).built === "no").length,
            extra: real.filter((f) => fn(f).unplanned).length,
            vars: {
              yes: real.filter((f) => f.var && fn(f).built === "yes").length,
              no: real.filter((f) => f.var && fn(f).built === "no").length,
              extra: real.filter((f) => f.var && fn(f).unplanned).length,
            },
          },
        }
      : {}),
  };
}

function build(data: Data, withAgent: boolean): Parts | null {
  const flows = data.flows ?? [];
  const hasAgent = flows.some(isAgent);
  const agentOn = hasAgent && withAgent;
  const shown: number[] = [];
  const covered: number[] = [];
  flows.forEach((f, i) => {
    if (isAgent(f)) {
      if (agentOn) shown.push(i);
    } else if (agentOn && f.covered) covered.push(i);
    else if (f.kind === "group") shown.push(i);
  });
  if (!shown.length && !data.loose) return null;
  // an agent's flows come first, the ones it says to skim come last
  const rank = (i: number) => (isAgent(flows[i]) ? (flows[i].skim ? 2 : 0) : 1);
  shown.sort((a, b) => rank(a) - rank(b) || a - b);
  // too many groups to read at once: the smallest computed ones go in a grid of their own
  const size = (i: number) => flows[i].changed ?? flows[i].now.length;
  const room = Math.max(MAX_PARTS - shown.filter((i) => isAgent(flows[i])).length, 3);
  const small = shown
    .filter((i) => !isAgent(flows[i]))
    .sort((a, b) => size(b) - size(a) || a - b)
    .slice(room);
  // the smallest computed groups are drawn as compact cards below the layered picture, not folded into the separate edits
  const smallSet = new Set(small);
  const folded: number[] = [];

  const home = new Map<string, Part>();
  const list: Part[] = [];
  for (const i of shown) {
    const f = flows[i];
    const all: PartFn[] = [];
    const have = new Set<string>();
    fnsOf(data.mods, f.now, all, have);
    fnsOf(data.mods, f.before, all, have);
    // a function is drawn in one part: the first that has it
    const fns = all.filter((x) => !home.has(key(x.mod, x.name)));
    const spans = [...new Set((f.spans ?? []).map(short))];
    const where = spans.length ? ` in ${spans.slice(0, 2).join(", ")}` : "";
    // an earlier part has some of its functions: it is named and counted by the ones it still draws
    const taken = !isAgent(f) && fns.length < all.length;
    const own = fns.filter((x) => x.index >= 0 && !x.docs);
    // every function of it is drawn in an earlier part: there is nothing left to show as a part of its own
    if (taken && !own.length) continue;
    const rest = Math.max((taken ? own.length : (f.changed ?? fns.length)) - 1, 0);
    const lead = taken && own.length ? own[0].name : f.label.split(" · ")[0];
    const p = make(
      data,
      {
        id: partBox(i),
        flow: i,
        title: isAgent(f) ? f.label : ((taken ? undefined : f.title) ?? `${plainName(lead)}${rest ? ` and ${rest} more` : ""}${taken || f.label.includes(" · ") ? "" : where}`),
        together: f.together,
        small: smallSet.has(i),
        by: isAgent(f) ? "agent" : "computed",
        skim: !!f.skim,
        why: f.why,
        starts: isAgent(f) ? (f.why ?? "") : "",
        entries: [],
        fns,
        reached: f.reached ?? 0,
        unknown: f.unknown ?? [],
        claimed: [...f.now, ...f.before].filter((s) => s.claimed).length,
      },
      taken ? null : (f.lines ?? null),
    );
    for (const x of fns) home.set(key(x.mod, x.name), p);
    list.push(p);
  }

  // an entry point that runs a changed function of a part is how that part is started
  flows.forEach((f, i) => {
    if (isPartFlow(f)) return;
    for (const p of new Set([...f.now, ...f.before].flatMap((s) => (s.m && s.st !== "same" ? [home.get(key(s.m, s.fn))] : [])))) if (p) p.entries.push(i);
  });
  for (const p of list) {
    if (p.by === "agent") continue;
    if (p.together === "variables") {
      p.starts = "Changed variables that several parts use, or none, each with the functions that use it.";
      continue;
    }
    // edits in one file or class that do not call each other: the title says so, and this line says where they are
    if (p.together || !p.entries.length) {
      // no entry point runs it: say where it lives, the file for one module and the names for several
      const mods = p.mods.map((id) => data.mods[id]);
      p.starts = mods.length === 1 ? (mods[0].file ?? mods[0].name) : `${n(mods.length, "module")}: ${nameList(mods.map((m) => short(m.name)))}`;
      continue;
    }
    const named = p.entries.map((i) => flows[i]);
    p.starts = `Started by ${and(
      named.slice(0, 2).map((f) => NOUN[f.kind] + entryName(f)),
      named.length - 2,
    )}`;
    if (named.length <= 2 && !flows[p.flow!].title) p.title = named.map(entryName).join(" and ") + (p.fns.length > 1 ? ` and ${p.fns.length - 1} more` : "");
  }

  // changed functions in none of them
  const loose: PartFn[] = [];
  for (const [mod, m] of Object.entries(data.mods))
    m.fns.forEach((f, index) => {
      if (!f.docs_only && !home.has(key(mod, f.name))) loose.push({ mod, name: f.name, index, kind: f.kind, docs: false, ...(f.var ? { var: true } : {}) });
    });
  // the separate edits are read from the most edited down
  const edited = (f: PartFn) => {
    const l = data.mods[f.mod].fns[f.index]?.lines;
    return l ? l[0] + l[1] : 0;
  };
  loose.sort((x, y) => edited(y) - edited(x));
  const total = Object.values(data.mods).reduce((n, m) => n + m.fns.filter((f) => !f.docs_only).length, 0);
  if (loose.length) {
    const onEntry = new Set(flows.filter((f) => !isPartFlow(f)).flatMap((f) => [...f.now, ...f.before].flatMap((s) => (s.m && s.st !== "same" ? [key(s.m, s.fn)] : []))));
    const run = loose.filter((f) => onEntry.has(key(f.mod, f.name))).length;
    const asking = !!data.plan && !data.built;
    const sepLines = make(
      data,
      { id: LOOSE, flow: null, title: asking ? "In no part of the plan" : "Separate edits", by: "loose", skim: false, starts: "", entries: [], fns: loose, reached: 0, unknown: [], claimed: 0 },
      null,
    );
    sepLines.starts = asking
      ? "Planned functions that no part of the plan names."
      : run
        ? `Changed functions that no other changed function calls. ${run} of them are run from an entry point.`
        : "Changed functions that no other changed function calls.";
    for (const x of loose) home.set(key(x.mod, x.name), sepLines);
    list.push(sepLines);
  }
  const parts: Parts = { list, home, agent: hasAgent, covered, folded, smallDrawn: new Set(), total, inParts: total - loose.length };
  readingOrder(data, parts);
  return parts;
}

/**
 * The one order the whole change is read in. The parts an agent wrote keep the order it gave them. Of the computed
 * parts, one that calls another comes before it; among those that can come next, one started by an entry point is
 * first, then the one with most changed lines. After a part comes a part it calls, when there is one. Then the
 * smaller parts as the map draws them, folder by folder, the separate edits, and last what the agent says to skim.
 */
function readingOrder(data: Data, parts: Parts) {
  const list = parts.list;
  const at = new Map(list.map((p, i) => [p, i]));
  const main = list.filter((p) => !p.small && p.by !== "loose" && !p.skim);
  const computed = main.filter((p) => p.by === "computed");
  const mine = new Set(computed);
  // how many calls go each way between two computed parts
  const weight = new Map<Part, Map<Part, number>>();
  for (const h of hopsOf(data, parts)) {
    const [a, b] = [parts.home.get(key(h.a, h.fa)), parts.home.get(key(h.b, h.fb))];
    if (!a || !b || a === b || !mine.has(a) || !mine.has(b)) continue;
    const to = weight.get(a) ?? weight.set(a, new Map()).get(a)!;
    to.set(b, (to.get(b) ?? 0) + 1);
  }
  // one direction for each pair: the way most of its calls go
  const callees = new Map<Part, [Part, number][]>();
  const waiting = new Map<Part, number>(computed.map((p) => [p, 0]));
  for (const [a, to] of weight)
    for (const [b, w] of to) {
      const back = weight.get(b)?.get(a) ?? 0;
      if (w < back || (w === back && at.get(a)! > at.get(b)!)) continue;
      (callees.get(a) ?? callees.set(a, []).get(a)!).push([b, w + back]);
      waiting.set(b, waiting.get(b)! + 1);
    }
  const order: Part[] = [];
  const placed = new Set<Part>();
  const run = (start: Part) => {
    const stack = [start];
    while (stack.length) {
      const p = stack.pop()!;
      if (placed.has(p) || (p !== start && waiting.get(p)! > 0)) continue;
      placed.add(p);
      order.push(p);
      const next = [...(callees.get(p) ?? [])].sort((x, y) => y[1] - x[1] || at.get(x[0])! - at.get(y[0])!);
      for (const [c] of next) waiting.set(c, waiting.get(c)! - 1);
      // the part it calls most is read right after it
      for (const [c] of next.reverse()) stack.push(c);
    }
  };
  const ranked = [...computed].sort((p, q) => Number(!p.entries.length) - Number(!q.entries.length) || at.get(p)! - at.get(q)!);
  // parts joined by calls are read together, so the line between two neighbours is a call as often as it can be
  const root = new Map<Part, Part>(computed.map((p) => [p, p]));
  const find = (p: Part): Part => {
    while (root.get(p) !== p) p = root.get(p)!;
    return p;
  };
  for (const [a, to] of callees) for (const [b] of to) root.set(find(a), find(b));
  const groups = new Map<Part, Part[]>();
  for (const p of ranked) (groups.get(find(p)) ?? groups.set(find(p), []).get(find(p))!).push(p);
  for (const group of groups.values()) {
    for (const p of group) if (!placed.has(p) && !waiting.get(p)) run(p);
    // parts that call each other in a ring have no first one: the best placed of them starts
    for (const p of group) if (!placed.has(p)) run(p);
  }

  // the smaller parts in the order of their grid on the map: the folder with most of them first
  const smalls = list.filter((p) => p.small && !p.skim);
  const drawn = new Set(
    smalls.length > SMALL_DRAWN
      ? [...smalls]
          .sort((a, b) => b.fns.length - a.fns.length)
          .slice(0, SMALL_DRAWN)
          .map((p) => p.id)
      : smalls.map((p) => p.id),
  );
  const folder = new Map(smalls.map((p) => [p, folderOf(data, p.mods) ?? "other"]));
  const count = new Map<string, number>();
  for (const p of smalls) if (drawn.has(p.id)) count.set(folder.get(p)!, (count.get(folder.get(p)!) ?? 0) + 1);
  const byFolder = (p: Part, q: Part) => (count.get(folder.get(q)!) ?? 0) - (count.get(folder.get(p)!) ?? 0) || folder.get(p)!.localeCompare(folder.get(q)!) || at.get(p)! - at.get(q)!;
  const small = [...smalls.filter((p) => drawn.has(p.id)).sort(byFolder), ...smalls.filter((p) => !drawn.has(p.id)).sort(byFolder)];

  parts.smallDrawn = drawn;
  parts.list = [...main.filter((p) => p.by === "agent"), ...order, ...small, ...list.filter((p) => p.by === "loose"), ...list.filter((p) => p.skim)];
  // the separate edits are no part: they have a place in the order and no number
  let n = 0;
  for (const p of parts.list) p.n = p.by === "loose" ? 0 : ++n;
}

/** A box on the map in words. */
export function partName(data: Data, id: string) {
  return partsOf(data, true)?.list.find((p) => p.id === id)?.title ?? partsOf(data, false)?.list.find((p) => p.id === id)?.title ?? "part";
}

/** Whether to open the page by part: there are parts, they hold most of the change and are few enough to read at once. */
export function worthParts(data: Data): boolean {
  const p = partsOf(data, true);
  if (!p) return false;
  const real = p.list.filter((x) => x.by !== "loose");
  // a plan is read by the parts its writer gave it
  if (data.plan && !data.built) return real.length >= 1;
  return real.length >= 2 && p.inParts >= p.total * 0.25 && p.list.filter((x) => !x.small).length <= 60;
}

/** The part that draws a function. */
export const partFor = (data: Data, agent: boolean, mod: string, fn: string): Part | undefined => partsOf(data, agent)?.home.get(key(mod, fn));
const partOf = (data: Data, open: Set<string>, mod: string, fn: string) => partFor(data, !open.has(NO_AGENT), mod, fn);

const flowParts = new WeakMap<Data, Map<number, Part>>();
/**
 * A flow that is not a part of the change (an entry point, or a group another part already draws), as a box of
 * its own: its steps, each once, in the order they run. It is drawn alone, as the one list the panel shows.
 */
export function flowPart(data: Data, index: number): Part | null {
  const f = data.flows?.[index];
  if (!f) return null;
  let made = flowParts.get(data);
  if (!made) flowParts.set(data, (made = new Map()));
  let p = made.get(index);
  if (!p) {
    const fns: PartFn[] = [];
    const have = new Set<string>();
    fnsOf(data.mods, f.now, fns, have);
    fnsOf(data.mods, f.before, fns, have);
    p = make(
      data,
      {
        id: partBox(index),
        flow: index,
        title: f.kind === "group" || isAgent(f) ? f.label : NOUN[f.kind] + entryName(f),
        by: "computed",
        skim: false,
        starts: "",
        entries: [],
        fns,
        reached: f.reached ?? 0,
        unknown: f.unknown ?? [],
        claimed: 0,
      },
      f.lines ?? null,
    );
    made.set(index, p);
  }
  return p;
}

const flowOpen = new WeakMap<Set<string>, Part | null>();
/** The flow drawn as a list of its own, when the open boxes name one: a part box that no part of the change has. */
export function flowBoxOf(data: Data, open: Set<string>): Part | null {
  let p = flowOpen.get(open);
  if (p === undefined) {
    p = null;
    const parts = partsOf(data, !open.has(NO_AGENT));
    for (const id of open) {
      if (!id.startsWith("part:") || id === LOOSE || parts?.list.some((x) => x.id === id)) continue;
      const index = Number(id.slice(5));
      if (Number.isInteger(index)) p = flowPart(data, index);
      if (p) break;
    }
    flowOpen.set(open, p);
  }
  return p;
}

/**
 * In a flow drawn as a list of its own, the step each step stands under: the one the flow says runs it. The list is
 * set in by this, so it is the list the panel shows, with the steps that were not edited in their place.
 */
export function flowUnder(data: Data, open: Set<string>): Map<string, string> | null {
  const flow = flowBoxOf(data, open);
  if (!flow) return null;
  const under = new Map<string, string>();
  readOrder(data, flow, sideOf(open), under);
  return under;
}

/** The part a box on the map stands for: a part of the change, or a flow drawn as a list of its own. */
export function partOfBox(data: Data, open: Set<string>, id: string): Part | undefined {
  const flow = flowBoxOf(data, open);
  return flow?.id === id ? flow : partsOf(data, !open.has(NO_AGENT))?.list.find((x) => x.id === id);
}

/** The boxes inside an open part: its functions. The separate edits have no calls to follow, so they are grouped by module, the most edited first. */
/**
 * The order the functions of a part are read in, by box id: the steps as they run now, and a step that no longer
 * runs right after the steps under the one that ran it. Top to bottom on the map is this order.
 */
function readOrder(data: Data, p: Pick<Part, "flow">, side: "before" | "now" | "change", under?: Map<string, string>): Map<string, number> {
  const rank = new Map<string, number>();
  const f = p.flow === null ? null : data.flows?.[p.flow];
  if (!f) return rank;
  interface N {
    id: string;
    kids: N[];
  }
  const root: N = { id: "", kids: [] };
  const made = new Map<string, N>();
  for (const steps of side === "before" ? [f.before, f.now] : [f.now, f.before]) {
    const stack: { n: N; d: number }[] = [{ n: root, d: -1 }];
    for (const s of steps) {
      if (!s.m) continue;
      while (stack.length > 1 && stack[stack.length - 1].d >= s.d) stack.pop();
      const id = fnId(s.m, s.fn);
      let n = made.get(id);
      if (!n) {
        n = { id, kids: [] };
        made.set(id, n);
        stack[stack.length - 1].n.kids.push(n);
        if (stack.length > 1) under?.set(id, stack[stack.length - 1].n.id);
      }
      stack.push({ n, d: s.d });
    }
  }
  // not recursive: a chain of calls can be as long as the part
  const todo = [...root.kids].reverse();
  while (todo.length) {
    const n = todo.pop()!;
    rank.set(n.id, rank.size);
    for (let i = n.kids.length - 1; i >= 0; i--) todo.push(n.kids[i]);
  }
  return rank;
}

function partChildren(data: Data, p: Part, side: "before" | "now" | "change"): VNode[] {
  const fns = p.fns
    .filter((f) => p.drawn.has(key(f.mod, f.name)))
    .map((f) => ({
      mod: f.mod,
      node: {
        id: fnId(f.mod, f.name),
        kind: "fn" as const,
        label: f.name,
        // a function says its module; a variable says its module and what its value was and is
        sub: (f.file ?? (data.mods[f.mod].group ? data.mods[f.mod].leaf : data.mods[f.mod].name)) + (f.var ? ` · ${valueOf(data.mods[f.mod].fns[f.index])}` : ""),
        open: false,
        children: [] as VNode[],
        ...(f.var ? { var: true } : {}),
      },
    }));
  // a part is an outline read top to bottom; the separate edits, which no call joins, are read by module
  if (p.by !== "loose") {
    const rank = readOrder(data, p, side);
    const at = (f: (typeof fns)[number]) => rank.get(f.node.id) ?? rank.size;
    return fns
      .map((f, i) => ({ f, i }))
      .sort((x, y) => at(x.f) - at(y.f) || x.i - y.i)
      .map(({ f }) => f.node);
  }
  const by = new Map<string, VNode[]>();
  for (const f of fns) (by.get(f.mod) ?? by.set(f.mod, []).get(f.mod)!).push(f.node);
  const sum = new Map<string, number>();
  for (const f of p.fns) {
    const l = f.index >= 0 ? data.mods[f.mod].fns[f.index]?.lines : null;
    sum.set(f.mod, (sum.get(f.mod) ?? 0) + (l ? l[0] + l[1] : 0));
  }
  const lines = (mod: string) => sum.get(mod) ?? 0;
  return [...by.keys()]
    .sort((x, y) => lines(y) - lines(x) || x.localeCompare(y))
    .map((mod) => ({ id: mod, kind: "mod" as const, label: data.mods[mod].leaf || data.mods[mod].name, open: true, children: by.get(mod)! }));
}

/** The map draws at most this many of the smaller parts, the biggest first; a change of a million lines has tens of thousands. */
export const SMALL_DRAWN = 150;

const smallCache = new WeakMap<object, { drawn: Set<string>; total: number; folders: Map<string, number> }>();
/** Which smaller parts are drawn, how many there are, and how many each folder has. */
function smallsOf(data: Data, parts: NonNullable<ReturnType<typeof partsOf>>) {
  let got = smallCache.get(parts);
  if (!got) {
    const smalls = parts.list.filter((p) => p.small);
    const folders = new Map<string, number>();
    if (smalls.length > SMALL_DRAWN) for (const p of smalls) folders.set(folderOf(data, p.mods) ?? "other", (folders.get(folderOf(data, p.mods) ?? "other") ?? 0) + 1);
    got = { drawn: parts.smallDrawn, total: smalls.length, folders };
    smallCache.set(parts, got);
  }
  return got;
}

export function partsTree(data: Data, open: Set<string>): VNode[] {
  const flow = flowBoxOf(data, open);
  if (flow) {
    // with one side shown, only the steps of that side are in the list; a flow that has none on that side is a card that says so
    const side = sideOf(open);
    const f = data.flows![flow.flow!];
    const on = side === "change" ? null : new Set(f[side].flatMap((s) => (s.m ? [fnId(s.m, s.fn)] : [])));
    const children = partChildren(data, flow, side).filter((c) => !on || on.has(c.id));
    return [{ id: flow.id, kind: "part", label: flow.title, open: children.length > 0, children, seq: 0 }];
  }
  const parts = partsOf(data, !open.has(NO_AGENT));
  if (!parts) return [];
  const smalls = smallsOf(data, parts);
  const out: VNode[] = [];
  for (const p of parts.list) {
    const isOpen = open.has(p.id);
    // past the limit a smaller part is drawn only while it is open: search and the panel still reach it
    if (p.small && !isOpen && !smalls.drawn.has(p.id)) continue;
    const folder = p.small ? folderOf(data, p.mods) : undefined;
    out.push({
      id: p.id,
      kind: "part",
      label: p.title,
      open: isOpen,
      children: isOpen ? partChildren(data, p, sideOf(open)) : [],
      small: p.small,
      seq: p.n,
      folder,
      ...(p.small && smalls.total > smalls.drawn.size ? { smallTotal: smalls.total, folderTotal: smalls.folders.get(folder ?? "other") } : {}),
    });
  }
  return out;
}

/** The box a function is drawn in: itself while its part is open, else the part. */
export function partRep(data: Data, open: Set<string>, mod: string, fn: string): string {
  // a flow drawn as a list of its own is alone on the map: its steps are boxes, nothing else is
  const flow = flowBoxOf(data, open);
  if (flow) return flow.drawn.has(key(mod, fn)) ? fnId(mod, fn) : NONE;
  const p = partOf(data, open, mod, fn);
  if (!p) return NONE;
  return open.has(p.id) && p.drawn.has(key(mod, fn)) ? fnId(mod, fn) : p.id;
}

interface Hop {
  a: string;
  fa: string;
  b: string;
  fb: string;
  when: Call["when"];
  ref: boolean;
  guess: boolean;
  /** the last step is a use of a variable */
  use?: boolean;
  via: string[];
  planned?: boolean;
  built?: Call["built"];
  unplanned?: boolean;
}

const hopCache = new WeakMap<Parts, Hop[]>();
/** How far a call is followed through functions that were not edited to reach a changed one. */
const GLUE = 3;
const GLUE_VISITS = 250;

/** Calls between changed functions of the parts, straight or through up to three functions that were not edited. */
function hopsOf(data: Data, parts: Parts): Hop[] {
  const hit = hopCache.get(parts);
  if (hit) return hit;
  const next = new Map<string, Call[]>();
  for (const c of allCalls(data)) if (c.fa && c.fb) next.set(key(c.a, c.fa), [...(next.get(key(c.a, c.fa)) ?? []), c]);
  const out = new Map<string, Hop>();
  const verdict = (news: boolean, olds: boolean): Call["when"] => (news && !olds ? "now" : olds && !news ? "before" : "both");
  for (const [start, p] of parts.home) {
    const [a, fa] = start.split("\u0000");
    let level = [{ at: start, via: [] as string[], news: false, olds: false }];
    const seen = new Set([start]);
    for (let depth = 0; depth <= GLUE && level.length && seen.size < GLUE_VISITS; depth++) {
      const after: typeof level = [];
      for (const w of level) {
        for (const c of next.get(w.at) ?? []) {
          const t = key(c.b, c.fb);
          const at = parts.home.get(t);
          const news = w.news || c.when === "now";
          const olds = w.olds || c.when === "before";
          if (at) {
            // a path through other functions that stays inside one part says nothing new
            if (t === start || (w.via.length && at === p)) continue;
            const id = `${start}>${t}`;
            if (!out.has(id))
              out.set(id, {
                a,
                fa,
                b: c.b,
                fb: c.fb,
                when: verdict(news, olds),
                ref: c.ref && !w.via.length,
                guess: c.guess,
                use: c.use,
                via: w.via,
                planned: c.planned,
                ...(w.via.length ? {} : { built: c.built, unplanned: c.unplanned }),
              });
          } else if (depth < GLUE && !c.ref && !seen.has(t)) {
            seen.add(t);
            after.push({ at: t, via: [...w.via, c.fb], news, olds });
          }
        }
      }
      level = after;
    }
  }
  const list = [...out.values()];
  hopCache.set(parts, list);
  return list;
}

/** Calls rolled up to the boxes of the picture by part. */
export function partArrows(data: Data, open: Set<string>, mode: Mode): Arrow[] {
  const parts = partsOf(data, !open.has(NO_AGENT));
  if (!parts) return [];
  const out = new Map<string, Arrow>();
  for (const h of hopsOf(data, parts)) {
    if (callHidden(mode, h.when)) continue;
    const s = partRep(data, open, h.a, h.fa);
    const t = partRep(data, open, h.b, h.fb);
    if (s === t || s === NONE || t === NONE) continue;
    const id = `${s}>${t}`;
    const a = out.get(id) ?? { id, s, t, added: 0, gone: 0, kept: 0, guessed: 0, refs: 0, uses: 0, planned: 0, yes: 0, no: 0, extra: 0, inner: false, calls: [] };
    if (h.when === "now") a.added++;
    else if (h.when === "before") a.gone++;
    else a.kept++;
    if (h.guess) a.guessed++;
    if (h.ref) a.refs++;
    if (h.use) a.uses++;
    if (h.planned) a.planned++;
    if (h.unplanned) a.extra++;
    else if (h.built === "yes") a.yes++;
    else if (h.built === "no") a.no++;
    a.calls.push({
      a: h.a,
      fa: h.fa,
      b: h.b,
      fb: h.fb,
      when: h.when,
      guess: h.guess,
      ref: h.ref,
      ...(h.use ? { use: true } : {}),
      via: h.via.length ? h.via : undefined,
      planned: h.planned,
      built: h.built,
      unplanned: h.unplanned,
    });
    out.set(id, a);
  }
  return [...out.values()].sort((x, y) => x.id.localeCompare(y.id));
}

/** Lines of the functions of a part, for words such as "about 800 lines". */
export function lineSpan(data: Data, f: PartFn): number {
  const fn = data.mods[f.mod].fns[f.index];
  const at = fn ? (span(fn, "now") ?? span(fn, "before")) : null;
  return at ? at[1] - at[0] + 1 : 0;
}

export { BY_PART };
