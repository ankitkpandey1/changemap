import { BY_PART, LOOSE, NO_AGENT, lensIds, type Lens } from "./lens";
import { allCalls, classesOf, classOf, clsId, fnId, isFn, isPkg, isCls, packages, parseCls, parseFn, pkgId, rep, reveal } from "./model";
import { fnById, partFor, partsOf } from "./parts";
import { searchHits } from "./Panel";
import { builtSets } from "./plan";
import { decodeKey, encodeKey, idOf, stable } from "./watch";
import type { Data, Mode, Step, Stop, View } from "./types";

export interface Loc {
  mode: Mode;
  view: View;
  /** the summary is open beside the map; only matters on the whole picture */
  panel?: boolean;
}

/**
 * The address holds the view, so any view can be linked and Back works. It names a module by its file
 * and a function by its name, never by box id or position: ids change when a live page is rebuilt, and
 * an address kept in the history must still point at the same thing afterwards.
 */
export function toHash({ mode, view, panel }: Loc, data: Data) {
  const mod = (id: string) => (data.mods[id] ? stable(data.mods[id]) : null);
  const v = (() => {
    switch (view.kind) {
      case "pkg":
        // one component, so a path with slashes is not cut apart on reading
        return `pkg/${encodeURIComponent(view.group)}`;
      case "mod":
        return mod(view.id) && `mod/${mod(view.id)}`;
      case "cls":
        return mod(view.id) && `cls/${mod(view.id)}/${encodeURIComponent(view.name)}`;
      case "fn": {
        const f = data.mods[view.id]?.fns[view.index];
        return f && `fn/${mod(view.id)}/${encodeURIComponent(f.name)}`;
      }
      case "link":
        return `link/${encodeURIComponent(encodeKey(data, view.id))}`;
      case "flow": {
        const f = data.flows?.[view.index];
        if (!f) return null;
        // two flows with one label are told apart by position
        const name = data.flows!.filter((x) => x.label === f.label).length > 1 ? String(view.index) : encodeURIComponent(f.label);
        return `flow/${name}${view.stop ? `/${view.stop.side === "now" ? "n" : "b"}${view.stop.n}` : ""}`;
      }
      case "step":
        return `step/${view.n}`;
      case "entry":
        return `entry/${encodeURIComponent(view.label)}`;
      case "group":
        return `group/${view.of}`;
      case "search":
        return `q/${encodeURIComponent(view.q)}`;
      case "overview":
        return panel ? "summary" : "";
      default:
        return view.kind;
    }
  })();
  return `#${mode}${v ? "/" + v : ""}`;
}

