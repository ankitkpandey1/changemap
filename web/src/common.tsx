import { createContext, useContext, useState, type ReactNode } from "react";
import { ArrowRight, ChevronRight, Variable } from "lucide-react";
import type { Flags } from "./flags";
import type { Answers } from "./answers";
import type { Mark } from "./watch";
import type { Lens } from "./lens";
import { partFor } from "./parts";
import { fnId, quiet, tally, whereUsed, valueOf, type Arrow, type Call } from "./model";
import { WORD, changeWord, type Data, type Mod, type Mode, type View } from "./types";

export interface Props {
  data: Data;
  view: View;
  mode: Mode;
  seen: Set<string>;
  /** the arrow that was clicked, when the view is a link */
  arrow: Arrow | null;
  flags: Flags;
  /** answering a plan; null on any other page, and on a plan compared with what was built */
  plan: Answers | null;
  /** boxes just changed in a live session, by box id */
  marks: Map<string, Mark>;
  /** how the map is drawn: by part or by folder, with or without the agent's flows */
  lens: Lens;
  go: (view: View) => void;
}

/** The root of every trail: the opening picture. */
export const ROOT = "Whole change";

/**
 * Where a module or function sits, as a trail: the whole change, then the part or the package it is in, then the
 * module, then the function. Every name on it goes there.
 */
export function trail(data: Data, lens: Lens, modId: string, fn?: string): [string, View | null][] {
  const m = data.mods[modId];
  const part = lens.parts && fn ? partFor(data, lens.agent, modId, fn) : undefined;
  const up: [string, View | null][] = part ? [[part.title, part.flow === null ? { kind: "loose" } : { kind: "flow", index: part.flow }]] : m.group ? [[m.group, { kind: "pkg", group: m.group }]] : [];
  return [[ROOT, { kind: "overview" }], ...up, [m.leaf, fn ? { kind: "mod", id: modId } : null], ...(fn ? ([[fn, null]] as [string, View | null][]) : [])];
}

export const MarksContext = createContext<Map<string, Mark>>(new Map());

/** "just changed" next to a module or function in a list, on a live page. */
export function Fresh({ id }: { id: string }) {
  const m = useContext(MarksContext).get(id);
  return m ? <span className={`tag t-${m}`}>{m === "fresh" ? "just changed" : "changed earlier"}</span> : null;
}

export const n = (k: number, one: string, many = one + "s") => `${k} ${k === 1 ? one : many}`;

export function Counts({ mods }: { mods: Mod[] }) {
  const c = tally(mods);
  return (
    <span className="row-right">
      {c.added > 0 && <span className="c-add">+{c.added}</span>}
      {c.removed > 0 && <span className="c-del">−{c.removed}</span>}
      {c.changed > 0 && <span className="c-chg">~{c.changed}</span>}
    </span>
  );
}

export function Row({ onClick, children, right }: { onClick: () => void; children: ReactNode; right?: ReactNode }) {
  return (
    <button className="row" onClick={onClick}>
      <span className="row-main">{children}</span>
      {right}
      <ChevronRight size={16} className="row-go" aria-hidden="true" />
    </button>
  );
}

export function Tag({ kind, children }: { kind: string; children: ReactNode }) {
  return <span className={`tag t-${kind}`}>{children}</span>;
}

export function ModRow({ data, id, go }: { data: Data; id: string; go: Props["go"] }) {
  const m = data.mods[id];
  return (
    <Row onClick={() => go({ kind: "mod", id })} right={<Counts mods={[m]} />}>
      <i className={`dot d-${quiet(m) ? "other" : m.status}`} />
      <code>{m.name}</code>
      {m.status !== "changed" && m.status !== "other" && <span className="mut">{WORD[m.status]}</span>}
      {quiet(m) && <span className="mut">only comments</span>}
      <Fresh id={id} />
    </Row>
  );
}

export function Crumbs({ items, go }: { items: [string, View | null][]; go: Props["go"] }) {
  return (
    <nav className="crumbs" aria-label="Where you are">
      {items.map(([label, view], i) => (
        <span key={i}>
          {i > 0 && <ChevronRight size={13} aria-hidden="true" />}
          {view ? (
            <button className="linkish" onClick={() => go(view)}>
              {label}
            </button>
          ) : (
            <b>{label}</b>
          )}
        </span>
      ))}
    </nav>
  );
}

/** What the right-hand label of a call or reference says. */
export const whenWord = (c: Pick<Call, "when" | "ref" | "use">) =>
  c.ref
    ? { now: "new reference", before: "reference removed", both: "as before" }[c.when]
    : c.use
      ? { now: "new use", before: "use removed", both: "as before" }[c.when]
      : { now: "new call", before: "call removed", both: "as before" }[c.when];

/** The tag that keeps a reference from being read as a call. */
export function RefTag() {
  return (
    <span className="tag t-ref" title="The code names this function, for example in a table or as a callback. It does not call it there.">
      refers to, does not call
    </span>
  );
}

/**
 * A fact, with the words that say how to read it behind one click. The fact is always there; the explanation is
 * read once, when it is wanted, and not on every visit.
 */
