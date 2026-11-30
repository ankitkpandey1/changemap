import { useState } from "react";
import { Check, ClipboardCopy, Send } from "lucide-react";
import { SAID, type Answers } from "./answers";
import { Crumbs, Row, Tag, n } from "./common";
import { things } from "./model";
import { Label, kindWord } from "./FlowPanel";
import { Skipped } from "./Panel";
import { PLAN_WORD, RoundTag, type P } from "./PlanPanel";
import { isPartFlow } from "./parts";
import type { Data, Flow } from "./types";

function CopyAnswers({ plan, primary }: { plan: Answers; primary?: boolean }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      className={`btn${primary ? " primary" : ""}`}
      onClick={() =>
        navigator.clipboard.writeText(plan.text).then(
          () => setCopied(true),
          () => setCopied(false),
        )
      }
    >
      <ClipboardCopy size={14} aria-hidden="true" /> {copied ? "Copied" : "Copy the answers"}
    </button>
  );
}

/**
 * The two ways to finish a round: send what should change, or approve. With nothing to change there is
 * one button. On a page that no command serves, the answers are copied.
 */
export function SendBar({ plan, short }: { plan: Answers; short?: boolean }) {
  if (!plan.server)
    return (
      <div className="send-bar">
        <CopyAnswers plan={plan} primary={plan.asked + plan.accepted > 0} />
        {!short && <span className="mut small">This page is a file, so it cannot send. Paste the answers to the agent. A page opened by the agent with --watch sends them with one click.</span>}
      </div>
    );
  if (plan.state !== "draft")
    return (
      <div className="send-bar" role="status">
        <span className={`sent s-${plan.state}`}>
          <Check size={14} aria-hidden="true" /> {plan.state === "approved" ? "Approved" : "Sent to the agent"}
        </span>
        {!short && (
          <span className="mut small">
            {plan.state === "approved"
              ? "The agent writes the code from this plan. Keep the page: it will show the plan next to what was built."
              : "Keep this page open. It shows the next plan when the agent has drawn it. Change an answer to send again."}
          </span>
        )}
      </div>
    );
  // in the header there is room for one button: while the command is stopped it is the one that still works
  if (short && plan.gone)
    return (
      <div className="send-bar" title="The command that serves this page has stopped, so it cannot send. Your answers are kept on this page.">
        <CopyAnswers plan={plan} />
      </div>
    );
  return (
    <div className="send-bar">
      {plan.asked > 0 && (
        <button className="btn primary" disabled={plan.busy || plan.gone} onClick={() => plan.send("sent")} title="The agent reads your answers and shows a new plan on this page">
          <Send size={14} aria-hidden="true" /> Send {n(plan.asked, "change")}
          {short ? "" : " to the agent"}
        </button>
      )}
      {/* the header keeps one button, so it stays one row when the first change is made; the other is in the panel, with what it does */}
      {!(short && plan.asked > 0) && (
        <button
          className={`btn${plan.asked ? "" : " primary"}`}
          disabled={plan.busy || plan.gone}
          onClick={() => plan.send("approved")}
          title={plan.asked ? "The agent makes your changes and then writes the code, without showing the plan again" : "The agent writes the code from this plan"}
        >
          <Check size={14} aria-hidden="true" /> {plan.asked ? "Approve with these changes" : "Approve the plan"}
        </button>
      )}
      {!short && !plan.lost && (
        <span className="mut small">
          {plan.asked
            ? "Send: the agent changes the plan and shows the new one on this page. Approve with these changes: the agent makes them and writes the code, without showing the plan again."
            : "Approve: the agent writes the code from this plan. To change the plan first, answer a part, a function or a call."}
        </span>
      )}
      {plan.lost && !short && (
        <span className="note small" role="alert">
          The command that serves this page has stopped, so it cannot send. Your answers are kept on this page. Ask the agent to open the plan again and the buttons work again, or{" "}
          <CopyAnswers plan={plan} />
        </span>
      )}
    </div>
  );
}