export function fromHash(hash: string, data: Data): Loc {
  const [m, kind, a, b] = hash.replace(/^#/, "").split("/");
  // a package is one component; an address shared before that wrote its slashes as they were
  const pkg = (() => {
    const rest = hash.replace(/^#/, "").split("/").slice(2);
    const safe = (t: string) => {
      try {
        return decodeURIComponent(t);
      } catch {
        return t;
      }
    };
    return [safe(rest[0] ?? ""), rest.join("/"), safe(rest.join("/"))].find((g) => g && packages(data).has(g)) ?? null;
  })();
  // a page with no address opens with the summary beside the map
  const opening = !hash.replace(/^#/, "");
  // a page that carries the plan against what was built opens on that comparison; a link that names a view keeps it
  const bare = !hash.replace(/^#/, "") && !!data.plan && !!data.built;
  const mode: Mode = bare ? "built" : m === "before" || m === "now" || (m === "built" && data.plan && data.built) ? m : "change";
  let view: View = { kind: "overview" };
  // a module is named by its file; an older address names it by id
  const id = a === undefined ? null : (idOf(data, a) ?? (data.mods[a] ? a : null));
  const name = decodeURIComponent(b ?? "");
  if (kind === "pkg" && pkg !== null) view = { kind, group: pkg };
  else if (kind === "mod" && id) view = { kind, id };
  else if (kind === "cls" && id && classesOf(data, id).has(name)) view = { kind, id, name };
  else if (kind === "fn" && id) {
    const named = data.mods[id].fns.findIndex((f) => f.name === name);
    const index = named >= 0 ? named : /^\d+$/.test(b ?? "") && data.mods[id].fns[+b] ? +b : -1;
    if (index >= 0) view = { kind, id, index };
  } else if (kind === "link" && a) {
    const key = decodeKey(data, decodeURIComponent(a));
    if (key) view = { kind, id: key };
  } else if (kind === "flows" || kind === "flags") view = { kind };
  else if (kind === "answers" && data.plan) view = { kind };
  else if (kind === "step" && data.plan && data.plan.steps.includes(+a)) view = { kind, n: +a };
  else if (kind === "entry" && data.plan?.entries.some((e) => e.label === decodeURIComponent(a ?? ""))) view = { kind, label: decodeURIComponent(a) };
  else if (kind === "group" && data.built && (a === "built" || a === "missing" || a === "unplanned")) view = { kind, of: a };
  else if (kind === "loose" && (data.loose || data.flows?.some((f) => f.kind === "group"))) view = { kind };
  else if (kind === "flow" && data.flows) {
    const label = decodeURIComponent(a ?? "");
    const index = data.flows.findIndex((f) => f.label === label);
    const at = index >= 0 ? index : /^\d+$/.test(a ?? "") && data.flows[+a] ? +a : -1;
    const stop = /^([nb])(\d+)$/.exec(b ?? "");
    if (at >= 0) view = { kind, index: at, ...(stop && +stop[2] >= 1 ? { stop: { side: stop[1] === "n" ? "now" : "before", n: +stop[2] } as Stop } : {}) };
  } else if (kind === "q" && a) view = { kind: "search", q: decodeURIComponent(a) };
  return { mode, view, panel: kind === "summary" || opening };
}

/** Boxes that must be open for a view to be seen on the map. */
export function needs(data: Data, view: View, lens: Lens): string[] {
  if (lens.parts) return partNeeds(data, view, lens);
  switch (view.kind) {
    case "pkg":
      return [pkgId(view.group)];
    case "mod":
      return [...reveal(data, view.id, false), view.id];
    case "cls":
      return [...reveal(data, view.id, true), clsId(view.id, view.name)];
    case "fn":
      return reveal(data, view.id, data.mods[view.id].fns[view.index].name);
    case "flow": {
      const f = data.flows![view.index];
      return [...f.before, ...f.now].flatMap((s) => (s.m ? reveal(data, s.m, s.fn) : []));
    }
    case "step":
      return stepMods(data, view.n).flatMap((id) => reveal(data, id, false));
    case "entry":
      return entryMod(data, view.label).flatMap((id) => reveal(data, id, false));
    case "group":
      return builtSets(data)[view.of].flatMap((t) => (t.mod ? reveal(data, t.mod, false) : []));
    case "link":
      // keep both ends of the arrow on the map
      return view.id
        .split(">")
        .flatMap((id) => (isPkg(id) ? [] : isFn(id) ? reveal(data, parseFn(id).mod, parseFn(id).fn) : isCls(id) ? reveal(data, parseCls(id).mod, true) : data.mods[id] ? reveal(data, id, false) : []));
    default:
      return [];
  }
}

/** By part, the parts that hold what the view is about are the boxes to open. */
function partNeeds(data: Data, view: View, lens: Lens): string[] {
  const parts = partsOf(data, lens.agent);
  if (!parts) return [];
  const homes = (list: { mod: string; fn: string }[]) => [...new Set(list.flatMap((x) => partFor(data, lens.agent, x.mod, x.fn)?.id ?? []))];
  switch (view.kind) {
    case "fn":
      return homes([{ mod: view.id, fn: data.mods[view.id].fns[view.index].name }]);
    case "flow": {
      const f = data.flows![view.index];
      return homes([...f.now, ...f.before].flatMap((s) => (s.m && s.st !== "same" ? [{ mod: s.m, fn: s.fn }] : [])));
    }
    case "loose":
      return parts.list.some((p) => p.id === LOOSE) ? [LOOSE] : [];
    case "link":
      return homes(view.id.split(">").flatMap((id) => (isFn(id) ? [{ mod: parseFn(id).mod, fn: parseFn(id).fn }] : [])));
    default:
      return [];
  }
}

export function flowSteps(data: Data, view: View, mode: Mode): [Step, "before" | "now"][] {
  if (view.kind !== "flow") return [];
  const f = data.flows![view.index];
  const now = f.now.map((s) => [s, "now"] as [Step, "now"]);
  const before = f.before.map((s) => [s, "before"] as [Step, "before"]);
  return mode === "before" ? before : mode === "now" ? now : [...now, ...before];
}

/** What stays lit on the map for a view. null lights everything. */
export function focusOf(data: Data, open: Set<string>, { view, mode }: Loc): Set<string> | null {
  const s = new Set<string>();
  const by = open.has(BY_PART);
  // by part, a module, package or class lights the boxes of the parts that have a function in it
  const inParts = (hit: (mod: string, fn: string) => boolean) => {
    // only what was edited in the module counts: a part that merely passes through it is not about it
    for (const p of partsOf(data, !open.has(NO_AGENT))?.list ?? []) for (const f of p.fns) if (f.index >= 0 && hit(f.mod, f.name)) s.add(rep(data, open, f.mod, f.name));
    return s;
  };
  const box = (id: string) => rep(data, open, id, "\u0000");
  const modBox = (id: string) => {
    const b = box(id);
    return isFn(b) ? id : b;
  };
  const around = (hit: (mod: string, fn: string) => boolean) => {
    for (const c of allCalls(data)) {
      if ((mode === "before" && c.when === "now") || (mode === "now" && c.when === "before")) continue;
      if (hit(c.a, c.fa) || hit(c.b, c.fb)) s.add(rep(data, open, c.a, c.fa)).add(rep(data, open, c.b, c.fb));
    }
  };
  switch (view.kind) {
    case "pkg":
      if (by) return inParts((m) => data.mods[m].group === view.group);
      s.add(pkgId(view.group));
      around((m) => data.mods[m].group === view.group);
      return s;
    case "mod":
      if (by) return inParts((m) => m === view.id);
      s.add(modBox(view.id));
      around((m) => m === view.id);
      return s;
    case "cls":
      if (by) return inParts((m, f) => m === view.id && classOf(f) === view.name);
      s.add(clsId(view.id, view.name));
      around((m, f) => m === view.id && classOf(f) === view.name);
      return s;
    case "loose": {
      for (const id of data.loose ?? []) {
        const at = fnById(data, id);
        if (at) s.add(rep(data, open, at.mod, data.mods[at.mod].fns[at.index].name));
      }
      if (by) s.add(LOOSE);
      return s;
    }
    case "fn": {
      const name = data.mods[view.id].fns[view.index].name;
      s.add(fnId(view.id, name));
      around((m, f) => m === view.id && f === name);
      return s;
    }
    case "link": {
      const [a, b] = view.id.split(">");
      return s.add(a).add(b);
    }
    case "flow":
      for (const [st] of flowSteps(data, view, mode)) if (st.m) s.add(rep(data, open, st.m, st.fn));
      s.delete("~");
      return s;
    case "step": {
      const ids = stepMods(data, view.n);
      if (by) return inParts((m) => ids.includes(m));
      for (const id of ids) s.add(modBox(id));
      return s;
    }
    case "entry": {
      const ids = entryMod(data, view.label);
      if (by) return inParts((m) => ids.includes(m));
      for (const id of ids) s.add(modBox(id));
      return s;
    }
    case "group":
      if (by) {
        const things = builtSets(data)[view.of];
        return inParts((m, f) => things.some((t) => (t.mod === m || t.to === m) && (!t.fn || t.fn === f)));
      }
      for (const t of builtSets(data)[view.of]) {
        if (t.mod) s.add(t.fn ? rep(data, open, t.mod, t.fn) : modBox(t.mod));
        if (t.to) s.add(modBox(t.to));
      }
      return s;
    case "search": {
      const hits = searchHits(data, view.q);
      const hitMods = new Set(hits.mods);
      if (by) inParts((m) => hitMods.has(m));
      else for (const id of hits.mods) s.add(modBox(id));
      for (const f of hits.fns) s.add(rep(data, open, f.id, f.name));
      return s;
    }
    default:
      return null;
  }
}

/** The planned modules of one build step. */
export const stepMods = (data: Data, n: number) => Object.keys(data.mods).filter((id) => data.mods[id].planned && data.mods[id].step === n);

/** The module that handles a command or route of the plan. */
export const entryMod = (data: Data, label: string) => data.plan?.entries.flatMap((e) => (e.label === label && e.module_id && data.mods[e.module_id] ? [e.module_id] : [])) ?? [];

/** The function a view is about: an open function, or the stop of a flow being walked. */
export function fnOfView(data: Data, view: View): { id: string; index: number } | null {
  if (view.kind === "fn") return data.mods[view.id]?.fns[view.index] ? { id: view.id, index: view.index } : null;
  if (view.kind !== "flow" || !view.stop) return null;
  const s = data.flows?.[view.index]?.[view.stop.side][view.stop.n - 1];
  const index = s?.m ? (data.mods[s.m]?.fns.findIndex((f) => f.name === s.fn) ?? -1) : -1;
  return s?.m && index >= 0 ? { id: s.m, index } : null;
}

export interface Walk {
  stop: Stop;
  step: Step;
}

/**
 * The steps Next and Previous visit, in the order the flow runs: the ones that edit code, which have a
 * function to open. A flow that edits nothing is walked through all its steps. Numbers are the ones on the map.
 */
export function stopsOf(data: Data, index: number, mode: Mode): Walk[] {
  const f = data.flows?.[index];
  if (!f) return [];
  const take = (side: "before" | "now", skip: Set<string>) => f[side].flatMap((step, i) => (step.m && !skip.has(`${step.m}\0${step.fn}`) ? [{ stop: { side, n: i + 1 } as Stop, step }] : []));
  const now = mode === "before" ? [] : take("now", new Set());
  const before = mode === "now" ? [] : take("before", new Set(now.map((w) => `${w.step.m}\0${w.step.fn}`)));
  const all = [...now, ...before];
  const opens = (w: Walk) => data.mods[w.step.m!]?.fns.some((x) => x.name === w.step.fn);
  const changed = all.filter((w) => w.step.st !== "same" && opens(w));
  return changed.length ? changed : all;
}

/** Where Next (1) or Previous (-1) goes from the view; null at either end of the flow. */
export function stepFrom(data: Data, view: View, mode: Mode, dir: 1 | -1): View | null {
  if (view.kind !== "flow") return null;
  const list = stopsOf(data, view.index, mode);
  const at = view.stop ? list.findIndex((w) => w.stop.side === view.stop!.side && w.stop.n === view.stop!.n) : -1;
  const to = at < 0 ? (dir > 0 ? 0 : list.length - 1) : at + dir;
  return list[to] ? { kind: "flow", index: view.index, stop: list[to].stop } : null;
}

/** The folder picture opens to the level where its boxes can be read: a lone package is opened, and so are small ones while there is room. */
export function defaultPins(data: Data): Set<string> {
  const groups = [...packages(data)].sort((a, b) => a[1].length - b[1].length);
  let boxes = groups.length + Object.values(data.mods).filter((m) => !m.group).length;
  const out = new Set<string>();
  for (const [g, ids] of groups) {
    const grow = Math.min(ids.length, 30) - 1;
    if (groups.length === 1 || boxes + grow <= 24) {
      out.add(pkgId(g));
      boxes += grow;
    }
  }
  return out;
}

export interface OnFlow {
  index: number;
  stop: Stop;
}

const onFlows = new WeakMap<Data, Map<string, OnFlow[]>>();

/** The flows a function is on and where, the flows that group changed functions first, the entry points after. */
export function flowsAt(data: Data, mod: string, fn: string): OnFlow[] {
  let all = onFlows.get(data);
  if (!all) {
    all = new Map();
    const flows = data.flows ?? [];
    const order = [...flows.keys()].sort((a, b) => Number(flows[a].kind !== "group" && !flows[a].by) - Number(flows[b].kind !== "group" && !flows[b].by) || a - b);
    for (const index of order)
      for (const side of ["now", "before"] as const)
        flows[index][side].forEach((s, i) => {
          if (!s.m || s.st === "same") return;
          const k = `${s.m}\0${s.fn}`;
          const have = all!.get(k) ?? [];
          // one stop for each flow: the one on the side that runs now
          if (!have.some((x) => x.index === index)) all!.set(k, [...have, { index, stop: { side, n: i + 1 } }]);
        });
    onFlows.set(data, all);
  }
  return all.get(`${mod}\0${fn}`) ?? [];
}

/**
 * The sets of open boxes a click from here is likely to need, most likely first: each part opened (as a part and
 * as a flow), each package, and the other way of drawing the change. They are laid out when the page is quiet.
 */
export function likelyOpens(data: Data, lens: Lens, pins: Set<string>): Set<string>[] {
  const out: Set<string>[] = [];
  const add = (...ids: string[]) => out.push(new Set(ids));
  const parts = partsOf(data, lens.agent)?.list ?? [];
  const base = lensIds(lens);
  if (lens.parts) {
    for (const p of parts.slice(0, 12)) {
      add(...base, ...needs(data, p.flow === null ? { kind: "loose" } : { kind: "flow", index: p.flow }, lens));
      add(...base, p.id);
    }
    add(...lensIds({ ...lens, parts: false }), ...pins);
  } else {
    const sizes = [...packages(data)].sort((a, b) => b[1].length - a[1].length).slice(0, 6);
    for (const [g] of sizes) add(...base, ...pins, pkgId(g));
    if (parts.some((p) => p.by !== "loose")) add(...lensIds({ ...lens, parts: true }));
  }
  return out;
}
