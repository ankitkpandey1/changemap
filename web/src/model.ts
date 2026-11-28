import type { Data, FnKind, Mod, Mode, Status } from "./types";

/** Ids on the map: a package is "p:name", a module keeps its data id, a function is "f:module:name". */
export const pkgId = (group: string) => "p:" + group;
export const fnId = (mod: string, fn: string) => `f:${mod}:${fn}`;
export const isPkg = (id: string) => id.startsWith("p:");
export const isFn = (id: string) => id.startsWith("f:");
export function parseFn(id: string): { mod: string; fn: string } {
  const i = id.indexOf(":", 2);
  return { mod: id.slice(2, i), fn: id.slice(i + 1) };
}

export interface Call {
  a: string;
  fa: string;
  b: string;
  fb: string;
  when: "before" | "now" | "both";
  /** linked by method name only */
  guess: boolean;
}

const callCache = new WeakMap<Data, Call[]>();

/** Every known call between functions, with the side it exists on. */
export function allCalls(data: Data): Call[] {
  const hit = callCache.get(data);
  if (hit) return hit;
  const out: Call[] = [];
  const add = (a: string, b: string, before: string[][], now: string[][], guessed: string[][] = []) => {
    const key = (p: string[]) => p.join("\u0000");
    const named = new Set(guessed.map(key));
    const was = new Set(before.map(key));
    const is = new Set(now.map(key));
    for (const k of new Set([...was, ...is])) {
      const [fa, fb] = k.split("\u0000");
      out.push({ a, fa, b, fb, when: was.has(k) && is.has(k) ? "both" : is.has(k) ? "now" : "before", guess: named.has(k) });
    }
  };
  for (const e of Object.values(data.edges)) add(e.a, e.b, e.before, e.now, e.guessed);
  // calls that stay inside one module are only recorded on the changed functions
  for (const [id, m] of Object.entries(data.mods)) {
    const inside = (list: string[], fn: string) =>
      list.map((c) => c.split(" · ")).filter(([mod]) => mod === m.name).map(([, callee]) => [fn, callee]);
    const named = m.fns.flatMap((f) => inside(f.guessed ?? [], f.name));
    add(id, id, m.fns.flatMap((f) => inside(f.cb, f.name)), m.fns.flatMap((f) => inside(f.ch, f.name)), named);
  }
  callCache.set(data, out);
  return out;
}

export interface FnBox {
  name: string;
  kind: FnKind | "same";
  docs: boolean;
  /** position in the module's list of changed functions, or -1 when the function was not edited */
  index: number;
}

/** The functions drawn when a module is open: the changed ones, then unchanged ones that take part in a call. */
export function fnsOf(data: Data, id: string): FnBox[] {
  const m = data.mods[id];
  const out: FnBox[] = m.fns.map((f, index) => ({ name: f.name, kind: f.kind, docs: !!f.docs_only, index }));
  const have = new Set(out.map((f) => f.name));
  const add = (mod: string | null, fn: string) => {
    if (mod !== id || have.has(fn)) return;
    have.add(fn);
    out.push({ name: fn, kind: "same", docs: false, index: -1 });
  };
  for (const c of allCalls(data)) {
    add(c.a, c.fa);
    add(c.b, c.fb);
  }
  // steps of a flow are drawn too, so the path can be followed on the map
  for (const f of data.flows ?? []) for (const s of [...f.before, ...f.now]) add(s.m, s.fn);
  return out;
}

export function modHidden(mode: Mode, status: Status) {
  return (mode === "before" && status === "new") || (mode === "now" && status === "gone");
}
export function fnHidden(mode: Mode, kind: FnKind | "same") {
  return (mode === "before" && kind === "new") || (mode === "now" && kind === "gone");
}
export function callHidden(mode: Mode, when: Call["when"]) {
  return (mode === "before" && when === "now") || (mode === "now" && when === "before");
}

/** A module whose only edits are comments or docstrings. */
export function quiet(m: Mod) {
  return m.status === "changed" && m.fns.length > 0 && m.fns.every((f) => f.docs_only);
}

export function tally(mods: Mod[]) {
  const c = { added: 0, removed: 0, changed: 0, docs: 0 };
  for (const m of mods)
    for (const f of m.fns) {
      if (f.docs_only) c.docs++;
      else if (f.kind === "new") c.added++;
      else if (f.kind === "gone") c.removed++;
      else c.changed++;
    }
  return c;
}

export function packages(data: Data) {
  const out = new Map<string, string[]>();
  for (const [id, m] of Object.entries(data.mods)) if (m.group) out.set(m.group, [...(out.get(m.group) ?? []), id]);
  return out;
}

/** One computed line about a package, such as "signals deleted, listeners new". */
export function pkgLine(data: Data, ids: string[]) {
  const mods = ids.map((id) => data.mods[id]);
  const by = (s: Status) => mods.filter((m) => m.status === s);
  const n = (k: number, word: string) => `${k} module${k === 1 ? "" : "s"} ${word}`;
  if (by("new").length === mods.length) return `new package, ${mods.length} module${mods.length === 1 ? "" : "s"}`;
  const named = [...by("gone").map((m) => `${m.leaf} deleted`), ...by("new").map((m) => `${m.leaf} new`)];
  const parts = named.length && named.length <= 2 ? named : [by("gone").length && n(by("gone").length, "deleted"), by("new").length && n(by("new").length, "new")];
  const changed = by("changed").length;
  if (changed) parts.push(n(changed, "changed"));
  return parts.filter(Boolean).join(", ") || "not edited";
}