/** Every answer in one place. */
export function AnswersView({ p }: { p: P }) {
  const { plan, go } = p;
  const given = plan.items.filter((i) => plan.get(i.key));
  const earlier = Object.entries(plan.round.earlier);
  return (
    <>
      <Crumbs
        go={go}
        items={[
          ["The plan", { kind: "overview" }],
          ["Your answers", null],
        ]}
      />
      <h2>Your answers</h2>
      <p className="sum">
        {n(plan.asked, "change")} asked, {plan.accepted} marked OK. {plan.items.length - given.length} with no answer, which the agent reads as no objection.
      </p>
      <SendBar plan={plan} />
      {given.length === 0 && <p className="mut">No answers yet. Open a box on the map and say what should change. You do not need to answer what is fine.</p>}
      {given.map((i) => {
        const a = plan.get(i.key)!;
        return (
          <Row
            key={i.key}
            onClick={() => go(i.view)}
            right={
              <button
                className="linkish small"
                onClick={(e) => {
                  e.stopPropagation();
                  plan.set(i.key, null);
                }}
              >
                take back
              </button>
            }
          >
            <span className={`when ans-w-${a.verdict}`}>{a.instead ? "call something else" : SAID[a.verdict].replace(/^you (said|asked) (for )?/, "")}</span>
            <span className="mut small">{i.what}</span>
            <span>{i.name}</span>
            {a.instead && (
              <span className="small">
                use <code>{a.instead}</code>
              </span>
            )}
            {a.note?.trim() && <span className="mut small">{a.note.trim()}</span>}
          </Row>
        );
      })}
      {earlier.length > 0 && (
        <>
          <h3>Earlier answers the plan has since changed</h3>
          <p className="mut small">The agent changed or dropped these things after you answered, so the answers no longer count. Answer again if the new plan still has the problem.</p>
          {earlier.map(([k, a]) => (
            <div key={k} className="prow struck-off">
              <span className="mut small">{SAID[a.verdict]}</span> <span>{a.name}</span> {a.note && <span className="mut small">{a.note}</span>}
            </div>
          ))}
        </>
      )}
      <h3>What the agent reads</h3>
      <pre className="md">{plan.text}</pre>
    </>
  );
}

const partState = (f: Flow) => ({ added: "all new", removed: "all deleted", moved: "moved", touched: "changes existing code" })[f.state];

/** What changed in the plan since the answers were last sent. */
function SinceLast({ p }: { p: P }) {
  const { plan, go } = p;
  const r = plan.round;
  const every = plan.items.filter((i) => r.fresh[i.key]);
  // a part or a file reads as changed whenever something in it did: the list names the thing itself
  const fine = every.filter((i) => r.fresh[i.key] === "new" || (i.what !== "part" && i.what !== "file"));
  const fresh = fine.length ? fine : every;
  if (r.n < 2 && !fresh.length && !r.gone.length) return null;
  const count = (how: string) => fresh.filter((i) => r.fresh[i.key] === how).length;
  return (
    <section className="since" aria-label="Since your last answers">
      <h3>Round {r.n} · since you last sent your answers</h3>
      {fresh.length + r.gone.length === 0 ? (
        <p className="mut small">The plan is the same as when you answered.</p>
      ) : (
        <p className="small">
          {[count("new") && `${count("new")} new`, count("changed") && `${count("changed")} changed`, r.gone.length && `${r.gone.length} dropped`].filter(Boolean).join(", ")}. Marked on the map.
        </p>
      )}
      {fresh.slice(0, 12).map((i) => (
        <Row key={i.key} onClick={() => go(i.view)} right={<Tag kind="round">{r.fresh[i.key]}</Tag>}>
          <span className="mut small">{i.what}</span>
          <span>{i.name}</span>
        </Row>
      ))}
      {fresh.length > 12 && <p className="mut small">and {fresh.length - 12} more, marked on the map.</p>}
      {r.gone.slice(0, 12).map((g) => (
        <div key={g.key} className="prow struck-off">
          <span className="mut small">{g.what}</span> <span>{g.name}</span> <Tag kind="gone">dropped</Tag>
        </div>
      ))}
      {r.gone.length > 12 && <p className="mut small">and {r.gone.length - 12} more dropped.</p>}
    </section>
  );
}

const changedIn = (f: Flow) => [...new Map([...f.before, ...f.now].filter((s) => s.st !== "same").map((s) => [s.id, s])).values()];
const fnsOf = (f: Flow) => changedIn(f).filter((s) => !s.v).length;
const varsOf = (f: Flow) => changedIn(f).filter((s) => s.v).length;

