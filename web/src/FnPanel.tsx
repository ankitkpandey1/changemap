import { useEffect, useState } from "react";
import { Bot, ChevronLeft, ChevronRight, ClipboardCopy, ExternalLink } from "lucide-react";
import { Code, Diff } from "./Diff";
import { CallList, Crumbs, ROOT, Tabs, Tag, trail, type Props } from "./common";
import { TestFiles } from "./Extras";
import { allCalls, changedFns } from "./model";
import { flowsAt, stepFrom, stopsOf } from "./nav";
import { agentPrompt } from "./prompt";
import { fnSource, startLine, type Side } from "./source";
import { WORD, type Data, type Fn, type Mod, type Stop, type View } from "./types";

function Source({ data, side, file, line }: { data: Data; side: "before" | "now"; file: string | null; line: number | null }) {
  if (!data.repo || !file) return null;
  const sha = side === "before" ? data.bsha : data.hsha;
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
  return <Diff before={before} now={now} scrollA={there("before")} scrollB={there("now")} />;
}

type Tab = "diff" | "file" | "before" | "now";

export function FnCode({ m, f }: { m: Mod; f: Fn }) {
  const [tab, setTab] = useState<Tab>("diff");
  const [before, now] = [fnSource(m, f, "before"), fnSource(m, f, "now")];
  const hasFile = m.file_before != null || m.file_now != null;
  const [startBefore, startNow] = [startLine(m, f, "before"), startLine(m, f, "now")];
  const items: [Tab, string][] = [["diff", "What changed"], ...(hasFile ? [["file", "Whole file"] as [Tab, string]] : []), ["before", "Before"], ["now", "Now"]];
  if (before == null || now == null) {
    const text = now ?? before;
    if (!text) return <p className="mut">The code of this function is not in the page.</p>;
    const isNew = before == null;
    return (
      <>
        <Tabs items={items.filter(([k]) => k === "diff" || k === "file")} value={tab === "file" ? "file" : "diff"} onChange={setTab} />
        {tab === "file" ? <FileDiff m={m} f={f} /> : <Code text={text} kind={isNew ? "add" : "del"} start={isNew ? startNow : startBefore} />}
      </>
    );
  }
  return (
    <>
      <Tabs items={items} value={tab} onChange={setTab} />
      {tab === "diff" ? (
        <Diff before={before} now={now} startBefore={startBefore} startNow={startNow} />
      ) : tab === "file" ? (
        <FileDiff m={m} f={f} />
      ) : (
        <Code text={tab === "before" ? before : now} kind="same" start={tab === "before" ? startBefore : startNow} />
      )}
    </>
  );
}

/** Previous and Next walk through the changed functions in map order; j and k do the same. */
function Walk({ data, view, go }: { data: Data; view: { id: string; index: number }; go: Props["go"] }) {
  const all = changedFns(data);
  const at = all.findIndex((x) => x.id === view.id && x.index === view.index);
  const step = (d: number) => {
    const t = all[at + d];
    if (t) go({ kind: "fn", id: t.id, index: t.index });
  };
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const el = document.activeElement;
      if (e.ctrlKey || e.metaKey || e.altKey || (el instanceof HTMLElement && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName)))) return;
      if (e.key === "j") step(1);
      else if (e.key === "k") step(-1);
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  });
  if (at < 0) return null;
  return (
    <div className="walk">
      <button className="btn" disabled={at === 0} onClick={() => step(-1)} title="Previous changed function (k)">
        <ChevronLeft size={14} aria-hidden="true" /> Previous
      </button>
      <span className="mut small">
        Changed function {at + 1} of {all.length}
      </span>
      <button className="btn" disabled={at === all.length - 1} onClick={() => step(1)} title="Next changed function (j)">
        Next <ChevronRight size={14} aria-hidden="true" />
      </button>
    </div>
  );
}

