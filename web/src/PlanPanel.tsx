import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowRight, ChevronRight, CircleCheck, CircleHelp, CirclePlus, CircleX, Replace } from "lucide-react";
import { SAID, WORD as ANSWER_WORD, callKey, type Answers } from "./answers";
import { Built, Crumbs, ModRow, Row, Tabs, Tag, n, trail, type Props } from "./common";
import { TourBar } from "./FnPanel";
import { kindWord, Label } from "./FlowPanel";
import { Body } from "./Panel";
import { Code } from "./Diff";
import { fnSource, startLine } from "./source";
import { AnswersView, PlanOverview } from "./PlanSummary";
import { allCalls } from "./model";
import { entryMod, stopsOf } from "./nav";
import { partBox } from "./lens";
import { PartLinks } from "./PartsPanel";
import type { Data, Fn, FnKind, Mod, PlanCall, Step, Stop, Verdict, View } from "./types";

export type P = Props & { plan: Answers };

export const PLAN_WORD = { new: "to add", gone: "to delete", changed: "to change", other: "exists today, not in the plan" } as const;
export const FN_WORD: Record<FnKind, string> = { new: "to add", gone: "to delete", sig: "to change", body: "to change" };
const ICON: Record<Verdict, typeof CircleCheck> = { accept: CircleCheck, reject: CircleX, ask: CircleHelp, more: CirclePlus };
const KEY: Record<Verdict, string> = { accept: "a", reject: "x", ask: "q", more: "m" };

const file = (m: Mod) => m.file ?? m.name;

/** "new in round 2" on a thing the plan added or changed since the answers were last sent. */
export function RoundTag({ plan, k }: { plan: Answers; k: string | undefined }) {
  const how = k ? plan.round.fresh[k] : undefined;
  return how ? (
    <span className="tag t-round" title="Since you last sent your answers">
      {how === "new" ? "new" : "changed"} in round {plan.round.n}
    </span>
  ) : null;
}

/** The functions "Call this instead" offers: the ones in the same file first, then every other the plan or the code has. */
function Instead({ data, call, onPick, onCancel }: { data: Data; call: PlanCall; onPick: (to: string) => void; onCancel: () => void }) {
  const [q, setQ] = useState("");
  const box = useRef<HTMLInputElement>(null);
  useEffect(() => box.current?.focus(), []);
  const all = useMemo(() => {
    const home = call.to.slice(0, call.to.indexOf(":") + 1);
    const names = (data.plan?.names ?? []).filter((x) => x !== call.to);
    return [...names.filter((x) => x.startsWith(home)), ...names.filter((x) => !x.startsWith(home))];
  }, [data, call.to]);
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const hits = all.filter((x) => words.every((w) => x.toLowerCase().includes(w)));
  return (
    <div className="instead" role="group" aria-label={`What to call instead of ${call.fn}`}>
      <label className="note-box">
        <span>Call this instead · click one, or type to find it</span>
        <input
          ref={box}
          value={q}
          placeholder="Part of a file or function name"
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (hits[0] || q.trim())) onPick(hits.length === 1 ? hits[0] : q.trim());
            else if (e.key === "Escape") {
              e.stopPropagation();
              onCancel();
            }
          }}
        />
      </label>
      <div className="instead-list">
        {hits.slice(0, 40).map((x) => (
          <button key={x} className="instead-row" onClick={() => onPick(x)}>
            <span className="mut small">{x.slice(0, x.indexOf(":"))}</span> <code>{x.slice(x.indexOf(":") + 1)}</code>
          </button>
        ))}
        {hits.length > 40 && <span className="mut small">and {hits.length - 40} more: type to narrow the list.</span>}
        {!hits.length && q.trim() && (
          <button className="instead-row" onClick={() => onPick(q.trim())}>
            Use what you typed: <code>{q.trim()}</code>
          </button>
        )}
      </div>
      <button className="btn" onClick={onCancel}>
        Cancel
      </button>
    </div>
  );
}

/**
 * The answer to one thing of the plan. No answer means no objection, so the buttons are for saying
 * that something is wrong: not needed, a question, more detail. A pressed button, pressed again, takes
 * the answer back.
 */