/** The first screen of a plan: what it is, its parts in the order to read them, and how to answer. */
export function PlanOverview({ p }: { p: P }) {
  const { data, plan, go } = p;
  const plan_ = data.plan!;
  const mods = Object.entries(data.mods).filter(([, m]) => m.planned);
  const fns = mods.flatMap(([, m]) => m.fns);
  const count = (s: string) => mods.filter(([, m]) => m.status === s).length;
  const kinds = (k: string[]) => fns.filter((f) => !f.var && k.includes(f.kind)).length;
  const vars = fns.filter((f) => f.var).length;
  const parts = (data.flows ?? []).map((f, index) => ({ f, index })).filter(({ f }) => isPartFlow(f));
  const bare = mods.filter(([, m]) => m.fns.length === 0);
  const loose = looseFns(data);
  return (
    <>
      <h2>{plan_.title}</h2>
      <p className="plan-lead">
        A plan, drawn before any code is written
        {data.bsha ? (
          <>
            {" "}
            on commit <code>{data.bsha.slice(0, 7)}</code>
          </>
        ) : null}
        . <b>{n(count("new"), "file")}</b> to add, <b>{count("changed")}</b> to change, <b>{count("gone")}</b> to delete · <b>{kinds(["new"])}</b> {kinds(["new"]) === 1 ? "function" : "functions"} to
        add, <b>{kinds(["sig", "body"])}</b> to change, <b>{kinds(["gone"])}</b> to delete
        {vars > 0 && <>, and {n(vars, "variable")} to add, change or delete</>}.
      </p>
      {plan_.note && <p className="plan-why">{plan_.note}</p>}
      <SendBar plan={plan} />
      <p className="mut small">
        Say only what should change: open a box and press <b>Not needed</b>, <b>Ask</b> or <b>More detail</b>. What you leave alone, the agent reads as fine.{" "}
        {plan.asked + plan.accepted > 0 && (
          <button className="linkish" onClick={() => go({ kind: "answers" })}>
            Your answers ({plan.asked + plan.accepted})
          </button>
        )}
      </p>
      <SinceLast p={p} />
      {parts.length > 0 && (
        <>
          <h3>
            The plan in {n(parts.length, "part")}
            {parts.length > 1 ? " · in the order to read them" : ""}
          </h3>
          <ol className="part-cards">
            {parts.map(({ f, index }, i) => {
              const a = plan.get(f.key);
              return (
                <li key={index}>
                  <button className="part-card" onClick={() => go({ kind: "flow", index })}>
                    <span className="part-no">{i + 1}</span>
                    <span className="part-main">
                      <b>{f.label}</b>
                      {f.why && <span className="part-why">{f.why}</span>}
                      <span className="mut small">
                        {things(fnsOf(f), varsOf(f))} · {partState(f)}
                        {f.skim ? " · the agent says: mechanical, safe to skim" : ""}
                        {f.derived ? " · made from the build order: the plan names no parts" : ""}
                      </span>
                    </span>
                    <RoundTag plan={plan} k={f.key} />
                    {a && <span className={`when ans-w-${a.verdict}`}>{SAID[a.verdict]}</span>}
                  </button>
                </li>
              );
            })}
          </ol>
        </>
      )}
      {loose.length > 0 && (
        <>
          <h3>In no part of the plan</h3>
          <p className="mut small">The plan changes these functions but no part names them.</p>
          {loose.slice(0, 20).map(({ id, index }) => (
            <Row
              key={id + index}
              onClick={() => go({ kind: "fn", id, index })}
              right={<Tag kind={data.mods[id].fns[index].kind}>{{ new: "to add", gone: "to delete", sig: "to change", body: "to change" }[data.mods[id].fns[index].kind]}</Tag>}
            >
              <span className="mut small">{data.mods[id].file}</span>
              <code>{data.mods[id].fns[index].name}</code>
            </Row>
          ))}
          {loose.length > 20 && (
            <button className="more" onClick={() => go({ kind: "loose" })}>
              All {loose.length}
            </button>
          )}
        </>
      )}
      {bare.length > 0 && (
        <>
          <h3>Files the plan names with no functions</h3>
          {bare.map(([id, m]) => (
            <Row key={id} onClick={() => go({ kind: "mod", id })} right={<Tag kind={m.status}>{PLAN_WORD[m.status]}</Tag>}>
              <code>{m.file ?? m.name}</code>
              {m.why && <span className="mut small">{m.why}</span>}
              <RoundTag plan={plan} k={m.key} />
            </Row>
          ))}
        </>
      )}
      {plan_.entries.length > 0 && (
        <>
          <h3>Commands and routes</h3>
          {plan_.entries.map((e) => (
            <Row
              key={e.label}
              onClick={() => go({ kind: "entry", label: e.label })}
              right={<Tag kind={e.status === "removed" ? "gone" : e.status === "changed" ? "changed" : "new"}>{{ added: "to add", removed: "to remove", changed: "to change" }[e.status]}</Tag>}
            >
              <span className="mut small">{kindWord(e.kind)}</span>
              <Label text={e.label} />
              <RoundTag plan={plan} k={e.key} />
            </Row>
          ))}
        </>
      )}
      {plan_.steps.length > 1 && (
        <>
          <h3>Build order · click a step to light it up</h3>
          <div className="cards">
            {plan_.steps.map((no) => {
              const ids = mods.filter(([, m]) => m.step === no).map(([id]) => id);
              return (
                <button key={no} className="card" onClick={() => go({ kind: "step", n: no })}>
                  <span className="card-main">
                    <b>Step {no}</b>
                    <span className="mut">{ids.map((id) => data.mods[id].leaf).join(", ") || "nothing planned"}</span>
                  </span>
                </button>
              );
            })}
          </div>
        </>
      )}
      <Skipped data={data} />
    </>
  );
}

/** Planned functions that no part of the plan names. */
export function looseFns(data: Data): { id: string; index: number }[] {
  const inPart = new Set((data.flows ?? []).flatMap((f) => [...f.now, ...f.before].map((s) => `${s.m}\u0000${s.fn}`)));
  return Object.entries(data.mods).flatMap(([id, m]) => (m.planned ? m.fns.flatMap((f, index) => (inPart.has(`${id}\u0000${f.name}`) ? [] : [{ id, index }])) : []));
}
