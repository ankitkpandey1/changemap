import { useState, type ReactNode } from "react";
import { Bot, ChevronRight, Play, Route as RouteIcon, Terminal, Variable, Zap } from "lucide-react";
import { Built, Crumbs, Explain, ROOT, Row, n, type Props } from "./common";
import { things } from "./model";
import { stopsOf } from "./nav";
import { ReadButton } from "./ReadAll";
import { partBox } from "./lens";
import { builtWords, isPartFlow, partsOf } from "./parts";
import { PartLinks } from "./PartsPanel";
import type { Data, Flow, Step } from "./types";

/** What an entry point is, in words. A kind the page does not know reads as a plain "Entry point". */
const KIND_WORD: Record<string, string> = {
  route: "API route",
  event: "Event listener",
  task: "Background task",
  command: "Command",
  main: "Program start",
  group: "Changed functions that call each other",
};
export const kindWord = (kind: string) => KIND_WORD[kind] ?? "Entry point";

/** A label may end with " · module.name", added to keep two entry points of one name apart: that part sits on its own line, quieter. */
export function Label({ text, className = "route" }: { text: string; className?: string }) {
  const at = text.indexOf(" · ");
  return (
    <span className={className}>
      <span className="label-main">{at < 0 ? text : text.slice(0, at)}</span>
      {at >= 0 && <span className="label-tail">{text.slice(at + 3)}</span>}
    </span>
  );
}

export function flowWord(f: Flow) {
  return { added: "new", removed: "removed", moved: "moved to another module", touched: f.kind === "group" ? "changed" : "runs changed code" }[f.state];
}

/** How big a flow is, in words: changed functions and lines, and who reaches into it. */
export function flowSize(f: Flow) {
  const k = f.changed ?? [...f.now, ...f.before].filter((s) => s.st !== "same").length;
  const vars = new Set([...f.now, ...f.before].filter((s) => s.v && s.st !== "same").map((s) => `${s.m}\0${s.fn}`)).size;
  return [things(Math.max(0, k - vars), vars, "changed "), f.lines && `+${f.lines[0].toLocaleString()} −${f.lines[1].toLocaleString()} lines`, f.reached ? `reached from ${n(f.reached, "place")}` : ""]
    .filter(Boolean)
    .join(" · ");
}

const ICON = { route: RouteIcon, command: Terminal, main: Play } as Record<string, typeof Zap>;

export function FlowRow({ data, index, go }: { data: Data; index: number; go: Props["go"] }) {
  const f = data.flows![index];
  const Icon = ICON[f.kind] ?? Zap;
  return (
    <Row onClick={() => go({ kind: "flow", index })} right={<span className={`when w-${f.state}`}>{flowWord(f)}</span>}>
      {f.by === "agent" ? <Bot size={14} aria-label="written by the agent" /> : <Icon size={14} aria-hidden="true" />}
      <span className="row-text">
        <Label text={f.label} />
        <span className="mut small">{flowSize(f)}</span>
      </span>
    </Row>
  );
}

const stepKey = (s: Step) => `${s.mod}\u0000${s.fn}`;

