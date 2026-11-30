import { useEffect, useMemo, useRef, useState } from "react";
import { partBox } from "./lens";
import { fnId } from "./model";
import type { Answer, Data, Round, Verdict, View } from "./types";

/*
 * The developer's answers to a plan. An answer is kept under the name of the thing it is about (`key`),
 * so it stays on that thing when the plan is revised. On a page served by `changemap --plan FILE --watch`
 * every answer is saved to the answers file beside the plan as it is made, and Send or Approve hands them
 * to the agent. Any other plan page keeps them in this browser.
 */

/** One thing of the plan that can be answered. */
export interface Item {
  key: string;
  dig: string;
  /** "part", "file", "function", "variable", "call", "step", "link", or the kind of an entry point */
  what: string;
  name: string;
  view: View;
  /** the box on the map it is drawn as, when it has one */
  box?: string;
}

export const WORD: Record<Verdict, string> = { accept: "OK", reject: "Not needed", ask: "Question", more: "More detail" };
export const SAID: Record<Verdict, string> = { accept: "you said OK", reject: "you said it is not needed", ask: "you asked a question", more: "you asked for more detail" };

const cache = new WeakMap<Data, Item[]>();

/** Everything of the plan that can be answered, in the order it is read. The same list the command makes. */
export function planItems(d: Data): Item[] {
  const hit = cache.get(d);
  if (hit) return hit;
  const out: Item[] = [];
  const put = (x: { key?: string; dig?: string }, what: string, name: string, view: View, box?: string) => {
    if (x.key) out.push({ key: x.key, dig: x.dig ?? "", what, name, view, box });
  };
  (d.flows ?? []).forEach((f, index) => put(f, "part", f.label, { kind: "flow", index }, partBox(index)));
  for (const [id, m] of Object.entries(d.mods)) {
    put(m, "file", m.file ?? m.name, { kind: "mod", id }, id);
    m.fns.forEach((f, index) => {
      const view: View = { kind: "fn", id, index };
      const name = `${m.file}:${f.name}`;
      put(f, f.var ? "variable" : "function", name, view, fnId(id, f.name));
      for (const c of f.calls ?? []) put(c, "call", `${name} -> ${c.to}`, view);
      // a step that is a call is answered as that call
      (f.steps ?? []).forEach((s, n) => !s.call && put(s, "step", `${name} step ${n + 1}: ${s.text}`, view));
    });
  }
  for (const l of Object.values(d.edges)) put(l, "link", `${d.mods[l.a].file} -> ${d.mods[l.b].file}`, { kind: "mod", id: l.a });
  for (const e of d.plan?.entries ?? []) put(e, e.kind || "entry", e.label, { kind: "entry", label: e.label });
  cache.set(d, out);
  return out;
}

/** The key of a planned call from one function to another, as the command writes it. */
export const callKey = (d: Data, a: string, fa: string, b: string, fb: string) => `c:${d.mods[a]?.file}:${fa}>${d.mods[b]?.file}:${fb}`;

export interface Answers {
  items: Item[];
  item: (key: string | undefined) => Item | undefined;
  all: Record<string, Answer>;
  get: (key: string | undefined) => Answer | undefined;
  /** give an answer, or take it back with null */
  set: (key: string, answer: Answer | null) => void;
  round: Round;
  /** "draft" while answering; "sent" and "approved" once the agent has them */
  state: Round["state"];
  /** answers that ask for a change: not needed, a question, more detail */
  asked: number;
  accepted: number;
  /** the page is served by the command and can hand the answers to the agent */
  server: boolean;
  /** an answer could not be saved, or the page has lost the command that serves it: the command is not running */
  lost: boolean;
  /** the page has lost the command that serves it; the buttons that send wait until it is back */
  gone: boolean;
  busy: boolean;
  send: (state: "sent" | "approved") => void;
  /** the answers as plain lines, for a page that cannot send them */
  text: string;
}

const NO_ROUND: Round = { n: 1, state: "draft", answers: {}, earlier: {}, fresh: {}, gone: [] };

function stored(key: string): Record<string, Answer & { dig: string }> {
  try {
    return JSON.parse(localStorage.getItem(key) ?? "{}") ?? {};
  } catch {
    return {};
  }
}

