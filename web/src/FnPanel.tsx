import { useEffect, useMemo, useState } from "react";
import { Bot, ChevronLeft, ChevronRight, ClipboardCopy, ExternalLink, Variable } from "lucide-react";
import { Code, Diff } from "./Diff";
import { CallList, Crumbs, Paged, ROOT, Row, Tabs, Tag, trail, whenWord, type Props } from "./common";
import { PlanSaid } from "./BuiltPanel";
import { TestFiles, testFilesFor } from "./Extras";
import { CallLinks, rememberPlace, restorePlace, written, type CallLink } from "./links";
import { allCalls, callHidden, hasVars, varOf, type Call } from "./model";
import { flowsAt, stopsOf, tourAt, tourStep } from "./nav";
import { agentPrompt } from "./prompt";
import { fnSource, startLine, type Side } from "./source";
import { changeWord, type Data, type Fn, type Mod, type Stop, type View } from "./types";

function Source({ data, side, file, line }: { data: Data; side: "before" | "now"; file: string | null; line: number | null }) {
  if (!data.repo || !file) return null;
  const sha = side === "before" ? data.bsha : data.hsha;
  // uncommitted code has no address on the server: the Whole file tab above holds it
  if (sha === "worktree") return <span className="src mut">Whole file {side === "before" ? "as it was" : "as it is now"}: see the Whole file tab above</span>;
  return (
    <a className="src" href={`${data.repo}/blob/${sha}/${file}${line ? "#L" + line : ""}`} target="_blank" rel="noreferrer">
      Whole file {side === "before" ? "as it was" : "as it is now"} <ExternalLink size={13} aria-hidden="true" />
    </a>
  );
}

/** The whole file, before and now, with unchanged runs folded. A new or deleted file is shown once. */
export function FileDiff({ m, f }: { m: Mod; f?: Fn }) {
  const before = m.file_before ?? null;
  const now = m.file_now ?? null;
  if (before === null && now === null) return <p className="mut">The file is not in the page.</p>;
  if (before === null || now === null) return <Code text={(now ?? before)!} kind={now === null ? "del" : "add"} />;
  const there = (side: Side) => (f && fnSource(m, f, side) != null ? startLine(m, f, side) : null);
  return <Diff before={before} now={now} scrollA={there("before")} scrollB={there("now")} path={m.file ?? ""} />;
}

type Tab = "diff" | "file" | "before" | "now";

/** The code of a function. Before shows it as it was, Now as it is, What changed the two against each other; the tabs switch by hand. */
export function FnCode({ m, f, mode = "change" }: { m: Mod; f: Fn; mode?: Props["mode"] }) {
  const want: Tab = mode === "before" ? "before" : mode === "now" ? "now" : "diff";
  const [tab, setTab] = useState<Tab>(want);
  const [was, setWas] = useState(mode);
  if (was !== mode) {
    setWas(mode);
    setTab(want);
  }
  const [before, now] = [fnSource(m, f, "before"), fnSource(m, f, "now")];
  const hasFile = m.file_before != null || m.file_now != null;
  const [startBefore, startNow] = [startLine(m, f, "before"), startLine(m, f, "now")];
  const items: [Tab, string][] = [["diff", "What changed"], ...(hasFile ? [["file", "Whole file"] as [Tab, string]] : []), ["before", "Before"], ["now", "Now"]];
  if (before == null || now == null) {
    const text = now ?? before;
    if (!text) return <p className="mut">{f.built === "no" ? "The code has no function with this name in this file." : "The code of this function is not in the page."}</p>;
    const isNew = before == null;
    return (
      <>
        {mode === "before" && isNew && <p className="mut small">Not in the code before: this was added. Below is the code as it is now.</p>}
        {mode === "now" && !isNew && <p className="mut small">Not in the code now: this was deleted. Below is the code as it was.</p>}
        <Tabs items={items.filter(([k]) => k === "diff" || k === "file")} value={tab === "file" ? "file" : "diff"} onChange={setTab} />
        {tab === "file" ? <FileDiff m={m} f={f} /> : <Code text={text} kind={isNew ? "add" : "del"} start={isNew ? startNow : startBefore} />}
      </>
    );
  }
  return (
    <>
      <Tabs items={items} value={tab} onChange={setTab} />
      {tab === "diff" ? (
        <Diff before={before} now={now} startBefore={startBefore} startNow={startNow} path={m.file ?? ""} />
      ) : tab === "file" ? (
        <FileDiff m={m} f={f} />
      ) : (
        <Code text={tab === "before" ? before : now} kind="same" start={tab === "before" ? startBefore : startNow} />
      )}
    </>
  );
}

