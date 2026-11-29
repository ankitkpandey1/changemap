import { useMemo } from "react";
import { storeKey, useStored, type Flag, type Flags, type Verdict } from "./flags";
import { fnId, pkgId } from "./model";
import type { BuiltGroup, Data, Fn, Link, Mod, View } from "./types";

/*
 * A plan on the page is the plan data plus the reader's edits. Edits are kept as a list and
 * played again on the data as it came, so Undo and Redo only move an edit between two lists.
 */

export type Edit = { say: string } & (
  | { t: "rename-mod"; id: string; to: string }
  | { t: "rename-fn"; id: string; from: string; to: string }
  | { t: "del-mod"; id: string }
  | { t: "del-fn"; id: string; name: string }
  | { t: "add-fn"; id: string; name: string }
  | { t: "add-mod"; id: string; file: string; group: string; why: string; step: number }
  | { t: "set-status"; id: string; status: "changed" | "gone" | "other"; why: string; step: number }
  | { t: "add-link"; a: string; b: string }
  | { t: "del-link"; a: string; b: string }
  /** answers given in one go: for each item its answer before and after (null: none) */
  | { t: "answers"; changes: { key: string; before: Flag | null; after: Flag | null }[] }
);

const file = (m: Mod) => m.file ?? m.name;
/** The module's short name: its file name, or for a package's own file (`index.js`, `__init__.py`) its folder's. */
const stem = (path: string) => {
  const parts = path.split("/");
  const name = parts[parts.length - 1].replace(/\.[^.]*$/, "");
  return (name === "index" || name === "__init__") && parts.length > 1 ? parts[parts.length - 2] : name;
};

function place(m: Mod, path: string, group: string | null) {
  m.file = path;
  m.group = group;
  m.leaf = stem(path);
  m.name = (group ? group.split("/").pop() + "." : "") + m.leaf;
}

const blank = (name: string, sig?: string): Fn => ({ name, sig, kind: "new", route: null, main: false, before: null, now: null, bline: null, hline: null, cb: [], ch: [] });

const edgeOf = (d: Data, a: string, b: string) => Object.entries(d.edges).find(([, e]) => e.a === a && e.b === b);

function step(d: Data, e: Edit) {
  const m = "id" in e ? d.mods[e.id] : undefined;
  switch (e.t) {
    case "rename-mod": {
      const dir = file(m!).includes("/") ? file(m!).slice(0, file(m!).lastIndexOf("/") + 1) : "";
      place(m!, dir + e.to, m!.group);
      break;
    }
    case "rename-fn": {
      const f = m!.fns.find((x) => x.name === e.from);
      if (f) [f.name, f.sig] = [e.to, f.sig?.replace(e.from, e.to)];
      break;
    }
    case "del-mod":
      delete d.mods[e.id];
      for (const [id, l] of Object.entries(d.edges)) if (l.a === e.id || l.b === e.id) delete d.edges[id];
      d.plan!.entries = d.plan!.entries.filter((x) => x.module_id !== e.id);
      break;
    case "del-fn":
      m!.fns = m!.fns.filter((f) => f.name !== e.name);
      break;
    case "add-fn":
      m!.fns.push(blank(e.name));
      break;
    case "add-mod": {
      const mod: Mod = { name: "", leaf: "", group: null, file: null, status: "new", fns: [], consts: [], planned: true, why: e.why, step: e.step };
      place(mod, e.group ? `${e.group}/${e.file}` : e.file, e.group || null);
      d.mods[e.id] = mod;
      break;
    }
    case "set-status":
      Object.assign(m!, { status: e.status, planned: e.status !== "other", why: e.why || m!.why, step: e.step });
      break;
    case "add-link": {
      const had = edgeOf(d, e.a, e.b);
      if (!had) d.edges[`x:${e.a}>${e.b}`] = { a: e.a, b: e.b, when: "now", first: false, before: [], now: [], planned: true } as Link;
      else Object.assign(had[1], { when: had[1].when === "before" ? "both" : had[1].when, planned: true });
      break;
    }
    case "del-link": {
      const had = edgeOf(d, e.a, e.b);
      if (!had) break;
      if (had[1].when === "now") delete d.edges[had[0]];
      else Object.assign(had[1], { when: "before", planned: true });
      break;
    }
  }
}

