import { BY_PART, isPartBox } from "./lens";
import { partArrows, partName, partRep, partsTree } from "./parts";
import type { Built, Data, Fn, FnKind, Link, Mod, Mode, Status } from "./types";

/**
 * Ids on the map: a package is "p:name", a module keeps its data id, a class is "c:module:Class"
 * and a function is "f:module:name".
 */
export const pkgId = (group: string) => "p:" + group;
export const fnId = (mod: string, fn: string) => `f:${mod}:${fn}`;
export const clsId = (mod: string, cls: string) => `c:${mod}:${cls}`;
export const isPkg = (id: string) => id.startsWith("p:");
export const isFn = (id: string) => id.startsWith("f:");
export const isCls = (id: string) => id.startsWith("c:");
export function parseFn(id: string): { mod: string; fn: string } {
  const i = id.indexOf(":", 2);
  return { mod: id.slice(2, i), fn: id.slice(i + 1) };
}
export function parseCls(id: string): { mod: string; cls: string } {
  const { mod, fn } = parseFn(id);
  return { mod, cls: fn };
}
/** The module a function or class box belongs to; null for packages and modules. */
export const homeOf = (id: string) => (isFn(id) ? parseFn(id).mod : isCls(id) ? parseCls(id).mod : null);

export interface Call {
  a: string;
  fa: string;
  b: string;
  fb: string;
  when: "before" | "now" | "both";
  /** linked by method name only */
  guess: boolean;
  /** the caller only names the callee (a table, a callback); it does not call it there */
  ref: boolean;
  /** `fb` is a changed variable, and `fa` uses it: reads it or writes it. No call is made. */
  use?: boolean;
  /** by part: the functions that are not edited, which the call runs through */
  via?: string[];
  /** the plan claims this call or link; a link between two files that names no functions has `fa` and `fb` "" */
  planned?: boolean;
  built?: Built;
  unplanned?: boolean;
}

/** The function of a call between modules, where the plan does not say which functions call each other. */
export const WHOLE = "";

const callCache = new WeakMap<Data, Call[]>();