export function AnswerBox({ p, k, which, call, small, main }: { p: P; k: string | undefined; which?: Verdict[]; call?: PlanCall; small?: boolean; main?: boolean }) {
  const { plan, data } = p;
  const item = plan.item(k);
  const a = plan.get(k);
  const [note, setNote] = useState(a?.note ?? "");
  const [open, setOpen] = useState(false);
  const [picking, setPicking] = useState(false);
  const area = useRef<HTMLTextAreaElement>(null);
  // the note follows the answer when it is changed from the map or by a key
  const [shown, setShown] = useState(a?.note ?? "");
  if ((a?.note ?? "") !== shown) {
    setShown(a?.note ?? "");
    setNote(a?.note ?? "");
  }
  if (!item || !k) return null;
  const put = (verdict: Verdict) => {
    if (a?.verdict === verdict && !a.instead) return plan.set(k, null);
    plan.set(k, { verdict, ...(note.trim() ? { note } : {}) });
    if (verdict === "ask") {
      setOpen(true);
      setTimeout(() => area.current?.focus(), 0);
    }
  };
  const buttons = which ?? ["accept", "reject", "ask", "more"];
  const withNote = !!a && (open || a.verdict === "ask" || !!a.note);
  return (
    <div className={`answer${small ? " small-answer" : ""}`} role="group" aria-label={`Your answer: ${item.name}`} data-answer={main ? "main" : undefined}>
      <div className="answer-btns">
        {buttons.map((v) => {
          const Icon = ICON[v];
          const on = a?.verdict === v && !(v === "reject" && a.instead);
          return (
            <button key={v} className={`ans-btn a-${v}`} aria-pressed={on} onClick={() => put(v)} title={`${ANSWER_WORD[v]}${main ? ` (${KEY[v]})` : ""}`}>
              <Icon size={14} aria-hidden="true" /> {v === "ask" ? "Ask" : ANSWER_WORD[v]}
              {main && <kbd>{KEY[v]}</kbd>}
            </button>
          );
        })}
        {call && (
          <button className="ans-btn a-reject" aria-pressed={!!a?.instead} onClick={() => (a?.instead ? plan.set(k, null) : setPicking(true))}>
            <Replace size={14} aria-hidden="true" /> Call this instead
          </button>
        )}
        {a && !withNote && (
          <button
            className="linkish small"
            onClick={() => {
              setOpen(true);
              setTimeout(() => area.current?.focus(), 0);
            }}
          >
            add a note
          </button>
        )}
      </div>
      {a?.instead && (
        <p className="small instead-said">
          Call <code>{a.instead}</code> instead.{" "}
          <button className="linkish" onClick={() => setPicking(true)}>
            Change
          </button>
        </p>
      )}
      {picking && call && (
        <Instead
          data={data}
          call={call}
          onCancel={() => setPicking(false)}
          onPick={(to) => {
            plan.set(k, { verdict: "reject", instead: to, ...(note.trim() ? { note } : {}) });
            setPicking(false);
          }}
        />
      )}
      {withNote && (
        <label className="note-box">
          <span>{a.verdict === "ask" ? "Your question" : "Your note (optional)"}</span>
          <textarea
            ref={area}
            rows={2}
            value={note}
            placeholder={a.verdict === "ask" ? "For example: why not reuse the existing parser?" : "For example: the caller already does this."}
            onChange={(e) => {
              setNote(e.target.value);
              setShown(e.target.value);
              plan.set(k, { ...a, note: e.target.value });
            }}
          />
        </label>
      )}
    </div>
  );
}

function Why({ text }: { text?: string }) {
  return text ? <p className="plan-why">{text}</p> : null;
}

const fnView = (data: Data, mod: string, fn: string, flow: { index: number; stop: Stop } | undefined, mode: Props["mode"]): View => {
  const at = flow ? stopsOf(data, flow.index, mode).find((w) => w.step.m === mod && w.step.fn === fn) : undefined;
  if (flow && at) return { kind: "flow", index: flow.index, stop: at.stop };
  const index = data.mods[mod]?.fns.findIndex((f) => f.name === fn) ?? -1;
  return index >= 0 ? { kind: "fn", id: mod, index } : { kind: "mod", id: mod };
};

