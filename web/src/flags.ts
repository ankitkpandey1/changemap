import { useCallback, useMemo, useState } from "react";
import { decodeKey, encodeKey } from "./watch";
import type { Data } from "./types";

export type Verdict = "accept" | "reject" | "ask";

/** A note the reader left on a box, an arrow or a flow. Kept in this browser only. */
export interface Flag {
  key: string;
  title: string;
  where: string;
  note: string;
  /** on a plan: the reader's answer to the item */
  verdict?: Verdict;
  /** the flow the reader was walking when the flag was added, and the step they were on */
  flow?: { title: string; step: number };
}

export interface Flags {
  list: Flag[];
  get: (key: string) => Flag | undefined;
  set: (...flags: Flag[]) => void;
  remove: (key: string) => void;
  /** put each key back to the given flag, or to no flag when there is none; all at once */
  restore: (changes: [string, Flag | null][]) => void;
  /** a renamed item keeps its answer */
  rekey: (from: string, to: string) => void;
}

/** Where what the reader keeps for this change lives. A plan is told apart by its title; a live page has no fixed head commit. */
export function storeKey(data: Data) {
  if (data.watch?.live) return `changemap:watch:${data.repo}:${data.bsha}`;
  if (data.plan) return `changemap:plan:${data.bsha}:${data.plan.title}`;
  return `changemap:${data.bsha}:${data.hsha}`;
}

/** A value kept in this browser under `store`; the page still works when the browser will not keep it. */
export function useStored<T>(store: string, fallback: T): [T, (next: T) => void] {
  const [value, setValue] = useState<T>(() => {
    try {
      return JSON.parse(localStorage.getItem(store) ?? "null") ?? fallback;
    } catch {
      return fallback;
    }
  });
  const save = useCallback(
    (next: T) => {
      setValue(next);
      try {
        localStorage.setItem(store, JSON.stringify(next));
      } catch {
        /* private window: it lasts for this visit only */
      }
    },
    [store],
  );
  return [value, save];
}

export function useFlags(data: Data): Flags {
  // A live page keeps flags under file names, because box ids change between builds.
  const live = !!data.watch?.live;
  const [raw, save] = useStored<Flag[]>(`${storeKey(data)}:flags`, []);
  const enc = (key: string) => (live ? encodeKey(data, key) : key);
  // flags on a box that this build no longer has are kept, but not shown
  const list = useMemo(
    () =>
      live
        ? raw.flatMap((f) => {
            const key = decodeKey(data, f.key);
            return key === null ? [] : [{ ...f, key }];
          })
        : raw,
    [raw, data, live],
  );
  return {
    list,
    get: (key) => list.find((f) => f.key === key),
    set: (...flags) => {
      const keys = new Set(flags.map((f) => enc(f.key)));
      save([...raw.filter((f) => !keys.has(f.key)), ...flags.map((f) => ({ ...f, key: enc(f.key) }))]);
    },
    remove: (key) => save(raw.filter((f) => f.key !== enc(key))),
    restore: (changes) => {
      const keys = new Set(changes.map(([k]) => enc(k)));
      save([...raw.filter((f) => !keys.has(f.key)), ...changes.flatMap(([, f]) => (f ? [{ ...f, key: enc(f.key) }] : []))]);
    },
    rekey: (from, to) => save(raw.map((f) => (f.key === enc(from) ? { ...f, key: enc(to) } : f))),
  };
}

/** The flags as Markdown, written so an AI agent or a person can act on each one. */
export function toMarkdown(data: Data, list: Flag[]) {
  const head = [
    `# Review notes: ${data.title ?? "change"}`,
    "",
    data.repo ? `Change: ${data.repo}/compare/${data.bsha}...${data.hsha}` : `Change: ${data.bsha}..${data.hsha}`,
    "",
    `${list.length} item${list.length === 1 ? "" : "s"} flagged by the reviewer. Answer or fix each one.`,
  ];
  const items = list.flatMap((f, i) => [
    "",
    `## ${i + 1}. ${f.title}`,
    "",
    ...(f.where ? [`Where: \`${f.where}\``, ""] : []),
    ...(f.flow ? [`Reached from the flow "${f.flow.title}", step ${f.flow.step}.`, ""] : []),
    f.note.trim() || "(flagged with no note)",
  ]);
  return [...head, ...items, ""].join("\n");
}