export function applyEdits(base: Data, edits: Edit[]): Data {
  if (!edits.length) return base;
  const d = structuredClone(base);
  for (const e of edits) step(d, e);
  const mods = Object.values(d.mods).filter((m) => m.planned);
  d.counts = { new: mods.filter((m) => m.status === "new").length, gone: mods.filter((m) => m.status === "gone").length, changed: mods.filter((m) => m.status === "changed").length };
  d.plan!.steps = [...new Set([...d.plan!.steps, ...mods.map((m) => m.step ?? 1)])].sort((a, b) => a - b);
  return d;
}

export interface PlanEdits {
  /** the plan with the edits played on it; the data as it came when there are none */
  data: Data;
  done: Edit[];
  canRedo: boolean;
  push: (e: Edit) => void;
  undo: () => void;
  redo: () => void;
}

export function usePlanEdits(base: Data, flags: Flags): PlanEdits {
  const [state, save] = useStored<{ done: Edit[]; undone: Edit[] }>(`${storeKey(base)}:edits`, { done: [], undone: [] });
  const data = useMemo(() => (base.plan ? applyEdits(base, state.done) : base), [base, state.done]);
  // an answer goes with the function when it is renamed, and back when the rename is undone
  const moveAnswer = (e: Edit, forward: boolean) => {
    if (e.t === "answers") {
      // an item the reader has answered differently since is left as they last answered it
      const [from, to] = forward ? (["before", "after"] as const) : (["after", "before"] as const);
      const same = (a: Flag | null | undefined, b: Flag | null) => JSON.stringify(a ?? null) === JSON.stringify(b);
      flags.restore(e.changes.filter((c) => same(flags.get(c.key), c[from])).map((c): [string, Flag | null] => [c.key, c[to]]));
      return;
    }
    if (e.t !== "rename-fn") return;
    const [from, to] = forward ? [e.from, e.to] : [e.to, e.from];
    flags.rekey(fnId(e.id, from), fnId(e.id, to));
  };
  return {
    data,
    done: state.done,
    canRedo: state.undone.length > 0,
    push: (e) => {
      save({ done: [...state.done, e], undone: [] });
      moveAnswer(e, true);
    },
    undo: () => {
      const e = state.done[state.done.length - 1];
      if (!e) return;
      save({ done: state.done.slice(0, -1), undone: [...state.undone, e] });
      moveAnswer(e, false);
    },
    redo: () => {
      const e = state.undone[state.undone.length - 1];
      if (!e) return;
      save({ done: [...state.done, e], undone: state.undone.slice(0, -1) });
      moveAnswer(e, true);
    },
  };
}

/** The edits, each with the sentence the answers list shows. */
export const say = {
  renameMod: (d: Data, id: string, to: string): Edit => ({ t: "rename-mod", id, to, say: `Renamed module ${file(d.mods[id])} to ${to}` }),
  renameFn: (d: Data, id: string, from: string, to: string): Edit => ({ t: "rename-fn", id, from, to, say: `Renamed function ${from} to ${to} in ${file(d.mods[id])}` }),
  delMod: (d: Data, id: string): Edit => ({ t: "del-mod", id, say: `Deleted module ${file(d.mods[id])} from the plan` }),
  delFn: (d: Data, id: string, name: string): Edit => ({ t: "del-fn", id, name, say: `Deleted function ${name} from ${file(d.mods[id])}` }),
  addFn: (d: Data, id: string, name: string): Edit => ({ t: "add-fn", id, name, say: `Added function ${name} to ${file(d.mods[id])}` }),
  addMod: (id: string, path: string, group: string, why: string, step: number): Edit => ({
    t: "add-mod",
    id,
    file: path,
    group,
    why,
    step,
    say: `Added module ${group ? group + "/" : ""}${path} at step ${step}${why ? `: ${why}` : ""}`,
  }),
  setStatus: (d: Data, id: string, status: "changed" | "gone" | "other", why: string, step: number): Edit => ({
    t: "set-status",
    id,
    status,
    why,
    step,
    say: status === "other" ? `Took ${file(d.mods[id])} out of the plan` : `Marked ${file(d.mods[id])} ${status === "gone" ? "to delete" : "to change"}${why ? `: ${why}` : ""}`,
  }),
  addLink: (d: Data, a: string, b: string): Edit => ({ t: "add-link", a, b, say: `Added a link: ${file(d.mods[a])} calls ${file(d.mods[b])}` }),
  acceptAll: (items: Item[], flags: Flags): Edit => {
    const changes = items.map((i) => ({ key: i.key, before: flags.get(i.key) ?? null, after: flagOf(i, flags, { verdict: "accept" }) }));
    return { t: "answers", changes, say: `Accepted ${changes.length} items that had no answer` };
  },
  delLink: (d: Data, a: string, b: string): Edit => ({ t: "del-link", a, b, say: `Removed the link ${file(d.mods[a])} to ${file(d.mods[b])}` }),
};