/** A planned call in a row: where it goes, whether today's code already makes it, and the answer. */
function CallRow({ p, f, c, flow, lead }: { p: P; f: Fn; c: PlanCall; flow?: { index: number; stop: Stop }; lead?: string }) {
  const { data, go, mode } = p;
  void f;
  return (
    <div className={`prow${p.plan.get(c.key)?.verdict === "reject" ? " struck" : ""}`}>
      {lead && <span>{lead}</span>}
      <button className="linkish" onClick={() => go(fnView(data, c.m, c.fn, flow, mode))} title={`Open ${c.fn}`}>
        <code>{c.fn}</code>
      </button>
      <span className="mut small">in {file(data.mods[c.m])}</span>
      <span className={`when w-${c.when}`}>{c.when === "both" ? "already called today" : "call to add"}</span>
      <RoundTag plan={p.plan} k={c.key} />
      <AnswerBox key={c.key} p={p} k={c.key} which={["reject", "ask"]} call={c} small />
    </div>
  );
}

/** What the plan says a function does: one line, then step by step, then the calls. Shared with the page that compares the plan with what was built. */
export function Planned({ p, id, f, flow }: { p: P; id: string; f: Fn; flow?: { index: number; stop: Stop } }) {
  const { data, go, mode } = p;
  const calls = f.calls ?? [];
  const inSteps = new Set((f.steps ?? []).flatMap((s) => (s.call ? [s.call] : [])));
  const rest = calls.filter((c) => !inSteps.has(c.to));
  const callers = allCalls(data).filter((c) => c.b === id && c.fb === f.name && c.fa && !(c.a === id && c.fa === f.name));
  return (
    <>
      {!!f.steps?.length && (
        <>
          <h3>What it does, step by step</h3>
          <ol className="plan-steps">
            {f.steps.map((s) => {
              const c = s.call ? calls.find((x) => x.to === s.call) : undefined;
              return (
                <li key={s.key} className={p.plan.get(c ? c.key : s.key)?.verdict === "reject" ? "struck" : ""}>
                  {c ? (
                    <CallRow p={p} f={f} c={c} flow={flow} lead={s.text ? `${s.text}: calls` : "Calls"} />
                  ) : (
                    <div className="prow">
                      <span>{s.text}</span>
                      <RoundTag plan={p.plan} k={s.key} />
                      <AnswerBox key={s.key} p={p} k={s.key} which={["reject", "ask"]} small />
                    </div>
                  )}
                </li>
              );
            })}
          </ol>
        </>
      )}
      {rest.length > 0 && (
        <>
          <h3>{f.steps?.length ? "Also calls" : "Calls"}</h3>
          {rest.map((c) => (
            <CallRow key={c.key} p={p} f={f} c={c} flow={flow} />
          ))}
        </>
      )}
      {callers.length > 0 && (
        <>
          <h3>Is called by</h3>
          {callers.map((c) => (
            <Row key={c.a + c.fa} onClick={() => go(fnView(data, c.a, c.fa, flow, mode))} right={<span className={`when w-${c.when}`}>{c.when === "both" ? "already today" : "call to add"}</span>}>
              <span className="mut">{data.mods[c.a].name}</span>
              <code>{c.fa}</code>
            </Row>
          ))}
        </>
      )}
    </>
  );
}

/** The parts of the plan a function is in, other than the one being walked. */
function InParts({ p, id, name, now }: { p: P; id: string; name: string; now: number | null }) {
  const { data, go } = p;
  const list = (data.flows ?? []).flatMap((f, index) => (index !== now && [...f.now, ...f.before].some((s) => s.m === id && s.fn === name) ? [index] : []));
  if (!list.length) return now === null ? <p className="mut small">In no part of the plan.</p> : null;
  return (
    <p className="small on-flows">
      <span className="mut">{now === null ? "In the part:" : "Also in the part:"}</span>{" "}
      {list.map((index) => (
        <button key={index} className="linkish" onClick={() => go({ kind: "flow", index })}>
          {data.flows![index].label}
        </button>
      ))}
    </p>
  );
}