/** Every known call between functions, with the side it exists on. */
export function allCalls(data: Data): Call[] {
  const hit = callCache.get(data);
  if (hit) return hit;
  const out: Call[] = [];
  // on a plan that is not yet built, every call is the plan's claim
  const claim = !!data.plan && !data.built;
  const add = (a: string, b: string, before: string[][], now: string[][], guessed: string[][] = [], refs: string[][] = [], uses: string[][] = [], from?: Link) => {
    const key = (p: string[]) => p.join("\u0000");
    const named = new Set(guessed.map(key));
    const refd = new Set(refs.map(key));
    const used = new Set(uses.map(key));
    const was = new Set(before.map(key));
    const is = new Set(now.map(key));
    for (const k of new Set([...was, ...is])) {
      const [fa, fb] = k.split("\u0000");
      out.push({
        a,
        fa,
        b,
        fb,
        when: was.has(k) && is.has(k) ? "both" : is.has(k) ? "now" : "before",
        guess: named.has(k),
        ref: refd.has(k),
        ...(used.has(k) ? { use: true } : {}),
        planned: claim || from?.planned,
        // a use is judged with its variable, never as a call that was or was not planned
        built: used.has(k) ? undefined : from?.built,
        unplanned: used.has(k) ? undefined : from?.unplanned,
      });
    }
  };
  for (const e of Object.values(data.edges)) {
    if (e.planned && !e.before.length && !e.now.length) out.push({ a: e.a, fa: WHOLE, b: e.b, fb: WHOLE, when: e.when, guess: false, ref: false, planned: true, built: e.built });
    else add(e.a, e.b, e.before, e.now, e.guessed, e.refs, e.uses, e);
  }
  // calls that stay inside one module are only recorded on the changed functions
  for (const [id, m] of Object.entries(data.mods)) {
    const inside = (list: string[], fn: string) =>
      list
        .map((c) => c.split(" · "))
        .filter(([mod]) => mod === m.name)
        .map(([, callee]) => [fn, callee]);
    const named = m.fns.flatMap((f) => inside(f.guessed ?? [], f.name));
    // a changed variable says who uses it: that is how a function of this module that was not edited is known to
    const users = (side: "used_before" | "used_now") =>
      m.fns.flatMap((v) =>
        (v[side] ?? [])
          .map((u) => u.split(" · "))
          .filter(([mod]) => mod === m.name)
          .map(([, user]) => [user, v.name]),
      );
    const [was, is] = [users("used_before"), users("used_now")];
    add(
      id,
      id,
      [...m.fns.flatMap((f) => inside(f.cb, f.name)), ...was],
      [...m.fns.flatMap((f) => inside(f.ch, f.name)), ...is],
      named,
      m.fns.flatMap((f) => inside(f.refs ?? [], f.name)),
      [...m.fns.flatMap((f) => inside(f.uses ?? [], f.name)), ...was, ...is],
    );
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
  /** a variable, not a function */
  var?: boolean;
}

const varCache = new WeakMap<Data, Map<string, Fn>>();
/** The changed variable of this name in a module, or null: a function, or nothing the change lists. */
export function varOf(data: Data, mod: string, name: string): Fn | null {
  let all = varCache.get(data);
  if (!all) {
    all = new Map();
    for (const [id, m] of Object.entries(data.mods)) for (const f of m.fns) if (f.var) all.set(`${id}\u0000${f.name}`, f);
    varCache.set(data, all);
  }
  return all.get(`${mod}\u0000${name}`) ?? null;
}
/** Whether the change lists any variable: only then do the words on the page speak of them. */
export function hasVars(data: Data) {
  varOf(data, "", "");
  return varCache.get(data)!.size > 0;
}

/** What is written after the name on the line a variable is set on: "= 0.2", ": int = 5", ": str". Long text is cut. */
function written(f: Fn, line: string | null, cut = 26): string {
  if (!line) return "";
  const own = f.name.slice(f.name.lastIndexOf(".") + 1);
  const at = line.indexOf(own);
  const rest = (at < 0 ? line : line.slice(at + own.length)).trim();
  return rest.length > cut ? rest.slice(0, cut - 1) + "…" : rest;
}
/** Only the value, when the line has one: what follows the first "=" that is not part of "==" or "=>". */
function valueIn(text: string): string | null {
  const m = /(?<![=!<>:+\-*/%&|^])=(?![=>])\s*(.+)$/.exec(text);
  return m ? m[1] : null;
}
/** A variable's change in a few words, for its box: "0.2 → 0.25", "= 30", "was "EUR"". */
export function valueOf(f: Fn, mode?: Mode): string {
  const [was, is] = [written(f, f.before), written(f, f.now)];
  // Before and Now show the one side: what it was, what it is
  if (mode === "before") return was;
  if (mode === "now") return is;
  if (f.kind === "new") return is;
  if (f.kind === "gone") return `was ${valueIn(was) ?? was}`;
  const [a, b] = [valueIn(was), valueIn(is)];
  // the first line reads the same on both sides (a later line changed, or the line moved): say it once
  if (was === is) return is;
  // the value is the same and something else on the line changed (its type, say): show the lines as written
  return a !== null && b !== null && a !== b ? `${a} → ${b}` : `${was} → ${is}`;
}

/** Where a function uses a changed variable: the file, the line and the code, from the variable's own lists. */
export function whereUsed(data: Data, c: Call): [string, number, string] | undefined {
  if (!c.use) return undefined;
  const v = data.mods[c.b]?.fns.find((f) => f.var && f.name === c.fb);
  if (!v) return undefined;
  const from = data.mods[c.a];
  // a function of a file that was not edited is listed under its own file's name, not under the box it is drawn in
  const mine = (u: string) => u.endsWith(` · ${c.fa}`) && (from.status === "other" || u === `${from.name} · ${c.fa}`);
  for (const [users, at] of [
    [v.used_now, v.at_now],
    [v.used_before, v.at_before],
  ] as const) {
    const i = (users ?? []).findIndex(mine);
    if (i >= 0 && at?.[i]?.[1]) return at[i];
  }
  return undefined;
}

const fnCache = new WeakMap<Data, Map<string, FnBox[]>>();

/** The functions drawn when a module is open: the changed ones, then unchanged ones that take part in a call. */
export function fnsOf(data: Data, id: string): FnBox[] {
  const per = fnCache.get(data) ?? new Map<string, FnBox[]>();
  fnCache.set(data, per);
  const hit = per.get(id);
  if (hit) return hit;
  const out = collectFns(data, id);
  per.set(id, out);
  return out;
}

function collectFns(data: Data, id: string): FnBox[] {
  const m = data.mods[id];
  const out: FnBox[] = m.fns.map((f, index) => ({ name: f.name, kind: f.kind, docs: !!f.docs_only, index, ...(f.var ? { var: true } : {}) }));
  const have = new Set(out.map((f) => f.name));
  const add = (mod: string | null, fn: string) => {
    if (mod !== id || fn === WHOLE || have.has(fn)) return;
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

/** A module with more functions than this draws its methods inside a box for each class. */
export const GROUP_AT = 12;

/** "Class.method" belongs to "Class"; a plain name belongs to no class. */
export function classOf(fn: string): string | null {
  const i = fn.lastIndexOf(".");
  return i > 0 ? fn.slice(0, i) : null;
}

/** The method name without its class, which is what the box inside a class shows. */
export const methodOf = (fn: string) => fn.slice(fn.lastIndexOf(".") + 1);

const classCache = new WeakMap<Data, Map<string, Map<string, FnBox[]>>>();

/** The classes of a module, in the order they first appear, with their functions. Empty when the module is small. */
export function classesOf(data: Data, id: string): Map<string, FnBox[]> {
  const per = classCache.get(data) ?? new Map<string, Map<string, FnBox[]>>();
  classCache.set(data, per);
  const hit = per.get(id);
  if (hit) return hit;
  const out = new Map<string, FnBox[]>();
  const fns = fnsOf(data, id);
  if (fns.length > GROUP_AT)
    for (const f of fns) {
      const c = classOf(f.name);
      if (c) out.set(c, [...(out.get(c) ?? []), f]);
    }
  per.set(id, out);
  return out;
}

/** Added, deleted and changed functions among boxes; comment-only edits and unedited functions are left out. */
export function fnTally(fns: FnBox[]) {
  const c = { added: 0, removed: 0, changed: 0 };
  for (const f of fns) {
    if (f.docs || f.kind === "same") continue;
    if (f.kind === "new") c.added++;
    else if (f.kind === "gone") c.removed++;
    else c.changed++;
  }
  return c;
}

/** What a closed class shows: the status that dominates inside it, as for a package. */
export function clsStatus(fns: FnBox[]): Status {
  if (fns.every((f) => f.kind === "new")) return "new";
  if (fns.every((f) => f.kind === "gone")) return "gone";
  const c = fnTally(fns);
  if (!c.added && !c.removed && !c.changed) return "other";
  return c.added > c.removed && c.added >= c.changed ? "new" : c.removed > c.added && c.removed >= c.changed ? "gone" : "changed";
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

/** How many changed things, said by kind: "3 functions", "2 variables", "3 functions and 2 variables". */
export function things(fns: number, vars: number, word = ""): string {
  const say = (k: number, one: string) => `${k.toLocaleString()} ${word}${k === 1 ? one : one + "s"}`;
  return [fns || !vars ? say(fns, "function") : "", vars ? say(vars, "variable") : ""].filter(Boolean).join(" and ");
}

export function tally(mods: Mod[]) {
  const c = { added: 0, removed: 0, changed: 0, docs: 0, vars: 0 };
  for (const m of mods)
    for (const f of m.fns) {
      if (f.var && !f.docs_only) c.vars++;
      if (f.docs_only) c.docs++;
      else if (f.kind === "new") c.added++;
      else if (f.kind === "gone") c.removed++;
      else c.changed++;
    }
  return c;
}

const packagesCache = new WeakMap<Data, Map<string, string[]>>();
/** The modules of each package. The answer is kept and shared: read it, do not change it. */
export function packages(data: Data) {
  const hit = packagesCache.get(data);
  if (hit) return hit;
  const out = new Map<string, string[]>();
  for (const [id, m] of Object.entries(data.mods)) if (m.group) (out.get(m.group) ?? out.set(m.group, []).get(m.group)!).push(id);
  packagesCache.set(data, out);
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

/** A package with more modules than this draws only the most edited ones, and any the reader opened. */
export const BIG_PKG = 40;
const SHOWN = 30;

/** How much of a module was edited: more means it is drawn first in a big package. */
const weight = (m: Mod) => m.fns.filter((f) => !f.docs_only).length + (m.status === "other" ? 0 : 1);

/** The modules of a package, the most edited first when the package is big. */
export function ranked(data: Data, ids: string[]): string[] {
  if (ids.length <= BIG_PKG) return ids;
  return [...ids].sort((a, b) => weight(data.mods[b]) - weight(data.mods[a]) || data.mods[a].name.localeCompare(data.mods[b].name));
}

const shownCache = new WeakMap<Data, WeakMap<Set<string>, Set<string>>>();

/** The modules that get a box of their own while their package is open. Every module of a small package does. */
function shownMods(data: Data, open: Set<string>): Set<string> {
  const per = shownCache.get(data) ?? new WeakMap<Set<string>, Set<string>>();
  shownCache.set(data, per);
  const hit = per.get(open);
  if (hit) return hit;
  const out = new Set<string>();
  for (const ids of packages(data).values()) {
    const top = ids.length <= BIG_PKG ? ids : ranked(data, ids).slice(0, SHOWN);
    top.forEach((id) => out.add(id));
    ids.filter((id) => open.has(id)).forEach((id) => out.add(id));
  }
  per.set(open, out);
  return out;
}

/** How many modules of an open package are drawn, and how many it has. */
export function drawnIn(data: Data, open: Set<string>, group: string) {
  const ids = packages(data).get(group) ?? [];
  const shown = shownMods(data, open);
  return { drawn: ids.filter((id) => shown.has(id)).length, total: ids.length };
}

export interface VNode {
  id: string;
  kind: "part" | "pkg" | "mod" | "cls" | "fn";
  label: string;
  /** a function box says which module it is in, when it is drawn without its module; a variable box says its value */
  sub?: string;
  /** a variable, not a function */
  var?: boolean;
  open: boolean;
  children: VNode[];
  /** by part: a smaller part, drawn as a compact card in the grid below the layered picture */
  small?: boolean;
  /** by part: the folder a smaller part is grouped under */
  folder?: string;
  /** by part, when not every smaller part is drawn: how many there are, and how many in this one's folder */
  smallTotal?: number;
  folderTotal?: number;
}

/** What is on the map for a set of opened boxes. Everything from both sides is included, so the layout is shared. */
export function tree(data: Data, open: Set<string>): VNode[] {
  if (open.has(BY_PART)) return partsTree(data, open);
  const mod = (id: string): VNode => {
    const m = data.mods[id];
    const isOpen = open.has(id) && fnsOf(data, id).length > 0;
    return { id, kind: "mod", label: m.group ? m.leaf : m.name, open: isOpen, children: isOpen ? inside(id) : [] };
  };
  // functions and, in a big module, a box for each class, in the order they first appear
  const inside = (id: string): VNode[] => {
    const classes = classesOf(data, id);
    const out: VNode[] = [];
    const fn = (f: FnBox, short: boolean): VNode => ({
      id: fnId(id, f.name),
      kind: "fn",
      label: short ? methodOf(f.name) : f.name,
      open: false,
      children: [],
      ...(f.var ? { var: true, sub: valueOf(data.mods[id].fns[f.index]) } : {}),
    });
    for (const f of fnsOf(data, id)) {
      const c = classes.has(classOf(f.name) ?? "") ? classOf(f.name)! : null;
      if (!c) out.push(fn(f, false));
      else if (!out.some((n) => n.id === clsId(id, c))) {
        const cid = clsId(id, c);
        const isOpen = open.has(cid);
        out.push({ id: cid, kind: "cls", label: c, open: isOpen, children: isOpen ? classes.get(c)!.map((x) => fn(x, true)) : [] });
      }
    }
    return out;
  };
  const out: VNode[] = [];
  const seen = new Set<string>();
  for (const id of Object.keys(data.mods).sort()) {
    const g = data.mods[id].group;
    if (!g) out.push(mod(id));
    else if (!seen.has(g)) {
      seen.add(g);
      const isOpen = open.has(pkgId(g));
      const shown = shownMods(data, open);
      const kids = Object.keys(data.mods)
        .filter((k) => data.mods[k].group === g && shown.has(k))
        .sort();
      out.push({ id: pkgId(g), kind: "pkg", label: g, open: isOpen, children: isOpen ? kids.map(mod) : [] });
    }
  }
  return out;
}

/** The box that stands for a function right now: itself, its class, its module, or its package. */
export function rep(data: Data, open: Set<string>, modId: string, fn: string) {
  if (open.has(BY_PART)) return partRep(data, open, modId, fn);
  const m = data.mods[modId];
  if (m.group && (!open.has(pkgId(m.group)) || !shownMods(data, open).has(modId))) return pkgId(m.group);
  if (!open.has(modId) || fnsOf(data, modId).length === 0 || fn === WHOLE) return modId;
  const c = classOf(fn);
  if (c && classesOf(data, modId).has(c) && !open.has(clsId(modId, c))) return clsId(modId, c);
  return fnId(modId, fn);
}

/** The name a box goes by in words. */
export function boxName(data: Data, id: string) {
  return isPartBox(id) ? partName(data, id) : isPkg(id) ? id.slice(2) : isFn(id) ? parseFn(id).fn : isCls(id) ? parseCls(id).cls : data.mods[id].name;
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
  /** how many of the calls are only references */
  refs: number;
  /** how many of them are uses of a variable, which are no calls */
  uses: number;
  /** both ends are functions or classes of one module */
  inner: boolean;
  /** how many of the calls are links of the plan */
  planned: number;
  /** plan against built: calls found in the code, not found, and found but never planned */
  yes: number;
  no: number;
  extra: number;
  calls: Call[];
}

/** A package box and a box inside it. */
const holds = (data: Data, box: string, inner: string) => {
  const mod = isFn(inner) ? parseFn(inner).mod : isCls(inner) ? parseCls(inner).mod : inner;
  return isPkg(box) && !isPkg(inner) && data.mods[mod]?.group === box.slice(2);
};

const arrowCache = new WeakMap<Data, WeakMap<Set<string>, Map<Mode, Arrow[]>>>();
/**
 * Calls rolled up to the boxes that are on the map. The answer for one set of open boxes is kept: the page asks for it
 * many times in one drawing, and on a very large change working it out takes a good part of a second.
 * The list is shared, so read it and do not change it.
 */
export function arrows(data: Data, open: Set<string>, mode: Mode): Arrow[] {
  const byOpen = arrowCache.get(data) ?? arrowCache.set(data, new WeakMap()).get(data)!;
  const byMode = byOpen.get(open) ?? byOpen.set(open, new Map()).get(open)!;
  let made = byMode.get(mode);
  if (!made) byMode.set(mode, (made = rollUp(data, open, mode)));
  return made;
}

function rollUp(data: Data, open: Set<string>, mode: Mode): Arrow[] {
  if (open.has(BY_PART)) return partArrows(data, open, mode);
  const out = new Map<string, Arrow>();
  for (const c of allCalls(data)) {
    if (callHidden(mode, c.when)) continue;
    const s = rep(data, open, c.a, c.fa);
    const t = rep(data, open, c.b, c.fb);
    // a module that is not drawn stands for its package, which holds the boxes that are
    if (s === t || holds(data, s, t) || holds(data, t, s)) continue;
    const id = `${s}>${t}`;
    const a = out.get(id) ?? {
      id,
      s,
      t,
      added: 0,
      gone: 0,
      kept: 0,
      guessed: 0,
      refs: 0,
      uses: 0,
      planned: 0,
      yes: 0,
      no: 0,
      extra: 0,
      inner: homeOf(s) !== null && homeOf(s) === homeOf(t),
      calls: [],
    };
    if (c.when === "now") a.added++;
    else if (c.when === "before") a.gone++;
    else a.kept++;
    if (c.guess) a.guessed++;
    if (c.ref) a.refs++;
    if (c.use) a.uses++;
    if (c.planned) a.planned++;
    if (c.unplanned) a.extra++;
    else if (c.built === "yes") a.yes++;
    else if (c.built === "no") a.no++;
    a.calls.push(c);
    out.set(id, a);
  }
  return [...out.values()].sort((x, y) => x.id.localeCompare(y.id));
}

/** Boxes that must be open for a module, or one of its functions (given by name), to be on the map. */
export function reveal(data: Data, modId: string, fn: string | boolean): string[] {
  const g = data.mods[modId]?.group;
  const c = typeof fn === "string" ? classOf(fn) : null;
  return [...(g ? [pkgId(g)] : []), ...(fn ? [modId] : []), ...(c && classesOf(data, modId).has(c) ? [clsId(modId, c)] : [])];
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
