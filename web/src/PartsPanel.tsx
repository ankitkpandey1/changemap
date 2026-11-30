import { useState } from "react";
import { Bot, Check, ChevronDown, ChevronRight, PackageOpen, Play } from "lucide-react";
import { Crumbs, FnRow, Fold, Paged, ROOT, Row, n, type Props } from "./common";
import { NO_AGENT } from "./lens";
import { builtWords, fnById, partArrows, partsOf, type Part } from "./parts";
import { things } from "./model";
import { FlowRow } from "./FlowPanel";
import { partDone, tourLeft } from "./nav";
import type { Data, View } from "./types";

/** Where a part is opened: its flow, or the separate edits. */
export const partView = (p: Part): View => (p.flow === null ? { kind: "loose" } : { kind: "flow", index: p.flow });

const plural = (k: number, one: string) => n(k, one);

/** "Calls: …" and "Called by: …" for a part: the parts it is linked to, one click each. The map draws only the strongest links at rest; every link is here. */
export function PartLinks({ data, lens, id, mode, go }: Pick<Props, "data" | "lens" | "mode" | "go"> & { id: string }) {
  const parts = partsOf(data, lens.agent);
  // the counts are one line; the names of one of them open under it, and stay open from one part to the next for a reader who follows the callers
  const [shown, setShownHere] = useState<string | null>(() => {
    try {
      return sessionStorage.getItem("changemap:part-links");
    } catch {
      return null;
    }
  });
  const setShown = (word: string | null) => {
    setShownHere(word);
    try {
      if (word) sessionStorage.setItem("changemap:part-links", word);
      else sessionStorage.removeItem("changemap:part-links");
    } catch {
      /* the choice lasts for this part only */
    }
  };
  if (!parts) return null;
  const arrows = partArrows(data, new Set(lens.agent ? [] : [NO_AGENT]), mode);
  // a use of a changed variable is not a call: the two are said apart
  const side = (out: boolean, use = false) => {
    const by = new Map<string, number>();
    for (const a of arrows) {
      const k = a.calls.filter((c) => !!c.use === use).length;
      if ((out ? a.s : a.t) === id && k) by.set(out ? a.t : a.s, (by.get(out ? a.t : a.s) ?? 0) + k);
    }
    return [...by]
      .flatMap(([pid, calls]) => {
        const p = parts.list.find((x) => x.id === pid);
        return p ? [{ p, calls }] : [];
      })
      .sort((a, b) => b.calls - a.calls);
  };
  const rows = [
    ["Calls", side(true)],
    ["Uses variables of", side(true, true)],
    ["Called by", side(false)],
    ["Its variables are used by", side(false, true)],
  ] as const;
  const some = rows.filter(([, l]) => l.length > 0);
  if (!some.length) return null;
  const unit = (word: string) => (word.includes("ariables") ? "use" : "call");
  const list = some.find(([word]) => word === shown)?.[1];
  return (
    <div className="part-links small">
      <p className="part-heads">
        {some.map(([word, l]) =>
          l.length === 1 ? (
            <span key={word}>
              <span className="mut">{word}</span>{" "}
              <button type="button" className="linkish" onClick={() => go(partView(l[0].p))} title={n(l[0].calls, unit(word))}>
                {l[0].p.title}
              </button>
            </span>
          ) : (
            <button
              key={word}
              type="button"
              className="linkish"
              aria-expanded={shown === word}
              onClick={() => setShown(shown === word ? null : word)}
              title={shown === word ? "Hide the names" : "Show the names"}
            >
              {word} {l.length} parts
              {shown === word ? <ChevronDown size={13} aria-hidden="true" /> : <ChevronRight size={13} aria-hidden="true" />}
            </button>
          ),
        )}
      </p>
      {list && (
        <ul className="part-names">
          {list.map(({ p, calls }) => (
            <li key={p.id}>
              <button type="button" className="linkish" onClick={() => go(partView(p))}>
                {p.title}
              </button>
              <span className="mut">{n(calls, unit(shown!))}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** +new ~changed −removed, the same three numbers the box on the map shows. */
export function PartCounts({ p }: { p: Pick<Part, "added" | "changed" | "removed"> }) {
  return (
    <span className="row-right">
      {p.added > 0 && <span className="c-add">+{p.added}</span>}
      {p.changed > 0 && <span className="c-chg">~{p.changed}</span>}
      {p.removed > 0 && <span className="c-del">−{p.removed}</span>}
    </span>
  );
}

/** One part in a list, with the same title and numbers as its box on the map. */
export function PartCard({ p, done, go }: { p: Part; done?: boolean; go: Props["go"] }) {
  const k = p.fns.filter((f) => f.index >= 0 && !f.docs).length;
  return (
    <button className="card part-card" onClick={() => go(partView(p))}>
      {done ? (
        <span className="part-n done" role="img" aria-label={p.n ? `Part ${p.n}, gone through` : "Gone through"} title="You opened every change here">
          <Check size={12} strokeWidth={3} aria-hidden="true" />
        </span>
      ) : p.n ? (
        <span className="part-n" title={`Part ${p.n} in reading order`}>
          {p.n.toLocaleString()}
        </span>
      ) : null}
      {p.by === "agent" ? <Bot size={15} aria-label={p.built ? "from the plan" : "written by the agent, not checked"} /> : p.by === "loose" ? <PackageOpen size={15} aria-hidden="true" /> : null}
      <span className="card-main">
        <b>{p.title}</b>
        {p.starts && <span className="mut small one-line">{p.starts}</span>}
        {p.built ? (
          <span className="mut small">
            {p.by === "agent" ? "From the plan · " : ""}
            {builtWords(p.built)}
            {p.lines && (p.lines[0] || p.lines[1]) ? ` · +${p.lines[0].toLocaleString()} −${p.lines[1].toLocaleString()} lines` : ""}
          </span>
        ) : (
          <span className="mut small">
            {things(k - p.vars, p.vars)}
            {p.lines ? ` · +${p.lines[0].toLocaleString()} −${p.lines[1].toLocaleString()} lines` : ""}
            {p.by === "agent" ? " · written by the agent, not checked" : ""}
          </span>
        )}
      </span>
      {!p.built && <PartCounts p={p} />}
    </button>
  );
}

/** The parts, in the order the map draws them. The ones the agent says are mechanical are folded at the bottom. */
export function PartsList({ data, agent, seen, mode, go }: { data: Data; agent: boolean; seen: Set<string>; mode: Props["mode"]; go: Props["go"] }) {
  const parts = partsOf(data, agent);
  const [extra, setExtra] = useState(0);
  if (!parts) return null;
  // a plan is answered, not ticked
  const ticks = !(data.plan && !data.built);
  const done = new Set(ticks ? parts.list.filter((p) => partDone(p, seen)) : []);
  const numbered = parts.list.filter((p) => p.n > 0);
  const left = ticks ? tourLeft(data, agent, seen, mode) : null;
  const [from, first] = [left?.part, left?.view];
  const all = parts.list.every((p) => done.has(p));
  const main = parts.list.filter((p) => !p.skim);
  const skim = parts.list.filter((p) => p.skim);
  // the map has every part; the list beside it starts with the first ones, so the panel is not screens long
  const head = data.plan && !data.built ? 12 : 8;
  // a very large change has thousands of parts: the list grows a screenful or two at a time, never all at once
  const STEP = 50;
  const shown = main.length <= head + 2 ? main : main.slice(0, head + extra);
  const more = main.length - shown.length;
  // a change read by part has its parts on the map: the list would say them a second time, so it is one click away.
  // A plan is answered in the list, and a narrow screen may not show the map, so there it stays open.
  // A very large change has more parts than the map draws: there the list is the way to the rest, and it stays open too.
  const onMap = parts.list.every((p) => !p.small || parts.smallDrawn.has(p.id));
  const fold = !data.plan && main.length > 1 && onMap;
  const narrow = typeof matchMedia === "function" && matchMedia("(max-width: 800px)").matches;
  return (
    <>
      {ticks && (
        <div className="tour-start">
          {first ? (
            <button className="btn primary" onClick={() => go(first)} title="Start at part 1. Next (n) then goes through every change, part after part, to the last one">
              <Play size={13} aria-hidden="true" /> {!done.size ? "Start" : from!.n ? `Go on with part ${from!.n.toLocaleString()}` : "Go on with the separate edits"}
            </button>
          ) : null}
          <span className="mut small">
            {done.size
              ? `${numbered.filter((p) => done.has(p)).length.toLocaleString()} of ${numbered.length.toLocaleString()} parts gone through${first ? "" : all ? ": every change was opened" : `. What is left is not in ${mode === "before" ? "Before" : "Now"}`}.`
              : ""}
          </span>
        </div>
      )}
      {fold ? (
        <Fold
          name="parts"
          open={narrow}
          summary={
            <>
              The parts as a list <span className="mut">· the map shows the same parts</span>
            </>
          }
        >
          <div className="cards">
            {shown.map((p) => (
              <PartCard key={p.id} p={p} done={done.has(p)} go={go} />
            ))}
          </div>
          {shown.length < main.length && (
            <button className="more" onClick={() => setExtra(extra + STEP)}>
              {more <= STEP ? `Show the other ${more} part${more === 1 ? "" : "s"}` : `Show ${STEP} more of the other ${more.toLocaleString()} parts`}
            </button>
          )}
        </Fold>
      ) : (
        <>
          <div className="cards">
            {shown.map((p) => (
              <PartCard key={p.id} p={p} done={done.has(p)} go={go} />
            ))}
          </div>
          {shown.length < main.length && (
            <button className="more" onClick={() => setExtra(extra + STEP)}>
              {more <= STEP ? `Show the other ${more} part${more === 1 ? "" : "s"}` : `Show ${STEP} more of the other ${more.toLocaleString()} parts`}
            </button>
          )}
        </>
      )}
      {skim.length > 0 && (
        <details className="skipped">
          <summary>
            Mechanical, safe to skim ({data.plan ? "the plan says" : "the agent says"}) · {skim.length}
          </summary>
          <div className="cards">
            {skim.map((p) => (
              <PartCard key={p.id} p={p} done={done.has(p)} go={go} />
            ))}
          </div>
        </details>
      )}
      {parts.covered.length > 0 && (
        <details className="skipped">
          <summary>
            Computed flows already covered by {data.plan ? "the plan's parts" : "the agent's flows"} · {parts.covered.length}
          </summary>
          {parts.covered.map((i) => (
            <FlowRow key={i} data={data} index={i} go={go} />
          ))}
        </details>
      )}
    </>
  );
}

/** What the agent's file got wrong, and what it left out: shown as problems, never hidden. */
export function AgentProblems({ data, go }: { data: Data; go: Props["go"] }) {
  const notes = data.flow_notes ?? [];
  const left = data.unclaimed ?? [];
  if (!notes.length && !left.length) return null;
  return (
    <>
      {notes.length > 0 && (
        <>
          <h3>Problems with the agent's file</h3>
          <ul className="problems">
            {notes.map((t, i) => (
              <li key={i} className="note small">
                {t}
              </li>
            ))}
          </ul>
        </>
      )}
      {left.length > 0 && (
        <>
          <h3>Changed, but in none of the agent's flows: {left.length.toLocaleString()}</h3>
          <p className="mut small">The agent's flows do not name these. They are drawn under “Separate edits”.</p>
          <Paged
            step={12}
            items={left}
            show={(id) => {
              const at = fnById(data, id);
              return at ? (
                <FnRow key={id} data={data} id={at.mod} index={at.index} go={go} />
              ) : (
                <Row key={id} onClick={() => go({ kind: "overview" })}>
                  <code>{id}</code>
                </Row>
              );
            }}
          />
        </>
      )}
    </>
  );
}

/** The separate edits: changed functions no other changed function calls, grouped by module. */
export function LooseView({ data, lens, mode, go }: Props) {
  const all = partsOf(data, lens.agent);
  const p = all?.list.find((x) => x.flow === null);
  const folded = all?.folded ?? [];
  const by = new Map<string, number[]>();
  for (const f of p?.fns ?? []) if (f.index >= 0) by.set(f.mod, [...(by.get(f.mod) ?? []), f.index]);
  const groups = [...by].sort((a, b) => b[1].length - a[1].length || data.mods[a[0]].name.localeCompare(data.mods[b[0]].name));
  const total = groups.reduce((t, [, l]) => t + l.length, 0);
  return (
    <>
      <Crumbs
        go={go}
        items={[
          [ROOT, { kind: "overview" }],
          ["Separate edits", null],
        ]}
      />
      <h2>Separate edits</h2>
      <p className="sum">
        {plural(total, "changed function")} in {plural(groups.length, "module")}.
      </p>
      <p className="mut small">{p?.starts || "Changed functions that no other changed function calls."}</p>
      <PartLinks data={data} lens={lens} id="part:loose" mode={mode} go={go} />
      {groups.length === 0 && <p className="mut">Every changed function is in one of the parts.</p>}
      {!!folded.length && (
        <>
          <h3>Small groups drawn here</h3>
          <p className="mut small">Changed functions that call each other, too few to be a box of their own. Click one to walk it.</p>
          {folded.map((i) => (
            <FlowRow key={i} data={data} index={i} go={go} />
          ))}
          <h3>Edits on their own</h3>
        </>
      )}
      <Paged
        step={20}
        items={groups}
        show={([id, list]) => (
          <section key={id} className="loose-mod">
            <Row onClick={() => go({ kind: "mod", id })} right={<span className="mut small">{plural(list.length, "function")}</span>}>
              <code>{data.mods[id].name}</code>
            </Row>
            {list.slice(0, 6).map((index) => (
              <FnRow key={index} data={data} id={id} index={index} go={go} />
            ))}
            {list.length > 6 && (
              <button className="more" onClick={() => go({ kind: "mod", id })}>
                and {list.length - 6} more in this module
              </button>
            )}
          </section>
        )}
      />
    </>
  );
}