/** Who uses a planned variable: the functions the plan says do, and those that use it in today's code. */
function PlanUsedBy({ p, f }: { p: P; f: Fn }) {
  const { data, go } = p;
  const [now, was] = [f.used_now ?? [], f.used_before ?? []];
  const row = (u: string, say: string) => {
    const [mod, fn] = u.split(" · ");
    const id = Object.keys(data.mods).find((k) => data.mods[k].name === mod);
    const at = id ? data.mods[id].fns.findIndex((x) => x.name === fn) : -1;
    const body = (
      <>
        <span className="mut">{mod}</span> <code>{fn}</code> <span className="mut small">{say}</span>
      </>
    );
    return id ? (
      <Row key={u + say} onClick={() => go(at >= 0 ? { kind: "fn", id, index: at } : { kind: "mod", id })}>
        {body}
      </Row>
    ) : (
      <div key={u + say} className="prow">
        {body}
      </div>
    );
  };
  return (
    <>
      <h3>Used by</h3>
      {now.length === 0 && <p className="mut small">{f.kind === "gone" ? "The plan deletes it." : "The plan names no function that uses it."}</p>}
      {now.map((u) => row(u, "the plan says it uses this"))}
      {was.filter((u) => !now.includes(u)).map((u) => row(u, "uses it in today's code"))}
      {(f.users?.[0] ?? 0) > was.length && (
        <p className="mut small">
          The first {was.length.toLocaleString()} of {f.users![0].toLocaleString()} functions that use it today are named.
        </p>
      )}
    </>
  );
}

function PlanFn({ p, id, index, flow }: { p: P; id: string; index: number; flow?: { index: number; stop: Stop } }) {
  const { data, plan, go, mode, lens } = p;
  const m = data.mods[id];
  const f = m.fns[index];
  const today = fnSource(m, f, "before");
  const sig = f.sig ?? f.name;
  const changed = f.var ? !!f.before && f.kind !== "new" : f.before && f.sig && f.before !== f.sig && f.kind !== "new";
  return (
    <>
      <Crumbs
        go={go}
        items={
          flow
            ? [
                ["The plan", { kind: "overview" }],
                [data.flows![flow.index].label, { kind: "flow", index: flow.index }],
                [`Step ${flow.stop.n}: ${f.name}`, null],
              ]
            : [["The plan", { kind: "overview" } as View], ...trail(data, lens, id, f.name).slice(1)]
        }
      />
      <TourBar data={data} agent={lens.agent} view={flow ? { kind: "flow", index: flow.index, stop: flow.stop } : { kind: "fn", id, index }} mode={mode} go={go} />
      <h2>
        <code>{f.var ? f.name : sig}</code>
      </h2>
      <p>
        <Tag kind={f.kind}>{FN_WORD[f.kind]}</Tag> <RoundTag plan={plan} k={f.key} />{" "}
        <span className="mut small">
          {f.var ? "variable " : ""}in {file(m)}
        </span>
      </p>
      {f.var && f.now && (
        <p className="small">
          Will be: <code>{f.now}</code>
        </p>
      )}
      {changed && (
        <p className="small mut">
          Today: <code>{f.before}</code>
        </p>
      )}
      {f.does ? (
        <p className="plan-does">{f.does}</p>
      ) : (
        <p className="mut small">{f.var ? "The plan does not say what this variable is for." : "The plan does not say what this function does."} Ask for more detail if you need it.</p>
      )}
      <AnswerBox key={f.key} p={p} k={f.key} main />
      {f.var ? <PlanUsedBy p={p} f={f} /> : <Planned p={p} id={id} f={f} flow={flow} />}
      <InParts p={p} id={id} name={f.name} now={flow?.index ?? null} />
      {today != null ? (
        <>
          <h3>{f.kind === "gone" ? `The code the plan deletes` : `The code today`}</h3>
          <Code text={today} kind={f.kind === "gone" ? "del" : "same"} start={startLine(m, f, "before")} file={m.file ?? undefined} />
        </>
      ) : (
        <p className="mut small">No code yet: nothing is written until you approve the plan.</p>
      )}
    </>
  );
}