function StepCard({ data, s, i, side, lone, flow, go }: { data: Data; s: Step; i: number; side: "before" | "now"; lone: boolean; flow: number; go: Props["go"] }) {
  const kind = s.st === "same" ? "other" : s.st === "changed" ? "changed" : side === "now" ? "new" : "gone";
  const word = s.v
    ? s.st === "same"
      ? "not changed"
      : s.st === "changed"
        ? side === "now"
          ? "value changed"
          : "the value before the change"
        : side === "now"
          ? "new variable"
          : "variable deleted"
    : s.st === "same"
      ? "not edited"
      : s.st === "changed"
        ? side === "now"
          ? "code changed"
          : "as it was, before the edit"
        : side === "now"
          ? "new code"
          : "code deleted";
  const index = s.m ? data.mods[s.m].fns.findIndex((f) => f.name === s.fn) : -1;
  // against a plan: whether this step was planned and found; a planned function the code does not have is not "new code"
  const judged = data.plan && data.built && index >= 0 ? data.mods[s.m!].fns[index] : null;
  const missing = judged?.built === "no";
  const body = (
    <>
      <span className={`step-no s-${side}`}>{i + 1}</span>
      <span className="step-main">
        <code>
          {s.v && <Variable size={12} aria-label="variable" className="var-mark" />} {s.fn}
        </code>
        <span className="small step-sub">
          <span className="mut">{s.mod} · </span>
          {missing ? "planned" : word}
        </span>
        {judged && (judged.built || judged.unplanned) && (
          <span className="step-tags">
            <Built x={judged} how={judged.kind === "gone" ? "deleted" : judged.kind === "new" ? undefined : "edited"} />
          </span>
        )}
        {!missing && (lone || s.g || s.r || s.claimed) && (
          <span className="step-tags">
            {s.claimed && (
              <span className="tag t-claim" title="The agent says the step above calls this one. The script looked and did not find that call in the code.">
                claimed by the agent, not found in the code
              </span>
            )}
            {lone && <span className="tag t-flow">{side === "now" ? "new in this flow" : "no longer runs"}</span>}
            {s.g && <span className="tag t-guess">matched by name</span>}
            {s.r && (
              <span className="tag t-ref" title="The step above only names this function, for example in a table or as a callback. It does not call it there; it runs later.">
                named above, called later
              </span>
            )}
          </span>
        )}
      </span>
    </>
  );
  const style = { marginLeft: Math.min(s.d, 4) * 12 };
  if (!s.m)
    return (
      <div className={`step t-${kind}`} style={style}>
        {body}
      </div>
    );
  return (
    <button
      className={`step t-${kind}`}
      style={style}
      onClick={() => go(index >= 0 && s.st !== "same" ? { kind: "flow", index: flow, stop: { side, n: i + 1 } } : index >= 0 ? { kind: "fn", id: s.m!, index } : { kind: "mod", id: s.m! })}
    >
      {body}
    </button>
  );
}

/** Two or more unedited steps in a row fold into one row; the steps keep their true numbers. */
function FlowCol({ data, side, steps, other, flow, go }: { data: Data; side: "before" | "now"; steps: Step[]; other: Step[]; flow: number; go: Props["go"] }) {
  const [opened, setOpened] = useState<Set<number>>(() => new Set());
  const there = new Set(other.map(stepKey));
  const lone = (s: Step) => !there.has(stepKey(s));
  const out: ReactNode[] = [];
  for (let i = 0; i < steps.length; i++) {
    const start = i;
    let j = i;
    // only a step that is unedited and also runs on the other side can be folded away
    while (j < steps.length && steps[j].st === "same" && !lone(steps[j])) j++;
    const card = (k: number) => <StepCard key={k} data={data} s={steps[k]} i={k} side={side} lone={lone(steps[k])} flow={flow} go={go} />;
    if (j - start < 2) out.push(card(start));
    else if (opened.has(start)) for (let k = start; k < j; k++) out.push(card(k));
    else
      out.push(
        <button key={start} className="step step-fold" onClick={() => setOpened(new Set(opened).add(start))}>
          {j - start} steps not edited
          {steps.slice(start, j).some((x) => x.r) && `, ${steps.slice(start, j).filter((x) => x.r).length} of them reached by a name, not a call`}
        </button>,
      );
    if (j - start >= 2) i = j - 1;
  }
  return <>{out}</>;
}

/** Calls the script could not follow inside the functions of this flow, by function. */
function missedIn(data: Data, f: Flow) {
  const seen = new Set<string>();
  const out: { fn: string; calls: string[] }[] = [];
  for (const s of [...f.now, ...f.before]) {
    const fn = s.m ? data.mods[s.m].fns.find((x) => x.name === s.fn) : undefined;
    if (!fn?.missed?.length || seen.has(s.m + s.fn)) continue;
    seen.add(s.m + s.fn);
    out.push({ fn: s.fn, calls: fn.missed });
  }
  return out;
}