/** A module id no other module has: edits only grow, so the count of added modules never repeats. */
export const freshId = (done: Edit[]) => `u${done.filter((e) => e.t === "add-mod").length + 1}`;

/* Answering */

export type Kind = "package" | "module" | "function" | "link" | "entry";

/** One thing the reader is asked to answer. */
export interface Item {
  key: string;
  kind: Kind;
  title: string;
  view: View;
}

export const linkKey = (a: string, b: string) => `l:${a}>${b}`;
export const entryKey = (label: string) => `e:${label}`;

export function linkWords(d: Data, id: string) {
  const l = d.edges[id];
  const [a, b] = [file(d.mods[l.a]), file(d.mods[l.b])];
  return l.when === "before" ? `${a} stops calling ${b}` : l.when === "both" ? `${a} calls ${b} (today and after)` : `${a} calls ${b}`;
}

/** Every planned package, module, function, link and entry, in the order the map reads. */
export function planItems(d: Data): Item[] {
  const mods = Object.entries(d.mods).filter(([, m]) => m.planned);
  const groups = [...new Set(mods.flatMap(([, m]) => (m.group ? [m.group] : [])))].sort();
  return [
    ...groups.map((g): Item => ({ key: pkgId(g), kind: "package", title: g, view: { kind: "pkg", group: g } })),
    ...mods.map(([id, m]): Item => ({ key: id, kind: "module", title: file(m), view: { kind: "mod", id } })),
    ...mods.flatMap(([id, m]) =>
      m.fns.flatMap((f, index): Item[] => (f.unplanned ? [] : [{ key: fnId(id, f.name), kind: "function", title: `${f.name} in ${file(m)}`, view: { kind: "fn", id, index } }])),
    ),
    ...Object.entries(d.edges).flatMap(([id, l]): Item[] => (l.planned && !l.unplanned ? [{ key: linkKey(l.a, l.b), kind: "link", title: linkWords(d, id), view: { kind: "mod", id: l.a } }] : [])),
    ...d.plan!.entries.filter((e) => !e.unplanned).map((e): Item => ({ key: entryKey(e.label), kind: "entry", title: e.label, view: { kind: "entry", label: e.label } })),
  ];
}

export const VERDICT: Record<Verdict, string> = { accept: "Accepted", reject: "Rejected", ask: "Question" };

export function answerCounts(items: Item[], flags: Flags) {
  const answered = items.filter((i) => flags.get(i.key)?.verdict).length;
  return { answered, total: items.length };
}

export const flagOf = (item: Item, flags: Flags, patch: Partial<Flag>): Flag => ({ key: item.key, title: item.title, where: item.kind, note: "", ...flags.get(item.key), ...patch });

/* Giving the plan back */

const cell = (s: string) => s.replace(/\|/g, "\\|").replace(/\s*\n\s*/g, " ");

const STATUS = { new: "new", gone: "deleted", changed: "changed", other: "changed" } as const;