function PlanMod({ p, id }: { p: P; id: string }) {
  const { data, plan, go } = p;
  const m = data.mods[id];
  const [tab, setTab] = useState<"plan" | "file">("plan");
  const today = m.status !== "new" ? (m.file_before ?? null) : null;
  const entries = data.plan!.entries.filter((e) => e.module_id === id);
  const links = Object.values(data.edges).filter((l) => l.key && (l.a === id || l.b === id));
  return (
    <>
      <Crumbs go={go} items={[["The plan", { kind: "overview" }], ...(m.group ? [[m.group, { kind: "pkg", group: m.group }] as [string, View]] : []), [m.leaf, null]]} />
      <h2>
        <code>{file(m)}</code>
      </h2>
      <p>
        <Tag kind={m.status}>{PLAN_WORD[m.planned ? m.status : "other"]}</Tag> {m.step != null && m.planned && data.plan!.steps.length > 1 && <Tag kind="other">Build step {m.step}</Tag>}{" "}
        <RoundTag plan={plan} k={m.key} />
      </p>
      <Why text={m.why} />
      {m.planned && <AnswerBox key={id} p={p} k={m.key} which={["accept", "reject", "ask"]} main />}
      {today != null && (
        <Tabs
          items={[
            ["plan", "The plan"],
            ["file", "The file today"],
          ]}
          value={tab}
          onChange={setTab}
        />
      )}
      {tab === "file" && today != null ? (
        <Code text={today} kind="same" file={m.file ?? undefined} />
      ) : (
        <>
          <h3>{m.fns.length > 0 && m.fns.every((f) => f.var) ? "Planned variables" : m.fns.some((f) => f.var) ? "Planned functions and variables" : "Planned functions"}</h3>
          {m.fns.length === 0 && <p className="mut">{m.planned ? "The plan names no function in this file." : "The plan changes nothing here. Planned code calls into it."}</p>}
          {m.fns.map((f, index) => (
            <Row key={f.name} onClick={() => go({ kind: "fn", id, index })} right={<Tag kind={f.kind}>{FN_WORD[f.kind]}</Tag>}>
              <code>{f.sig ?? f.name}</code>
              {f.var && f.now && <code className="mut var-value">{f.now}</code>}
              {f.does && <span className="mut small">{f.does}</span>}
              <RoundTag plan={plan} k={f.key} />
              {plan.get(f.key) && <span className={`when ans-w-${plan.get(f.key)!.verdict}`}>{SAID[plan.get(f.key)!.verdict]}</span>}
            </Row>
          ))}
          {links.length > 0 && (
            <>
              <h3>Links between files that the plan names</h3>
              {links.map((l) => (
                <div key={l.key} className="prow">
                  <button className="linkish" onClick={() => go({ kind: "mod", id: l.a === id ? l.b : l.a })}>
                    <code>{file(data.mods[l.a])}</code> <ArrowRight size={13} aria-label="calls" /> <code>{file(data.mods[l.b])}</code>
                  </button>
                  <span className={`when w-${l.when}`}>{l.when === "now" ? "link to add" : l.when === "before" ? "link to remove" : "exists today"}</span>
                  <AnswerBox key={l.key} p={p} k={l.key} which={["reject", "ask"]} small />
                </div>
              ))}
            </>
          )}
          {entries.length > 0 && (
            <>
              <h3>Commands and routes it handles</h3>
              {entries.map((e) => (
                <Row key={e.label} onClick={() => go({ kind: "entry", label: e.label })}>
                  <Label text={e.label} />
                </Row>
              ))}
            </>
          )}
        </>
      )}
    </>
  );
}

/** An arrow of the plan: the calls in it, each with its answer. */
function PlanLinks({ p }: { p: P }) {
  const { data, arrow, go, mode } = p;
  if (!arrow) return <p className="mut">This arrow is not on the map right now.</p>;
  const whole = [...new Map(arrow.calls.filter((c) => !c.fa).map((c) => [`${c.a}>${c.b}`, c])).values()];
  const named = arrow.calls.filter((c) => c.fa);
  const planned = (a: string, fa: string, to: string) => data.mods[a]?.fns.find((f) => f.name === fa)?.calls?.find((c) => c.key === to);
  return (
    <>
      <Crumbs
        go={go}
        items={[
          ["The plan", { kind: "overview" }],
          ["arrow", null],
        ]}
      />
      <h2>{n(named.length + whole.length, named.length > 0 && !whole.length && named.every((c) => c.use) ? "planned use" : "planned call")} in this arrow</h2>
      {named.map((c) => {
        const k = callKey(data, c.a, c.fa, c.b, c.fb);
        const pc = planned(c.a, c.fa, k);
        return (
          <div key={k} className={`prow${p.plan.get(k)?.verdict === "reject" ? " struck" : ""}`}>
            <button className="linkish" onClick={() => go(fnView(data, c.a, c.fa, undefined, mode))}>
              <code>{c.fa}</code>
            </button>
            <ArrowRight size={13} aria-label={c.use ? "uses" : "calls"} />
            <button className="linkish" onClick={() => go(fnView(data, c.b, c.fb, undefined, mode))}>
              <code>{c.fb}</code>
            </button>
            <span className={`when w-${c.when}`}>
              {c.use
                ? c.when === "now"
                  ? "use to add"
                  : c.when === "before"
                    ? "use to remove"
                    : "already used today"
                : c.when === "now"
                  ? "call to add"
                  : c.when === "before"
                    ? "call to remove"
                    : "already called today"}
            </span>
            {pc && <AnswerBox key={k} p={p} k={k} which={["reject", "ask"]} call={pc} small />}
          </div>
        );
      })}
      {whole.map((c) => {
        const l = Object.values(data.edges).find((e) => e.a === c.a && e.b === c.b);
        return (
          <div key={`${c.a}>${c.b}`} className="prow">
            <button className="linkish" onClick={() => go({ kind: "mod", id: c.a })}>
              <code>{file(data.mods[c.a])}</code>
            </button>
            <ArrowRight size={13} aria-label="calls" />
            <button className="linkish" onClick={() => go({ kind: "mod", id: c.b })}>
              <code>{file(data.mods[c.b])}</code>
            </button>
            <span className={`when w-${c.when}`}>{c.when === "now" ? "link to add" : c.when === "before" ? "link to remove" : "exists today"}</span>
            <AnswerBox key={l?.key} p={p} k={l?.key} which={["reject", "ask"]} small />
          </div>
        );
      })}
    </>
  );
}