export function FlowView({ data, view, go, mode, lens }: Props & { view: { kind: "flow"; index: number } }) {
  const f = data.flows![view.index];
  // a part is called the same here as on the map
  const title = (lens.parts && isPartFlow(f) ? partsOf(data, lens.agent)?.list.find((p) => p.flow === view.index)?.title : undefined) ?? f.label;
  const col = (side: "before" | "now") => {
    const steps = f[side];
    return (
      <div className="flow-col">
        <div className="flow-head">{side === "before" ? "Before" : "Now"}</div>
        {steps.length ? (
          <FlowCol key={view.index + side} data={data} side={side} steps={steps} other={f[side === "now" ? "before" : "now"]} flow={view.index} go={go} />
        ) : (
          <div className="step empty">{side === "before" ? "Did not exist" : "Removed"}</div>
        )}
      </div>
    );
  };
  const first = stopsOf(data, view.index, mode)[0];
  const agent = f.by === "agent";
  const part = partsOf(data, lens.agent)?.list.find((p) => p.flow === view.index);
  return (
    <>
      <Crumbs
        go={go}
        items={[
          [ROOT, { kind: "overview" }],
          [title, null],
        ]}
      />
      <h2>
        <Label text={title} className="route big" />
      </h2>
      {agent && (
        <p className="agent-note">
          <Bot size={14} aria-hidden="true" /> <b>{f.planned ? "A part of the plan." : "Written by the agent. Not checked."}</b> {f.why ?? (f.planned ? "" : "The agent gave no reason.")}
        </p>
      )}
      {agent && f.skim && <p className="note small">{f.planned ? "The plan" : "The agent"} says this is mechanical and safe to skim.</p>}
      {part?.built ? (
        <p className="sum">Of this part: {builtWords(part.built)}.</p>
      ) : (
        <p className="sum">
          {f.together === "variables"
            ? "Changed variables and the functions that use them"
            : f.together
              ? `Changed functions in the same ${f.together === "class" ? "class" : "file"}`
              : kindWord(f.kind)}
          : {flowWord(f)}. {flowSize(f)}.
        </p>
      )}
      {lens.parts && isPartFlow(f) && <PartLinks key={view.index} data={data} lens={lens} id={partBox(view.index)} mode={mode} go={go} />}
      {first && (
        <button className="btn primary" onClick={() => go({ kind: "flow", index: view.index, stop: first.stop })} title="Open the first changed step. Then n and p move along the flow.">
          Start at step {first.stop.n} <ChevronRight size={14} aria-hidden="true" />
        </button>
      )}
      <p>
        <ReadButton data={data} flow={view.index} mode={mode} go={go} what={isPartFlow(f) ? "part" : "flow"} />
      </p>
      {!!f.unknown?.length && (
        <p className="note small">
          Named by the agent, not in the code:{" "}
          {f.unknown.map((x, i) => (
            <span key={x}>
              {i > 0 && ", "}
              <code>{x}</code>
            </span>
          ))}
          .
        </p>
      )}
      <Explain
        fact={
          <>
            {n(f.before.length, "step")} before, {f.now.length} now.
          </>
        }
      >
        {f.together && f.together !== "variables"
          ? `These are changed functions in the same ${f.together === "class" ? "class" : "file"}. They do not call each other, so no step is set to the right. `
          : "Steps are in the order the calls are written in the code. A step set further right is called by the one above it. "}
        Click a step to see its code; then <kbd>n</kbd> and <kbd>p</kbd> go to the next and the previous.
        {[...f.before, ...f.now].some((x) => x.v) && " A step with the variable mark is a changed variable; the step above it reads or writes it."}
        {[...f.before, ...f.now].some((x) => x.r) && " A step marked “named above, called later” is only named by the one above it, for example in a table; something else calls it later."}
      </Explain>
      {missedIn(data, f).length > 0 && (
        <p className="note small">
          The script could not follow some calls here, so the flow may run more than it shows:{" "}
          {missedIn(data, f).map((x, i) => (
            <span key={x.fn}>
              {i > 0 && "; "}
              in <code>{x.fn}</code>, <code>{x.calls.join(", ")}</code>
            </span>
          ))}
          .
        </p>
      )}
      <div className="flow">
        {col("before")}
        {col("now")}
      </div>
    </>
  );
}

export function FlowsView({ data, go }: Props) {
  return (
    <>
      <Crumbs
        go={go}
        items={[
          [ROOT, { kind: "overview" }],
          ["How it runs", null],
        ]}
      />
      <h2>Entry points that run changed code</h2>
      {data.flows?.length ? (
        <>
          <p className="mut small">Routes, commands, events and tasks that are new, moved, removed, or that run code this change edited.</p>
          {data.flows.map((f, i) => (f.kind === "group" || f.by ? null : <FlowRow key={i} data={data} index={i} go={go} />))}
        </>
      ) : (
        <>
          <p>Nothing to show here. The script found no web routes, background tasks or event listeners that this change touches, so there is no order of steps to draw.</p>
          <p className="mut">To see what the change does, click a package on the map to open it, or pick one of the “Biggest changes” in the summary.</p>
          <button className="btn" onClick={() => go({ kind: "overview" })}>
            Back to the summary
          </button>
        </>
      )}
    </>
  );
}