/** The signature as the language writes it. When it changed, the old one is shown above the new one. */
export function Signature({ f }: { f: Fn }) {
  const [was, is] = [f.before, f.now];
  if (!was && !is) return null;
  const rows: [string, string][] =
    was && is && was !== is
      ? [
          ["Before", was],
          ["Now", is],
        ]
      : [["Signature", (is ?? was)!]];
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

/** Where in a flow the reader is: Previous and Next move along it, and the map moves with them. */
function StopBar({ data, flow, stop, mode, go }: { data: Data; flow: number; stop: Stop; mode: Props["mode"]; go: Props["go"] }) {
  const list = stopsOf(data, flow, mode);
  const at = list.findIndex((w) => w.stop.side === stop.side && w.stop.n === stop.n);
  const view: View = { kind: "flow", index: flow, stop };
  const [prev, next] = [stepFrom(data, view, mode, -1), stepFrom(data, view, mode, 1)];
  const f = data.flows![flow];
  return (
    <div className="walk" role="group" aria-label="Walk this flow">
      <button className="btn" disabled={!prev} onClick={() => prev && go(prev)} title="Previous step (p)">
        <ChevronLeft size={14} aria-hidden="true" /> Previous
      </button>
      <span className="mut small">
        Step {stop.n} of {f[stop.side].length}
        {at >= 0 && list.length !== f[stop.side].length ? ` · changed function ${at + 1} of ${list.length}` : ""}
      </span>
      <button className="btn" disabled={!next} onClick={() => next && go(next)} title="Next step (n)">
        Next <ChevronRight size={14} aria-hidden="true" />
      </button>
    </div>
  );
}

/** The flows a function is on, each one a click back to the flow at this function. */
function OnFlows({ data, id, name, now, go }: { data: Data; id: string; name: string; now: number | null; go: Props["go"] }) {
  const list = flowsAt(data, id, name);
  if (!list.length) return <p className="mut small on-flows">Not on any flow: nothing that runs from an entry point or from another changed function reaches it.</p>;
  return (
    <p className="on-flows">
      <span className="mut small">{list.length === 1 ? "On this flow:" : `On ${list.length} flows:`}</span>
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

export function FnView({ data, view, go, mode, lens, flow }: Props & { view: { kind: "fn"; id: string; index: number }; flow?: { index: number; stop: Stop } }) {
  const m = data.mods[view.id];
  const f = m.fns[view.index];
  const calls = allCalls(data);
  const into = calls.filter((c) => !c.ref && c.b === view.id && c.fb === f.name);
  const out = calls.filter((c) => !c.ref && c.a === view.id && c.fa === f.name);
  const intoRefs = calls.filter((c) => c.ref && c.b === view.id && c.fb === f.name);
  const outRefs = calls.filter((c) => c.ref && c.a === view.id && c.fa === f.name);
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
      {flow ? <StopBar data={data} flow={flow.index} stop={flow.stop} mode={mode} go={go} /> : <Walk data={data} view={view} go={go} />}
      <h2>
        <code>{f.name}</code>
      </h2>
      <p>
        <Tag kind={f.docs_only ? "other" : f.kind}>{f.docs_only ? "only comments changed" : WORD[f.kind]}</Tag> {f.route && <span className="route">{f.route}</span>}{" "}
        <span className="mut small">in {m.name}</span>
      </p>
      <OnFlows data={data} id={view.id} name={f.name} now={flow?.index ?? null} go={go} />
      <TestFiles data={data} mod={view.id} name={f.name} />
      <Signature f={f} />
      <FnCode key={view.id + view.index} m={m} f={f} />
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
      <h3>Is called by</h3>
      {f.route && (
        <p className="mut">
          Run by the framework for <span className="route">{f.route}</span>.
        </p>
      )}
      {(!f.route || into.length > 0) && <CallList data={data} calls={into} side="a" go={go} />}
      <h3>Calls</h3>
      <CallList data={data} calls={out} side="b" go={go} />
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