/** A command or route of the plan. Also shown on the page that compares the plan with what was built. */
export function EntryView({ p, label }: { p: Props; label: string }) {
  const { data, go } = p;
  const e = data.plan!.entries.find((x) => x.label === label)!;
  return (
    <>
      <Crumbs
        go={go}
        items={[
          [data.built ? "Whole change" : "The plan", { kind: "overview" }],
          [label, null],
        ]}
      />
      <h2>
        <Label text={label} className="route big" />
      </h2>
      <p>
        <Tag kind="other">{kindWord(e.kind)}</Tag>{" "}
        {e.unplanned ? (
          <Built x={e} how={e.status === "removed" ? "removed" : e.status === "changed" ? "edited" : undefined} />
        ) : (
          <>
            <Tag kind={e.status === "removed" ? "gone" : e.status === "changed" ? "changed" : "new"}>{{ added: "to add", removed: "to remove", changed: "to change" }[e.status]}</Tag> <Built x={e} />{" "}
            {p.plan && <RoundTag plan={p.plan} k={e.key} />}
          </>
        )}
      </p>
      <Why text={e.why} />
      {entryMod(data, label).map((id) => (
        <p key={id}>
          Handled in{" "}
          <button className="linkish" onClick={() => go({ kind: "mod", id })}>
            <code>{file(data.mods[id])}</code>
          </button>
        </p>
      ))}
      {p.plan && !e.unplanned && <AnswerBox key={label} p={p as P} k={e.key} which={["accept", "reject", "ask"]} main />}
    </>
  );
}

/** The planned files of one build step. */
export function StepView({ p, n: no }: { p: Props; n: number }) {
  const { data, go } = p;
  const ids = Object.keys(data.mods).filter((id) => data.mods[id].planned && data.mods[id].step === no);
  return (
    <>
      <Crumbs
        go={go}
        items={[
          [data.built ? "Whole change" : "The plan", { kind: "overview" }],
          [`Build step ${no}`, null],
        ]}
      />
      <h2>Build step {no}</h2>
      <p className="sum">{n(ids.length, "file")} in this step of the plan's build order, lit on the map.</p>
      {ids.map((id) => (
        <ModRow key={id} data={data} id={id} go={go} />
      ))}
    </>
  );
}

