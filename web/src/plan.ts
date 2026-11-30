import type { BuiltGroup, Data, Mod, View } from "./types";

const file = (m: Mod) => m.file ?? m.name;

export function linkWords(d: Data, id: string) {
  const l = d.edges[id];
  const [a, b] = [file(d.mods[l.a]), file(d.mods[l.b])];
  return l.when === "before" ? `${a} stops calling ${b}` : l.when === "both" ? `${a} calls ${b} (today and after)` : `${a} calls ${b}`;
}

/* Plan against built */

export interface Thing {
  kind: "module" | "function" | "variable" | "link" | "entry";
  title: string;
  view: View;
  /** the module it is in, where the link starts, or the module that handles the entry point; null when an entry point has none */
  mod: string | null;
  fn?: string;
  /** where a link ends */
  to?: string;
  /** built without being planned: what happened to it, when it was not added. "Built" alone would be wrong for a thing that was deleted. */
  how?: "deleted" | "edited" | "removed";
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
    sort(m, {
      kind: "module",
      title: file(m),
      view: { kind: "mod", id },
      mod: id,
      ...(m.unplanned && m.status !== "new" ? { how: m.status === "gone" ? ("deleted" as const) : ("edited" as const) } : {}),
    });
    m.fns.forEach((f, index) =>
      sort(f, {
        kind: f.var ? "variable" : "function",
        title: `${f.name} in ${file(m)}`,
        view: { kind: "fn", id, index },
        mod: id,
        fn: f.name,
        ...(f.unplanned && f.kind !== "new" ? { how: f.kind === "gone" ? ("deleted" as const) : ("edited" as const) } : {}),
      }),
    );
  }
  for (const e of d.plan?.entries ?? [])
    sort(e, {
      kind: "entry",
      title: e.label,
      view: { kind: "entry", label: e.label },
      mod: e.module_id && d.mods[e.module_id] ? e.module_id : null,
      ...(e.unplanned && e.status !== "added" ? { how: e.status === "removed" ? ("removed" as const) : ("edited" as const) } : {}),
    });
  for (const [id, l] of Object.entries(d.edges)) sort(l, { kind: "link", title: linkWords(d, id).replace(/ \(today and after\)/, ""), view: { kind: "mod", id: l.a }, mod: l.a, to: l.b });
  return out;
}

export const BUILT_WORD: Record<BuiltGroup, string> = { built: "Planned and built", missing: "Planned, not found in the code", unplanned: "Built, never planned" };
