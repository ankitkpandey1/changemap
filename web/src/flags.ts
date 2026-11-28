import { useCallback, useState } from "react";
import type { Data } from "./types";

/** A note the reader left on a box, an arrow or a flow. Kept in this browser only. */
export interface Flag {
  key: string;
  title: string;
  where: string;
  note: string;
}

export interface Flags {
  list: Flag[];
  get: (key: string) => Flag | undefined;
  set: (flag: Flag) => void;
  remove: (key: string) => void;
}

export function useFlags(data: Data): Flags {
  const store = `changemap:flags:${data.bsha}:${data.hsha}`;
  const [list, setList] = useState<Flag[]>(() => {
    try {
      return JSON.parse(localStorage.getItem(store) ?? "[]");
    } catch {
      return [];
    }
  });
  const save = useCallback(
    (next: Flag[]) => {
      setList(next);
      try {
        localStorage.setItem(store, JSON.stringify(next));
      } catch {
        /* private window: the flags last for this visit only */
      }
    },
    [store],
  );
  return {
    list,
    get: (key) => list.find((f) => f.key === key),
    set: (flag) => save([...list.filter((f) => f.key !== flag.key), flag]),
    remove: (key) => save(list.filter((f) => f.key !== key)),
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
  const items = list.flatMap((f, i) => ["", `## ${i + 1}. ${f.title}`, "", ...(f.where ? [`Where: \`${f.where}\``, ""] : []), f.note.trim() || "(flagged with no note)"]);
  return [...head, ...items, ""].join("\n");
}