/** One part of the plan: why it is there, and its functions in the order they run. */
function PlanPart({ p, index }: { p: P; index: number }) {
  const { data, plan, go, mode, lens } = p;
  const f = data.flows![index];
  const stops = stopsOf(data, index, mode === "before" ? "before" : "change");
  const stopOf = (s: Step, side: "before" | "now") => stops.find((w) => w.stop.side === side && w.step.m === s.m && w.step.fn === s.fn)?.stop;
  const seen = new Set(f.now.map((s) => s.id));
  // what runs after the plan, then what the plan deletes
  const rows = [...f.now.map((s) => ({ s, side: "now" as const })), ...f.before.filter((s) => !seen.has(s.id)).map((s) => ({ s, side: "before" as const }))];
  const first = stops[0];
  return (
    <>
      <Crumbs
        go={go}
        items={[
          ["The plan", { kind: "overview" }],
          [f.label, null],
        ]}
      />
      <h2>{f.label}</h2>
      <p>
        <Tag kind="other">Part of the plan</Tag> <RoundTag plan={plan} k={f.key} />
        {f.skim && <span className="mut small"> The agent says this part is mechanical and safe to skim.</span>}
        {f.derived && <span className="mut small"> Made from the build order: the plan names no parts.</span>}
      </p>
      <Why text={f.why} />
      <AnswerBox key={f.key} p={p} k={f.key} main />
      {lens.parts && <PartLinks key={index} data={data} lens={lens} id={partBox(index)} mode={mode} go={go} />}
      {first && (
        <button className="btn primary" onClick={() => go({ kind: "flow", index, stop: first.stop })} title="Open the first function of this part. Then n and p move along it.">
          Walk this part <ChevronRight size={14} aria-hidden="true" />
        </button>
      )}
      <h3>{rows.some(({ s }) => s.v) ? "Its functions and variables, in the order they run" : "Its functions, in the order they run"}</h3>
      <div className="part-fns">
        {rows.map(({ s, side }, i) => {
          const fn = s.m ? data.mods[s.m].fns.find((x) => x.name === s.fn) : undefined;
          const a = plan.get(fn?.key);
          const stop = stopOf(s, side);
          const body = (
            <>
              <span className="step-main">
                <span className="mut small">{s.m ? file(data.mods[s.m]) : s.mod}</span>
                <code>{fn?.sig ?? s.fn}</code>
                {fn?.var && fn.now && <code className="mut var-value">{fn.now}</code>}
                {fn?.does && <span className="small">{fn.does}</span>}
                <span className="step-tags">
                  <Tag kind={fn ? fn.kind : "other"}>{fn ? FN_WORD[fn.kind] : s.m ? "exists today, not changed" : "not in the code or the plan"}</Tag>
                  <RoundTag plan={plan} k={fn?.key} />
                  {a && <span className={`when ans-w-${a.verdict}`}>{SAID[a.verdict]}</span>}
                </span>
              </span>
            </>
          );
          const style = { marginLeft: Math.min(s.d, 4) * 12 };
          const kind = !fn ? "other" : fn.kind === "new" ? "new" : fn.kind === "gone" ? "gone" : "changed";
          return s.m ? (
            <button key={i} className={`step t-${kind}`} style={style} onClick={() => go(stop ? { kind: "flow", index, stop } : fnView(data, s.m!, s.fn, undefined, mode))}>
              {body}
            </button>
          ) : (
            <div key={i} className={`step t-${kind}`} style={style}>
              {body}
            </div>
          );
        })}
      </div>
      {!!f.unknown?.length && (
        <p className="note small">
          Named by this part, but not in the plan or the code: <code>{f.unknown.join(", ")}</code>.
        </p>
      )}
    </>
  );
}

/** The panel of a plan that is being answered: the plan's own words and the answers take the place of code and flags. */
export function PlanBody(p: P) {
  const v = p.view;
  switch (v.kind) {
    case "answers":
      return <AnswersView p={p} />;
    case "mod":
      return <PlanMod key={v.id} p={p} id={v.id} />;
    case "fn":
      return <PlanFn key={v.id + v.index} p={p} id={v.id} index={v.index} />;
    case "flow": {
      const s = v.stop ? p.data.flows?.[v.index]?.[v.stop.side][v.stop.n - 1] : undefined;
      const index = s?.m ? p.data.mods[s.m].fns.findIndex((f) => f.name === s.fn) : -1;
      if (v.stop && s?.m && index >= 0) return <PlanFn key={`${v.index}:${v.stop.side}:${v.stop.n}`} p={p} id={s.m} index={index} flow={{ index: v.index, stop: v.stop }} />;
      return <PlanPart key={v.index} p={p} index={v.index} />;
    }
    case "link":
      return p.arrow && p.arrow.planned > 0 ? <PlanLinks p={p} /> : <Body {...p} />;
    case "entry":
      return <EntryView p={p} label={v.label} />;
    case "step":
      return <StepView p={p} n={v.n} />;
    case "overview":
      return <PlanOverview p={p} />;
    default:
      return <Body {...p} />;
  }
}