export interface VNode {
  id: string;
  kind: "pkg" | "mod" | "fn";
  label: string;
  open: boolean;
  children: VNode[];
}

/** What is on the map for a set of opened boxes. Everything from both sides is included, so the layout is shared. */
export function tree(data: Data, open: Set<string>): VNode[] {
  const mod = (id: string): VNode => {
    const m = data.mods[id];
    const isOpen = open.has(id) && fnsOf(data, id).length > 0;
    return {
      id,
      kind: "mod",
      label: m.group ? m.leaf : m.name,
      open: isOpen,
      children: isOpen ? fnsOf(data, id).map((f) => ({ id: fnId(id, f.name), kind: "fn", label: f.name, open: false, children: [] })) : [],
    };
  };
  const out: VNode[] = [];
  const seen = new Set<string>();
  for (const id of Object.keys(data.mods).sort()) {
    const g = data.mods[id].group;
    if (!g) out.push(mod(id));
    else if (!seen.has(g)) {
      seen.add(g);
      const isOpen = open.has(pkgId(g));
      const kids = Object.keys(data.mods).filter((k) => data.mods[k].group === g).sort();
      out.push({ id: pkgId(g), kind: "pkg", label: g, open: isOpen, children: isOpen ? kids.map(mod) : [] });
    }
  }
  return out;
}

/** The box that stands for a function right now: itself, its module, or its package. */
export function rep(data: Data, open: Set<string>, modId: string, fn: string) {
  const m = data.mods[modId];
  if (m.group && !open.has(pkgId(m.group))) return pkgId(m.group);
  if (!open.has(modId) || fnsOf(data, modId).length === 0) return modId;
  return fnId(modId, fn);
}

export interface Arrow {
  id: string;
  s: string;
  t: string;
  added: number;
  gone: number;
  kept: number;
  /** how many of the calls were linked by method name only */
  guessed: number;
  calls: Call[];
}

/** Calls rolled up to the boxes that are on the map. */
export function arrows(data: Data, open: Set<string>, mode: Mode): Arrow[] {
  const out = new Map<string, Arrow>();
  for (const c of allCalls(data)) {
    if (callHidden(mode, c.when)) continue;
    const s = rep(data, open, c.a, c.fa);
    const t = rep(data, open, c.b, c.fb);
    if (s === t) continue;
    const id = `${s}>${t}`;
    const a = out.get(id) ?? { id, s, t, added: 0, gone: 0, kept: 0, guessed: 0, calls: [] };
    if (c.when === "now") a.added++;
    else if (c.when === "before") a.gone++;
    else a.kept++;
    if (c.guess) a.guessed++;
    a.calls.push(c);
    out.set(id, a);
  }
  return [...out.values()].sort((x, y) => x.id.localeCompare(y.id));
}

/** Boxes that must be open for a module, or one of its functions, to be on the map. */
export function reveal(data: Data, modId: string, fn: boolean): string[] {
  const g = data.mods[modId]?.group;
  return [...(g ? [pkgId(g)] : []), ...(fn ? [modId] : [])];
}

export interface Part {
  label: string;
  mods: string[];
}

/** Changed modules joined by a new or removed call belong to one part of the change. */
export function parts(data: Data): Part[] {
  const root = new Map<string, string>();
  const find = (x: string): string => {
    if (!root.has(x)) root.set(x, x);
    return root.get(x) === x ? x : find(root.get(x)!);
  };
  for (const e of Object.values(data.edges)) if (e.when !== "both") root.set(find(e.a), find(e.b));
  const groups = new Map<string, string[]>();
  for (const id of [...root.keys()].sort()) groups.set(find(id), [...(groups.get(find(id)) ?? []), id]);
  const name = (ids: string[]) => {
    const names = [...new Set(ids.map((id) => data.mods[id].group ?? data.mods[id].name))];
    return names.slice(0, 3).join(" + ") + (names.length > 3 ? ` + ${names.length - 3} more` : "");
  };
  const out = [...groups.values()].filter((ids) => ids.length > 1).map((ids) => ({ label: name(ids), mods: ids }));
  const used = new Set(out.flatMap((p) => p.mods));
  const rest = Object.keys(data.mods).filter((id) => data.mods[id].status !== "other" && !used.has(id));
  if (rest.length) out.push({ label: "separate edits", mods: rest });
  return out.sort((a, b) => (a.label === "separate edits" ? 1 : b.label === "separate edits" ? -1 : b.mods.length - a.mods.length));
}

/** Every function worth reading, in the order Previous and Next walk through them. */
export function changedFns(data: Data): { id: string; index: number }[] {
  return Object.entries(data.mods).flatMap(([id, m]) => m.fns.flatMap((f, index) => (f.docs_only ? [] : [{ id, index }])));
}

/** What a closed package shows: the status that dominates inside it. */
export function pkgStatus(mods: Mod[]): Status {
  const all = (s: Status) => mods.every((m) => m.status === s);
  if (all("new")) return "new";
  if (all("gone")) return "gone";
  const c = tally(mods);
  const newer = c.added + mods.filter((m) => m.status === "new").length;
  const older = c.removed + mods.filter((m) => m.status === "gone").length;
  const edited = c.changed + mods.filter((m) => m.status === "changed" && !quiet(m)).length;
  if (!newer && !older && !edited) return "other";
  return newer > older && newer >= edited ? "new" : older > newer && older >= edited ? "gone" : "changed";
}
