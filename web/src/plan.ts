import type { Flag, Flags, Verdict } from "./flags";
import { fnId, pkgId } from "./model";
import type { BuiltGroup, Data, Mod, View } from "./types";

const file = (m: Mod) => m.file ?? m.name;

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

export function planMarkdown(d: Data, items: Item[], flags: Flags) {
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

/** What the panel needs to answer a plan. */
export interface PlanCtl {
  items: Item[];
}