/** The plan in the shape of the plan file, so the AI that wrote it can plan again from it. */
export function planFile(d: Data) {
  const p = d.plan!;
  return {
    version: 1,
    source: "planned",
    title: p.title,
    base_sha: p.base_sha,
    note: p.note,
    entries: p.entries.flatMap((e) =>
      !e.unplanned && e.module_id && d.mods[e.module_id] ? [{ label: e.label, kind: e.kind, status: e.status, module: file(d.mods[e.module_id]), step: e.step, why: e.why }] : [],
    ),
    modules: Object.values(d.mods)
      .filter((m) => m.planned && !m.unplanned)
      .map((m) => ({
        path: file(m),
        ...(m.group ? { group: m.group } : {}),
        status: STATUS[m.status],
        step: m.step ?? 1,
        why: m.why ?? "",
        functions: m.fns.filter((f) => !f.unplanned).map((f) => f.sig ?? `${f.name}()`),
      })),
    // a link the plan removes or keeps says so; a plain link is one to add
    links: Object.values(d.edges)
      .filter((l) => l.planned && !l.unplanned)
      .map((l) => ({ from: file(d.mods[l.a]), to: file(d.mods[l.b]), ...(l.when === "before" ? { status: "removed" } : l.when === "both" ? { status: "kept" } : {}) })),
  };
}

export function planMarkdown(d: Data, items: Item[], flags: Flags, edits: Edit[]) {
  const { answered, total } = answerCounts(items, flags);
  const rows = items.map((i) => {
    const f = flags.get(i.key);
    return `| ${i.kind} | ${cell(i.title)} | ${f?.verdict ? VERDICT[f.verdict] : "Not answered"} | ${cell(f?.note.trim() ?? "")} |`;
  });
  return [
    `# Plan review: ${d.plan!.title}`,
    "",
    `Plan base: ${d.plan!.base_sha}`,
    "",
    `The reader answered ${answered} of ${total} items. Accepted: keep it. Rejected: take it out. Question: answer it, then plan again. Not answered: no opinion.`,
    "",
    "## Answers",
    "",
    "| Kind | Item | Answer | Note |",
    "| --- | --- | --- | --- |",
    ...rows,
    "",
    "## What the reader changed in the plan",
    "",
    ...(edits.filter((e) => e.t !== "answers").length ? edits.filter((e) => e.t !== "answers").map((e) => `- ${e.say}.`) : ["Nothing. The plan below is the plan as it was written."]),
    "",
    "## The plan with those changes",
    "",
    "In the plan file format. Plan again from this, not from the original.",
    "",
    "```json",
    JSON.stringify(planFile(d), null, 2),
    "```",
    "",
  ].join("\n");
}

/* Plan against built */

export interface Thing {
  kind: "module" | "function" | "link" | "entry";
  title: string;
  view: View;
  /** the module it is in, where the link starts, or the module that handles the entry point; null when an entry point has none */
  mod: string | null;
  fn?: string;
  /** where a link ends */
  to?: string;
}

/** What was planned and built, planned and not found in the code, and built without being planned. */
export function builtSets(d: Data): Record<BuiltGroup, Thing[]> {
  const out: Record<BuiltGroup, Thing[]> = { built: [], missing: [], unplanned: [] };
  const sort = (x: { built?: "yes" | "no"; unplanned?: boolean }, thing: Thing) => {
    if (x.unplanned) out.unplanned.push(thing);
    else if (x.built === "yes") out.built.push(thing);
    else if (x.built === "no") out.missing.push(thing);
  };
  for (const [id, m] of Object.entries(d.mods)) {
    sort(m, { kind: "module", title: file(m), view: { kind: "mod", id }, mod: id });
    m.fns.forEach((f, index) => sort(f, { kind: "function", title: `${f.name} in ${file(m)}`, view: { kind: "fn", id, index }, mod: id, fn: f.name }));
  }
  for (const e of d.plan?.entries ?? []) sort(e, { kind: "entry", title: e.label, view: { kind: "entry", label: e.label }, mod: e.module_id && d.mods[e.module_id] ? e.module_id : null });
  for (const [id, l] of Object.entries(d.edges)) sort(l, { kind: "link", title: linkWords(d, id).replace(/ \(today and after\)/, ""), view: { kind: "mod", id: l.a }, mod: l.a, to: l.b });
  return out;
}

export const BUILT_WORD: Record<BuiltGroup, string> = { built: "Planned and built", missing: "Planned, not found in the code", unplanned: "Built, never planned" };

/** What the panel needs to answer and edit a plan. */
export interface PlanCtl {
  items: Item[];
  /** the "Edit the plan" switch */
  edit: boolean;
  edits: PlanEdits;
  /** the module a new link is being drawn from; the next module clicked is where it ends */
  linking: string | null;
  setLinking: (id: string | null) => void;
}