/** The answers as the agent reads them: the same lines `changemap --plan FILE --answers` prints. */
export function answersText(d: Data, items: Item[], all: Record<string, Answer>): string {
  const SAY: Record<string, string> = { reject: "not needed", ask: "question", more: "more detail" };
  const rank: Record<string, number> = { reject: 0, ask: 1, more: 2 };
  const asked = items.filter((i) => all[i.key] && all[i.key].verdict !== "accept");
  const lines = asked
    .sort((x, y) => rank[all[x.key].verdict] - rank[all[y.key].verdict] || x.what.localeCompare(y.what) || x.name.localeCompare(y.name))
    .map((i) => {
      const a = all[i.key];
      const said = a.verdict === "reject" && a.instead ? "call instead" : SAY[a.verdict];
      return `${said}  ${i.what}  ${i.name}${a.instead ? `  use ${a.instead}` : ""}${a.note?.trim() ? `  note: ${a.note.trim().replace(/\s+/g, " ")}` : ""}`;
    });
  const answered = items.filter((i) => all[i.key]).length;
  return [
    `${asked.length ? "changes asked" : "nothing to change"}  plan "${d.plan?.title ?? ""}"`,
    ...lines,
    `accepted ${answered - asked.length}  no answer ${items.length - answered} (no objection)`,
    "",
  ].join("\n");
}

export function useAnswers(data: Data, gone = false): Answers | null {
  const on = !!data.plan && !data.built;
  const server = on && !!data.watch?.plan && !!data.watch.token;
  const items = useMemo(() => (on ? planItems(data) : []), [data, on]);
  const byKey = useMemo(() => new Map(items.map((i) => [i.key, i])), [items]);
  const round = data.plan?.round ?? NO_ROUND;
  const store = `changemap:answers:${data.plan?.title ?? ""}`;
  const fromData = (): Record<string, Answer> => {
    if (server) return { ...round.answers };
    const kept = stored(store);
    return Object.fromEntries(Object.entries(kept).flatMap(([k, a]) => (byKey.get(k)?.dig === a.dig ? [[k, { verdict: a.verdict, note: a.note, instead: a.instead }]] : [])));
  };
  // `dirty`: answers the command has not confirmed yet
  const [mine, setMine] = useState(() => ({ of: data, all: fromData(), state: round.state, dirty: false }));
  const [lost, setLost] = useState(false);
  const [busy, setBusy] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const latest = useRef({ data, all: mine.all });

  // the plan was drawn again: the answers that still hold come with it. Answers the command never got are kept.
  let { all, state } = mine;
  if (mine.of !== data) {
    const keep = mine.dirty && mine.of.plan?.dig === data.plan?.dig;
    const next = fromData();
    if (keep) for (const [k, a] of Object.entries(mine.all)) if (byKey.has(k)) next[k] = a;
    [all, state] = [next, keep ? "draft" : round.state];
    setMine({ of: data, all, state, dirty: keep });
  }
  useEffect(() => {
    latest.current = { data, all };
  });

  const post = async (what: Round["state"]) => {
    const { data: d, all: now } = latest.current;
    if (!d.watch?.token) return false;
    try {
      const r = await fetch("/answers", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Changemap-Token": d.watch.token },
        body: JSON.stringify({ state: what, answers: now }),
      });
      if (!r.ok) throw new Error(String(r.status));
      setMine((m) => (m.all === now ? { ...m, dirty: false } : m));
      setLost(false);
      return true;
    } catch {
      setLost(true);
      return false;
    }
  };

  // the command started again while answers were waiting: save them now
  const token = data.watch?.token;
  const dirty = mine.dirty;
  useEffect(() => {
    if (server && dirty) void post("draft");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  if (!on) return null;

  const keep = (next: Record<string, Answer>) => {
    setMine({ of: data, all: next, state: "draft", dirty: server });
    latest.current = { data, all: next };
    if (server) {
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => void post("draft"), 350);
    } else {
      try {
        localStorage.setItem(store, JSON.stringify(Object.fromEntries(Object.entries(next).map(([k, a]) => [k, { ...a, dig: byKey.get(k)?.dig ?? "" }]))));
      } catch {
        /* a private window: the answers last for this visit */
      }
    }
  };

  const given = Object.entries(all).filter(([k]) => byKey.has(k));
  const asked = given.filter(([, a]) => a.verdict !== "accept").length;
  return {
    items,
    item: (key) => (key ? byKey.get(key) : undefined),
    all,
    get: (key) => (key ? all[key] : undefined),
    set: (key, answer) => {
      const next = { ...all };
      if (answer) next[key] = answer;
      else delete next[key];
      keep(next);
    },
    round,
    state,
    asked,
    accepted: given.length - asked,
    server,
    lost: lost || (server && gone && state === "draft"),
    gone: server && gone,
    busy,
    send: (what) => {
      if (!server || busy) return;
      if (timer.current) clearTimeout(timer.current);
      setBusy(true);
      void post(what).then((ok) => {
        setBusy(false);
        if (ok) setMine((m) => ({ ...m, state: what }));
      });
    },
    text: answersText(data, items, all),
  };
}