/** A list that is one click away. The page remembers whether the reader keeps it open, so it is opened once. */
export function Fold({ name, open = false, className = "", summary, children }: { name: string; open?: boolean; className?: string; summary: ReactNode; children: ReactNode }) {
  const [on, setOn] = useState(() => {
    try {
      const saved = localStorage.getItem(`changemap:fold:${name}`);
      if (saved) return saved === "open";
    } catch {
      /* no saved choice */
    }
    return open;
  });
  return (
    <details
      className={`skipped fold ${className}`}
      open={on}
      onToggle={(e) => {
        const now = e.currentTarget.open;
        if (now === on) return;
        setOn(now);
        try {
          localStorage.setItem(`changemap:fold:${name}`, now ? "open" : "shut");
        } catch {
          /* the choice lasts for this visit only */
        }
      }}
    >
      <summary>{summary}</summary>
      {on && children}
    </details>
  );
}

export function Explain({ fact, children }: { fact: ReactNode; children: ReactNode }) {
  const [on, setOn] = useState(false);
  return (
    <p className="mut small explain">
      {fact}{" "}
      <button type="button" className="linkish why" aria-expanded={on} onClick={() => setOn(!on)}>
        {on ? "Hide" : "How to read this"}
      </button>
      {on && <span className="why-text">{children}</span>}
    </p>
  );
}

export function CallList({
  data,
  calls,
  side,
  go,
  own,
  quiet,
  asGiven,
}: {
  data: Data;
  calls: Call[];
  side: "a" | "b";
  go: Props["go"];
  own?: boolean;
  quiet?: boolean;
  /** the list is already in the order to read it (the order the calls run); else new and removed calls come first */
  asGiven?: boolean;
}) {
  if (!calls.length && quiet) return null;
  if (!calls.length) return <p className="mut">None found. The script follows direct calls and emitted events; a call through an object it cannot type is not seen.</p>;
  const order = { now: 0, before: 1, both: 2 };
  // the tag keeps a use apart from a call; a list of uses only needs no tag on every row
  const mixed = calls.some((c) => c.use) && !calls.every((c) => c.use);
  return (
    <Paged
      step={60}
      items={asGiven ? calls : [...calls].sort((x, y) => order[x.when] - order[y.when])}
      show={(c, i) => {
        const mod = side === "a" ? c.a : c.b;
        const fn = side === "a" ? c.fa : c.fb;
        const index = data.mods[mod].fns.findIndex((f) => f.name === fn);
        const at = whereUsed(data, c);
        return (
          <Row key={i} onClick={() => go(index >= 0 ? { kind: "fn", id: mod, index } : { kind: "mod", id: mod })} right={<span className={`when w-${c.when}`}>{whenWord(c)}</span>}>
            {own && side === "b" && (
              <>
                <code>{c.fa}</code>
                <ArrowRight size={13} aria-label={c.ref ? "refers to" : c.use ? "uses" : "calls"} />
              </>
            )}
            <span className="mut">{data.mods[mod].name}</span>
            <code>{fn}</code>
            {c.guess && <span className="tag t-guess">matched by name</span>}
            {c.ref && <RefTag />}
            {c.use && mixed && <span className="tag t-use">uses, does not call</span>}
            {own && side === "a" && (
              <>
                <ArrowRight size={13} aria-label={c.ref ? "refers to" : c.use ? "uses" : "calls"} />
                <code>{c.fb}</code>
              </>
            )}
            {at && (
              <span className="use-at">
                <span className="mut">
                  {at[0]}:{at[1]}
                </span>
                <code>{at[2]}</code>
              </span>
            )}
          </Row>
        );
      }}
    />
  );
}

export function FnRow({ data, id, index, go }: { data: Data; id: string; index: number; go: Props["go"] }) {
  const f = data.mods[id].fns[index];
  return (
    <Row onClick={() => go({ kind: "fn", id, index })} right={<Tag kind={f.docs_only ? "other" : f.kind}>{changeWord(f, "only comments")}</Tag>}>
      {f.var && <Variable size={13} aria-label="variable" className="var-mark" />}
      <code>{f.name}</code>
      {f.var && <code className="mut var-value">{valueOf(f)}</code>}
      {f.route && <span className="route">{f.route}</span>}
      <Fresh id={fnId(id, f.name)} />
    </Row>
  );
}

export function Tabs<T extends string>({ items, value, onChange }: { items: [T, string][]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="tabs" role="group" aria-label="Show">
      {items.map(([k, label]) => (
        <button key={k} aria-pressed={value === k} onClick={() => onChange(k)}>
          {label}
        </button>
      ))}
    </div>
  );
}

/** A long list shows its first rows and a button for the rest, so a package of hundreds of modules stays quick. */
export function Paged<T>({ items, show, step = 80 }: { items: T[]; show: (x: T, i: number) => ReactNode; step?: number }) {
  const [limit, setLimit] = useState(step);
  return (
    <>
      {items.slice(0, limit).map(show)}
      {items.length > limit && (
        <button className="more" onClick={() => setLimit(limit + step * 4)}>
          Show {Math.min(items.length - limit, step * 4)} more of {items.length - limit} left <ChevronRight size={14} aria-hidden="true" />
        </button>
      )}
    </>
  );
}

/** Plan against built: whether a planned thing was found in the real code, or is real and was never planned. */
export function Built({ x, how }: { x: { built?: "yes" | "no"; unplanned?: boolean }; how?: "deleted" | "edited" | "removed" }) {
  if (x.unplanned) return <Tag kind="extra">{how ?? "built"}, never planned</Tag>;
  if (x.built === "yes") return <Tag kind="built">built</Tag>;
  if (x.built === "no") return <Tag kind="missing">not found in the code</Tag>;
  return null;
}
