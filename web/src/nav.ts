import { allCalls, classesOf, classOf, clsId, fnId, isFn, isPkg, isCls, packages, parseCls, parseFn, parts, pkgId, rep, reveal } from "./model";
import { searchHits } from "./Panel";
import { builtSets } from "./plan";
import { decodeKey, encodeKey, idOf, stable } from "./watch";
import type { Data, Mode, Step, View } from "./types";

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
        return `pkg/${view.group}`;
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
      case "flow":
        return data.flows?.[view.index] && `flow/${encodeURIComponent(data.flows[view.index].label)}`;
      case "part":
        return `part/${view.index}`;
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
  const mode: Mode = m === "before" || m === "now" || (m === "built" && data.plan && data.built) ? m : "change";
  let view: View = { kind: "overview" };
  // a module is named by its file; an older address names it by id
  const id = a === undefined ? null : (idOf(data, a) ?? (data.mods[a] ? a : null));
  const name = decodeURIComponent(b ?? "");
  if (kind === "pkg" && packages(data).has(a)) view = { kind, group: a };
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
  else if (kind === "flow" && data.flows) {
    const label = decodeURIComponent(a ?? "");
    const index = data.flows.findIndex((f) => f.label === label);
    if (index >= 0) view = { kind, index };
    else if (/^\d+$/.test(a ?? "") && data.flows[+a]) view = { kind, index: +a };
  } else if (kind === "part" && parts(data)[+a]) view = { kind, index: +a };
  else if (kind === "q" && a) view = { kind: "search", q: decodeURIComponent(a) };
  return { mode, view, panel: kind === "summary" };
}

/** Boxes that must be open for a view to be seen on the map. */
export function needs(data: Data, view: View): string[] {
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
    case "part":
      return parts(data)[view.index].mods.flatMap((id) => reveal(data, id, false));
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
      s.add(pkgId(view.group));
      around((m) => data.mods[m].group === view.group);
      return s;
    case "mod":
      s.add(modBox(view.id));
      around((m) => m === view.id);
      return s;
    case "cls":
      s.add(clsId(view.id, view.name));
      around((m, f) => m === view.id && classOf(f) === view.name);
      return s;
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
      return s;
    case "part":
      for (const id of parts(data)[view.index].mods) s.add(modBox(id));
      return s;
    case "step":
      for (const id of stepMods(data, view.n)) s.add(modBox(id));
      return s;
    case "entry":
      for (const id of entryMod(data, view.label)) s.add(modBox(id));
      return s;
    case "group":
      for (const t of builtSets(data)[view.of]) {
        if (t.mod) s.add(t.fn ? rep(data, open, t.mod, t.fn) : modBox(t.mod));
        if (t.to) s.add(modBox(t.to));
      }
      return s;
    case "search": {
      const hits = searchHits(data, view.q);
      for (const id of hits.mods) s.add(modBox(id));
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