/** The signature as the language writes it. When it changed, the old one is shown above the new one. */
export function Signature({ f, mode = "change" }: { f: Fn; mode?: Props["mode"] }) {
  const word = f.var ? "Written as" : "Signature";
  const [was, is] = [f.before, f.now];
  if (!was && !is) return null;
  // Before and Now show the one side; What changed shows both when they differ
  const one = mode === "before" ? (was ?? is) : mode === "now" ? (is ?? was) : null;
  const rows: [string, string][] = one
    ? [[word, one]]
    : was && is && was !== is
      ? [
          ["Before", was],
          ["Now", is],
        ]
      : [[word, (is ?? was)!]];
  return (
    <dl className="sig">
      {rows.map(([label, text]) => (
        <div key={label}>
          <dt className="mut small">{label}</dt>
          <dd>
            <code>{text}</code>
          </dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * Where in the whole change the reader is. Previous and Next go through every change once, part after part: after
 * the last change of a part comes the first of the next. An entry flow, which is no part, ends at its last step.
 */
export function TourBar({ data, agent, view, mode, go }: { data: Data; agent: boolean; view: View; mode: Props["mode"]; go: Props["go"] }) {
  const [prev, next] = [tourStep(data, agent, view, mode, -1), tourStep(data, agent, view, mode, 1)];
  const at = tourAt(data, agent, view);
  const what = data.plan && !data.built ? "planned change" : hasVars(data) ? "change" : "changed function";
  const stop = view.kind === "flow" ? view.stop : undefined;
  const f = view.kind === "flow" ? data.flows![view.index] : null;
  const list = view.kind === "flow" ? stopsOf(data, view.index, mode) : [];
  const k = stop ? list.findIndex((w) => w.stop.side === stop.side && w.stop.n === stop.n) : -1;
  // a part says where it is among the parts and which change of all this is; an entry flow says where the step is in it
  const where = at?.part
    ? `${at.part.n ? `Part ${at.part.n.toLocaleString()} of ${at.parts.toLocaleString()}` : "Separate edits"}${at.change ? ` · ${what} ${at.change.toLocaleString()} of ${at.total.toLocaleString()}` : ""}`
    : at?.change && !f
      ? `${what[0].toUpperCase() + what.slice(1)} ${at.change.toLocaleString()} of ${at.total.toLocaleString()}`
      : "";
  const step = stop && f ? `Step ${stop.n} of ${f[stop.side].length}${!at?.part && k >= 0 && list.length !== f[stop.side].length ? ` · ${what} ${k + 1} of ${list.length}` : ""}` : "";
  if (!where && !step) return null;
  const ends = at?.part ? "the change" : "this flow";
  return (
    <div className="walk" role="group" aria-label="Walk through the change">
      <button className="btn" disabled={!prev} onClick={() => prev && go(prev)} title={prev ? "Previous change (p)" : `This is the first change of ${ends}`}>
        <ChevronLeft size={14} aria-hidden="true" /> Previous
      </button>
      <span className="mut small walk-at">
        {where && <span>{where}</span>}
        {step && <span>{where ? step[0].toLowerCase() + step.slice(1) + " of this part" : step}</span>}
      </span>
      <button className="btn" disabled={!next} onClick={() => next && go(next)} title={next ? "Next change (n)" : `This is the last change of ${ends}`}>
        Next <ChevronRight size={14} aria-hidden="true" />
      </button>
    </div>
  );
}

/** Where a call to a function goes: its step in the flow being walked, else its own page. */
function target(data: Data, mod: string, fn: string, flow: { index: number; stop: Stop } | undefined, mode: Props["mode"]): View {
  const index = data.mods[mod].fns.findIndex((f) => f.name === fn);
  const at = flow ? stopsOf(data, flow.index, mode).find((w) => w.step.m === mod && w.step.fn === fn) : undefined;
  if (flow && at) return { kind: "flow", index: flow.index, stop: at.stop };
  return index >= 0 ? { kind: "fn", id: mod, index } : { kind: "mod", id: mod };
}

/** The calls written in a function's code that go to a function of the map, by the name the code uses. A name two callees share is left out: nothing is linked by guess. */
export function callLinks(
  data: Data,
  id: string,
  name: string,
  flow: { index: number; stop: Stop } | undefined,
  mode: Props["mode"],
  run: (v: View, m: string, f: string) => void,
): Map<string, CallLink> {
  const steps = flow ? data.flows![flow.index][flow.stop.side] : [];
  const list = flow ? stopsOf(data, flow.index, mode) : [];
  const at = flow ? list.findIndex((w) => w.stop.side === flow.stop.side && w.stop.n === flow.stop.n) : -1;
  const after = at >= 0 ? list[at + 1]?.step : undefined;
  const out = new Map<string, CallLink>();
  const bad = new Set<string>();
  const seen = new Map<string, string>();
  for (const c of allCalls(data)) {
    if (c.a !== id || c.fa !== name || c.ref || (c.b === id && c.fb === name) || !data.mods[c.b]) continue;
    const key = written(c.fb);
    const here = `${c.b}\0${c.fb}`;
    if (seen.has(key) && seen.get(key) !== here) bad.add(key);
    seen.set(key, here);
    const n = steps.findIndex((s) => s.m === c.b && s.fn === c.fb);
    out.set(key, {
      title: `${data.mods[c.b].name} · ${c.fb}${n >= 0 ? ` (step ${n + 1})` : ""}`,
      step: n >= 0 ? n + 1 : undefined,
      next: n >= 0 && ((!!after && after.m === c.b && after.fn === c.fb) || (!!flow && n + 1 === flow.stop.n + 1)),
      run: () => run(target(data, c.b, c.fb, flow, mode), c.b, c.fb),
    });
  }
  for (const k of bad) out.delete(k);
  return out;
}

/** At the top of the code: which step called this one, and on which line of its code. */
function ReachedFrom({ data, id, name, flow, mode, go }: { data: Data; id: string; name: string; flow: { index: number; stop: Stop }; mode: Props["mode"]; go: Props["go"] }) {
  const steps = data.flows![flow.index][flow.stop.side];
  const me = flow.stop.n - 1;
  let j = me - 1;
  while (j >= 0 && steps[j].d >= steps[me].d) j--;
  const from = j >= 0 && steps[me].d > 0 ? steps[j] : null;
  if (!from || !from.m) return null;
  const pm = data.mods[from.m];
  const pf = pm?.fns.find((x) => x.name === from.fn);
  const side: Side = flow.stop.side === "before" ? "before" : "now";
  const text = pf ? fnSource(pm, pf, side) : null;
  const k = text ? text.split("\n").findIndex((l) => new RegExp(`\\b${written(name)}\\s*\\(`).test(l)) : -1;
  const line = pf && k >= 0 ? startLine(pm, pf, side) + k : null;
  void id;
  return (
    <p className="reached-from">
      Reached from{" "}
      <button className="linkish" onClick={() => go(target(data, from.m!, from.fn, flow, mode))}>
        step {j + 1}
        {line ? `, line ${line}` : ""}: <code>{from.fn}</code>
      </button>
    </p>
  );
}

/**
 * One line under the name: how many calls, uses, callers, flows and test files there are. Each goes to its list, which
 * stands below the code. A count of nothing is left out; a null count is a list with no number to say.
 */
function Facts({ items }: { items: [label: string, n: number | null, id: string][] }) {
  const list = items.filter(([, n]) => n !== 0);
  if (!list.length) return null;
  return (
    <p className="facts">
      {list.map(([label, n, id]) => (
        <button key={label} className="fact" title="Listed below the code" onClick={() => document.getElementById(id)?.scrollIntoView({ block: "start", behavior: "smooth" })}>
          {label}
          {n !== null && <b>{n}</b>}
        </button>
      ))}
    </p>
  );
}

/** Where the flow goes from this function, and who calls it, as names that can be clicked. */
function NextCalls({ data, id, name, flow, mode, go }: { data: Data; id: string; name: string; flow?: { index: number; stop: Stop }; mode: Props["mode"]; go: Props["go"] }) {
  const stops = flow ? stopsOf(data, flow.index, mode) : [];
  const to = (mod: string, fn: string): View => {
    const index = data.mods[mod].fns.findIndex((f) => f.name === fn);
    const at = stops.find((w) => w.step.m === mod && w.step.fn === fn);
    if (flow && at) return { kind: "flow", index: flow.index, stop: at.stop };
    return index >= 0 ? { kind: "fn", id: mod, index } : { kind: "mod", id: mod };
  };
  const all = allCalls(data);
  const pick = (list: typeof all, side: "a" | "b") => {
    const seen = new Set<string>();
    return list.filter((c) => {
      const k = side === "a" ? `${c.a}:${c.fa}` : `${c.b}:${c.fb}`;
      return !callHidden(mode === "before" ? "before" : "now", c.when) && !seen.has(k) && !!seen.add(k);
    });
  };
  // the calls that are steps of the flow come first, in step order; then the rest
  const rank = (c: (typeof all)[number]) => {
    const i = stops.findIndex((w) => w.step.m === c.b && w.step.fn === c.fb);
    return i < 0 ? 1e6 : i;
  };
  const outOf = all.filter((c) => c.a === id && c.fa === name && !(c.b === id && c.fb === name)).sort((x, y) => rank(x) - rank(y));
  const next = pick(
    outOf.filter((c) => !c.use),
    "b",
  );
  const uses = pick(
    outOf.filter((c) => c.use),
    "b",
  );
  const isVar = !!varOf(data, id, name);
  const from = pick(
    all.filter((c) => c.b === id && c.fb === name && !(c.a === id && c.fa === name)),
    "a",
  );
  const links = (list: typeof all, side: "a" | "b") =>
    list.slice(0, 8).map((c, i) => {
      const [m, f] = side === "a" ? [c.a, c.fa] : [c.b, c.fb];
      return (
        <span key={m + f}>
          {i > 0 && ", "}
          <button className="linkish" onClick={() => go(to(m, f))} title={data.mods[m].name}>
            <code>{f}</code>
          </button>
        </span>
      );
    });
  if (!next.length && !from.length && !uses.length) return null;
  return (
    <div className="next-calls">
      {next.length > 0 && (
        <p>
          <b>Calls next:</b> {links(next, "b")}
          {next.length > 8 && <span className="mut small"> and {next.length - 8} more, listed below</span>}
        </p>
      )}
      {uses.length > 0 && (
        <p>
          <b>Uses:</b> {links(uses, "b")}
          {uses.length > 8 && <span className="mut small"> and {uses.length - 8} more, listed below</span>}
        </p>
      )}
      {from.length > 0 && (
        <p>
          <b>{isVar ? "Used by:" : "Called by:"}</b> {links(from, "a")}
          {from.length > 8 && <span className="mut small"> and {from.length - 8} more, listed below</span>}
        </p>
      )}
    </div>
  );
}

/** The flows a function is on, each one a click back to the flow at this function. */
function onFlows(data: Data, id: string, name: string) {
  const every = flowsAt(data, id, name);
  // a computed flow that the agent's or the plan's parts already cover is folded away on the first screen: not named here either
  const own = every.filter((x) => !data.flows![x.index].covered);
  return own.length ? own : every;
}

function OnFlows({ data, id, name, now, go }: { data: Data; id: string; name: string; now: number | null; go: Props["go"] }) {
  const list = onFlows(data, id, name);
  if (!list.length)
    return (
      <p className="mut small on-flows">
        {varOf(data, id, name)
          ? "Not on any flow: no function the script could follow uses it."
          : "Not on any flow: nothing that runs from an entry point or from another changed function reaches it."}
      </p>
    );
  return (
    <p className="on-flows">
      <span className="mut small">{data.plan ? "Where it runs:" : list.length === 1 ? "On this flow:" : `On ${list.length} flows:`}</span>
      {list.slice(0, 8).map((x) => {
        const f = data.flows![x.index];
        return (
          <button
            key={x.index}
            className={`chip${x.index === now ? " here" : ""}`}
            aria-current={x.index === now ? "true" : undefined}
            onClick={() => go({ kind: "flow", index: x.index, stop: x.stop })}
          >
            {f.by === "agent" && <Bot size={12} aria-hidden="true" />}
            <span className="chip-text">{f.label}</span>
            <span className="mut"> · step {x.stop.n}</span>
          </button>
        );
      })}
      {list.length > 8 && <span className="mut small">and {list.length - 8} more</span>}
    </p>
  );
}

/** Copies plain text for an AI agent: what to explain, where it is, and what is around it. No model is called here. */
function CopyPrompt({ data, id, index, reached }: { data: Data; id: string; index: number; reached?: { title: string; step: number; of: number } }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  const text = agentPrompt(data, id, index, reached);
  return (
    <>
      <button
        className="btn"
        onClick={() =>
          navigator.clipboard.writeText(text).then(
            () => setState("copied"),
            () => setState("failed"),
          )
        }
        title="Copies a text that tells an AI agent which function to explain, where it is, and what calls it. Nothing is sent."
      >
        <ClipboardCopy size={14} aria-hidden="true" /> {state === "copied" ? "Copied" : "Copy prompt for an agent"}
      </button>
      {state === "failed" && <span className="mut small"> The browser did not allow copying. Select the text in the box below.</span>}
      {state === "failed" && <textarea className="prompt-text" readOnly rows={8} value={text} onFocus={(e) => e.currentTarget.select()} />}
    </>
  );
}

/** Who uses a changed variable: the functions that read or write it, with the count on each side. */
function UsedBy({ data, f, calls, mode, go }: { data: Data; f: Fn; calls: Call[]; mode: Props["mode"]; go: Props["go"] }) {
  const [was, is] = f.users ?? [0, 0];
  // the variable's own lists name the file of each function, also of one in a file that was not edited
  const [before, now] = [new Set(f.used_before ?? []), new Set(f.used_now ?? [])];
  // the line of each function that uses it, as it is now, or as it was when the use is gone
  const at = new Map<string, [string, number, string]>();
  (f.used_before ?? []).forEach((u, i) => f.at_before?.[i] && at.set(u, f.at_before[i]));
  if (mode !== "before") (f.used_now ?? []).forEach((u, i) => f.at_now?.[i] && at.set(u, f.at_now[i]));
  const rows = [...new Set([...now, ...before])]
    .filter((u) => (mode === "before" ? before.has(u) : mode === "now" ? now.has(u) : true))
    .map((u) => {
      const [mod, fn] = u.split(" · ");
      const when: Call["when"] = before.has(u) && now.has(u) ? "both" : now.has(u) ? "now" : "before";
      // where a click goes: the function when it is drawn, else its module, else the box its file is part of
      const id = Object.keys(data.mods).find((k) => data.mods[k].name === mod) ?? calls.find((c) => c.fa === fn)?.a;
      const index = id ? data.mods[id].fns.findIndex((x) => x.name === fn) : -1;
      return { u, mod, fn, when, at: at.get(u), view: (id ? (index >= 0 ? { kind: "fn", id, index } : { kind: "mod", id }) : null) as View | null };
    })
    .sort((x, y) => ({ now: 0, before: 1, both: 2 })[x.when] - { now: 0, before: 1, both: 2 }[y.when] || x.u.localeCompare(y.u));
  const listed = Math.max(f.used_before?.length ?? 0, f.used_now?.length ?? 0);
  const count = (k: number) => `${k.toLocaleString()} ${k === 1 ? "function" : "functions"}`;
  const said =
    mode === "before"
      ? f.kind === "new"
        ? "It was not there before."
        : `${count(was)} used it before.`
      : mode === "now"
        ? f.kind === "gone"
          ? "It is deleted now."
          : `${count(is)} use it now.`
        : f.kind === "new"
          ? `${count(is)} use it.`
          : f.kind === "gone"
            ? `${count(was)} used it before it was deleted.`
            : was === is
              ? `${count(is)} use it, the same number as before.`
              : `${count(is)} use it now, ${was.toLocaleString()} before.`;
  return (
    <>
      <h3>Used by</h3>
      <p className="mut small">
        {said} A function uses a variable when its code reads it or writes it. Under each name is the line where it does.
        {Math.max(was, is) > listed ? ` The first ${listed.toLocaleString()} are named.` : ""}
      </p>
      {rows.length === 0 && (
        <p className="mut">None found. The script follows a name that is read or written directly, or through its module or class; a use through an object it cannot type is not seen.</p>
      )}
      <Paged
        step={60}
        items={rows}
        show={(r) => (
          <Row key={r.u} onClick={() => r.view && go(r.view)} right={<span className={`when w-${r.when}`}>{whenWord({ when: r.when, ref: false, use: true })}</span>}>
            <span className="mut">{r.mod}</span>
            <code>{r.fn}</code>
            {r.at && r.at[1] > 0 && (
              <span className="use-at">
                <span className="mut">
                  {r.at[0]}:{r.at[1]}
                </span>
                <code>{r.at[2]}</code>
              </span>
            )}
          </Row>
        )}
      />
    </>
  );
}

export function FnView({ data, view, go, mode, lens, flow }: Props & { view: { kind: "fn"; id: string; index: number }; flow?: { index: number; stop: Stop } }) {
  const m = data.mods[view.id];
  const f = m.fns[view.index];
  const links = useMemo(
    () =>
      callLinks(data, view.id, f.name, flow, mode, (v) => {
        rememberPlace();
        go(v);
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [data, view.id, f.name, flow?.index, flow?.stop.side, flow?.stop.n, mode],
  );
  useEffect(restorePlace, [view.id, view.index, flow?.stop.n]);
  // Before leaves out the calls that are new, Now the ones that were removed
  const calls = allCalls(data).filter((c) => !callHidden(mode, c.when));
  const into = calls.filter((c) => !c.ref && c.b === view.id && c.fb === f.name);
  const out = calls.filter((c) => !c.ref && !c.use && c.a === view.id && c.fa === f.name);
  const uses = calls.filter((c) => c.use && c.a === view.id && c.fa === f.name);
  const intoRefs = calls.filter((c) => c.ref && c.b === view.id && c.fb === f.name);
  const outRefs = calls.filter((c) => c.ref && c.a === view.id && c.fa === f.name);
  const tests = testFilesFor(data, view.id, f.name);
  return (
    <>
      <Crumbs
        go={go}
        items={
          flow
            ? [
                [ROOT, { kind: "overview" }],
                [data.flows![flow.index].label, { kind: "flow", index: flow.index }],
                [`Step ${flow.stop.n}: ${f.name}`, null],
              ]
            : trail(data, lens, view.id, f.name)
        }
      />
      <TourBar data={data} agent={lens.agent} view={flow ? { kind: "flow", index: flow.index, stop: flow.stop } : view} mode={mode} go={go} />
      <div className="fn-head">
        <h2>
          {f.var && <Variable size={17} aria-hidden="true" className="var-mark" />} <code>{f.name}</code>
        </h2>
        <p>
          <Tag kind={f.docs_only ? "other" : f.kind}>{changeWord(f)}</Tag> {f.route && <span className="route">{f.route}</span>}{" "}
          <span className="mut small">
            {f.var ? "variable " : ""}in {m.name}
          </span>
        </p>
      </div>
      <PlanSaid data={data} f={f} go={go} />
      {/* the code comes first; what is around it stands below, and this one line says how much there is and goes to it */}
      <Facts
        items={[
          ["Calls", out.length, "fn-calls"],
          ["Uses", uses.length, "fn-uses"],
          [f.var ? "Used by" : "Called by", into.length, "fn-called-by"],
          [data.plan ? "Where it runs" : "Flows", onFlows(data, view.id, f.name).length, "fn-flows"],
          ["Tests", tests === null ? 0 : tests.length || null, "fn-tests"],
        ]}
      />
      <CallLinks.Provider value={links}>
        <FnCode key={view.id + view.index} m={m} f={f} mode={mode} />
      </CallLinks.Provider>
      <div id="fn-around" className="fn-around">
        <NextCalls data={data} id={view.id} name={f.name} flow={flow} mode={mode} go={go} />
        {flow && <ReachedFrom data={data} id={view.id} name={f.name} flow={flow} mode={mode} go={go} />}
        <div id="fn-flows">
          <OnFlows data={data} id={view.id} name={f.name} now={flow?.index ?? null} go={go} />
        </div>
        <div id="fn-tests">
          <TestFiles data={data} mod={view.id} name={f.name} />
        </div>
        <Signature f={f} mode={mode} />
      </div>
      <p className="srcs">
        <CopyPrompt
          data={data}
          id={view.id}
          index={view.index}
          reached={flow ? { title: data.flows![flow.index].label, step: flow.stop.n, of: data.flows![flow.index][flow.stop.side].length } : undefined}
        />
      </p>
      <p className="srcs">
        {f.kind !== "new" && <Source data={data} side="before" file={m.file} line={f.bline} />}
        {f.kind !== "gone" && <Source data={data} side="now" file={m.file} line={f.hline} />}
      </p>
      {f.var ? (
        <div id="fn-called-by">
          <UsedBy data={data} f={f} calls={into} mode={mode} go={go} />
        </div>
      ) : (
        <>
          <h3 id="fn-called-by">Is called by</h3>
          {f.route && (
            <p className="mut">
              Run by the framework for <span className="route">{f.route}</span>.
            </p>
          )}
          {(!f.route || into.length > 0) && <CallList data={data} calls={into} side="a" go={go} />}
          <h3 id="fn-calls">Calls</h3>
          <CallList data={data} calls={out} side="b" go={go} />
          {uses.length > 0 && (
            <>
              <h3 id="fn-uses">Uses</h3>
              <p className="mut small">Changed variables this function reads or writes.</p>
              <CallList data={data} calls={uses} side="b" go={go} quiet />
            </>
          )}
        </>
      )}
      {(intoRefs.length > 0 || outRefs.length > 0) && (
        <>
          {outRefs.length > 0 && (
            <>
              <h3>Refers to</h3>
              <p className="mut small">A reference is a name that is stored or handed over, such as in a table or as a callback. The code here does not call it; something else may, later.</p>
              <CallList data={data} calls={outRefs} side="b" go={go} quiet />
            </>
          )}
          {intoRefs.length > 0 && (
            <>
              <h3>Is referred to by</h3>
              {outRefs.length === 0 && (
                <p className="mut small">
                  A reference is a name that is stored or handed over, such as in a table or as a callback. These places do not call this function; something else may, later.
                </p>
              )}
              <CallList data={data} calls={intoRefs} side="a" go={go} quiet />
            </>
          )}
        </>
      )}
      {!!f.missed?.length && (
        <>
          <h3>Calls the script could not follow</h3>
          <p className="mut small">These may run project code that is not drawn.</p>
          <ul className="missed">
            {f.missed.map((c) => (
              <li key={c}>
                <code>{c}</code>
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}
