import { useEffect, useRef, useState } from "react";
import { classOf, clsId, fnId, isCls, isFn, parseCls, parseFn } from "./model";
import type { Data, Mod, View } from "./types";

/*
 * Live watch. Box ids (n0, n1, ...) change between builds, so everything kept across builds is kept
 * under the module's file (or "~name" for a box without one) and the function's name.
 */

export const stable = (m: Mod) => encodeURIComponent(m.file ?? `~${m.name}`);
export const idOf = (data: Data, token: string) => Object.keys(data.mods).find((id) => stable(data.mods[id]) === token) ?? null;

/** The parts of a key that are box ids: "p:group" and "flow:label" name no module. */
function mapKey(key: string, one: (id: string) => string | null): string | null {
  if (/^(flow|e|part):/.test(key)) return key;
  const lead = key.startsWith("l:") ? "l:" : "";
  const parts = key.slice(lead.length).split(">");
  const out = parts.map((p) => {
    if (p.startsWith("p:") || p.startsWith("part:")) return p;
    if (isFn(p) || isCls(p)) {
      const { mod, fn } = parseFn(p);
      const to = one(mod);
      return to === null ? null : `${p[0]}:${to}:${fn}`;
    }
    return one(p);
  });
  return out.includes(null) ? null : lead + out.join(">");
}

export const encodeKey = (data: Data, key: string) => mapKey(key, (id) => (data.mods[id] ? stable(data.mods[id]) : null)) ?? key;
export const decodeKey = (data: Data, key: string) => mapKey(key, (token) => idOf(data, token));

/** The same box in the next build, or null when it is gone. */
export const carry = (from: Data, to: Data, id: string) => decodeKey(to, encodeKey(from, id));

/** Where the reader was, in the next build's ids. A function that is gone falls back to its module. */
export function carryView(from: Data, to: Data, view: View): View {
  const mod = (id: string) => carry(from, to, id);
  switch (view.kind) {
    case "mod": {
      const id = mod(view.id);
      return id ? { kind: "mod", id } : { kind: "overview" };
    }
    case "cls": {
      const id = mod(view.id);
      return id ? { kind: "cls", id, name: view.name } : { kind: "overview" };
    }
    case "fn": {
      const id = mod(view.id);
      const name = from.mods[view.id]?.fns[view.index]?.name;
      if (!id) return { kind: "overview" };
      const index = to.mods[id].fns.findIndex((f) => f.name === name);
      return index >= 0 ? { kind: "fn", id, index } : { kind: "mod", id };
    }
    case "link": {
      const id = carry(from, to, view.id);
      return id ? { kind: "link", id } : { kind: "overview" };
    }
    case "flow": {
      // the same flow by its label, and the same stop by the function it is on
      const was = from.flows?.[view.index];
      const index = (to.flows ?? []).findIndex((f) => f.label === was?.label);
      if (index < 0) return { kind: "flows" };
      const name = (s: { id?: string; mod: string; fn: string }) => s.id ?? `${s.mod}:${s.fn}`;
      const step = view.stop ? was?.[view.stop.side][view.stop.n - 1] : undefined;
      const n = step && view.stop ? to.flows![index][view.stop.side].findIndex((s) => name(s) === name(step)) : -1;
      return { kind: "flow", index, ...(n >= 0 && view.stop ? { stop: { side: view.stop.side, n: n + 1 } } : {}) };
    }
    default:
      return view;
  }
}

export type Link = { kind: "live" } | { kind: "problem"; message: string } | { kind: "lost" };

/** The data of a page made by `changemap --watch`: swapped in place whenever the server rebuilds. */
export function useLive(first: Data): { data: Data; link: Link | null } {
  const on = !!first.watch?.live || !!first.watch?.plan;
  const [data, setData] = useState(first);
  const [link, setLink] = useState<Link>({ kind: "live" });
  const version = useRef(first.watch?.version ?? 0);
  useEffect(() => {
    if (!on) return;
    const events = new EventSource(`/events?since=${version.current}`);
    let dropped = false;
    const pull = async () => {
      try {
        const next: Data = await (await fetch("/data.json", { cache: "no-store" })).json();
        if ((next.watch?.version ?? 0) > version.current) {
          version.current = next.watch!.version;
          setData(next);
        }
        setLink({ kind: "live" });
      } catch {
        setLink({ kind: "lost" });
      }
    };
    events.addEventListener("build", () => void pull());
    events.addEventListener("problem", (e) => {
      try {
        setLink({ kind: "problem", message: JSON.parse((e as MessageEvent<string>).data).message });
      } catch {
        setLink({ kind: "problem", message: "The last rebuild failed." });
      }
    });
    events.onopen = () => {
      // after a drop, anything built meanwhile is fetched at once
      if (dropped) void pull();
      dropped = false;
    };
    events.onerror = () => {
      dropped = true;
      setLink({ kind: "lost" });
    };
    return () => events.close();
  }, [on]);
  return { data, link: on ? link : null };
}

/** "new" and "changed" are for a plan: what the agent added or changed since the answers were last sent. */
export type Mark = "fresh" | "earlier" | "new" | "changed";

/** What changed during this visit, by build: a function or module changed in build 3 is "just changed" while build 3 is the latest. */
export type Trail = Map<string, number>;

const markKey = (data: Data, id: string, fn?: string) => `${stable(data.mods[id])}\u0000${fn ?? ""}`;

/** Adds what the data's latest build changed. Pass the same data twice and nothing is added. */
export function addFresh(trail: Trail, data: Data): Trail {
  const f = data.watch?.fresh;
  const out = new Map(trail);
  if (!f) return out;
  for (const id of f.mods) if (data.mods[id]) out.set(markKey(data, id), data.watch!.version);
  for (const [id, fn] of f.fns) if (data.mods[id]) out.set(markKey(data, id, fn), data.watch!.version);
  return out;
}

/** The mark on every box of the map: its own, and for a closed package or class the strongest inside it. */
export function marks(data: Data, trail: Trail): Map<string, Mark> {
  const out = new Map<string, Mark>();
  const now = data.watch?.version;
  const put = (id: string, v: number | undefined) => {
    if (v === undefined) return;
    const m: Mark = v === now ? "fresh" : "earlier";
    if (out.get(id) !== "fresh") out.set(id, m);
  };
  for (const [id, m] of Object.entries(data.mods)) {
    put(id, trail.get(markKey(data, id)));
    if (m.group) put("p:" + m.group, trail.get(markKey(data, id)));
    for (const f of m.fns) {
      const v = trail.get(markKey(data, id, f.name));
      put(fnId(id, f.name), v);
      if (m.group) put("p:" + m.group, v);
      const c = classOf(f.name);
      if (c) put(clsId(id, c), v);
    }
  }
  return out;
}

/** The reader opened this box: its mark goes away until it changes again. */
export function clearMark(trail: Trail, data: Data, id: string): Trail {
  let box: string[];
  if (isFn(id)) {
    const { mod, fn } = parseFn(id);
    box = [markKey(data, mod, fn)];
  } else if (isCls(id)) {
    const { mod, cls } = parseCls(id);
    box = data.mods[mod].fns.filter((f) => classOf(f.name) === cls).map((f) => markKey(data, mod, f.name));
  } else if (data.mods[id]) box = [markKey(data, id)];
  else return trail;
  if (!box.some((k) => trail.has(k))) return trail;
  const out = new Map(trail);
  for (const k of box) out.delete(k);
  return out;
}
