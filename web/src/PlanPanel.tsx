import { useState, type FormEvent, type ReactNode } from "react";
import { ArrowRight, CircleCheck, CircleHelp, CircleX, Link2, Pencil, Plus, Trash2 } from "lucide-react";
import type { Flags, Verdict } from "./flags";
import { Built, Crumbs, Fresh, ModRow, Row, Tabs, Tag, n, type Props } from "./common";
import { FileDiff, FnCode } from "./FnPanel";
import { kindWord, Label } from "./FlowPanel";
import { Body } from "./Panel";
import { Code } from "./Diff";
import { fnSource } from "./source";
import { AnswersView, PlanOverview, tallyThings } from "./PlanSummary";
import { BUILT_WORD, builtSets, entryKey, flagOf, freshId, linkKey, say, type Item, type PlanCtl } from "./plan";
import { fnId, pkgId } from "./model";
import { entryMod } from "./nav";
import type { BuiltGroup, Mod, View } from "./types";

export type P = Props & { plan: PlanCtl };

const PLAN_WORD = { new: "to add", gone: "to delete", changed: "to change", other: "exists today, not in the plan" } as const;
const ASK: [Verdict, string, typeof CircleCheck][] = [
  ["accept", "Accept", CircleCheck],
  ["reject", "Reject", CircleX],
  ["ask", "Ask a question", CircleHelp],
];

const file = (m: Mod) => m.file ?? m.name;

/** Accept, Reject, Ask a question, and a note, for one item of the plan. */
function Answer({ item, flags, note = true }: { item: Item | undefined; flags: Flags; note?: boolean }) {
  const f = item && flags.get(item.key);
  const [text, setText] = useState(f?.note ?? "");
  if (!item) return null;
  const put = (verdict: Verdict | undefined, words: string) => {
    if (!verdict && !words.trim()) flags.remove(item.key);
    else flags.set(flagOf(item, flags, { verdict, note: words }));
  };
  return (
    <div className="answer" role="group" aria-label={`Your answer: ${item.title}`}>
      <div className="answer-btns">
        {ASK.map(([v, label, Icon]) => (
          <button key={v} className={`ans-btn a-${v}`} aria-pressed={f?.verdict === v} onClick={() => put(f?.verdict === v ? undefined : v, text)} title={`${label}: ${item.title}`}>
            <Icon size={14} aria-hidden="true" /> {note ? label : label.replace(" a question", "")}
          </button>
        ))}
      </div>
      {note && (
        <label className="note-box">
          <span>Your note</span>
          <textarea
            rows={2}
            value={text}
            placeholder="Optional. For example: why not reuse the existing parser?"
            onChange={(e) => {
              setText(e.target.value);
              put(f?.verdict, e.target.value);
            }}
          />
        </label>
      )}
    </div>
  );
}

/** One line of text and a button, for rename and add. */
function Field({ label, button, initial = "", placeholder, onDone }: { label: string; button: string; initial?: string; placeholder?: string; onDone: (value: string) => void }) {
  const [v, setV] = useState(initial);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (v.trim() && v.trim() !== initial) {
      onDone(v.trim());
      setV(initial);
    }
  };
  return (
    <form className="field" onSubmit={submit}>
      <label>
        <span>{label}</span>
        <input value={v} placeholder={placeholder} onChange={(e) => setV(e.target.value)} />
      </label>
      <button className="btn" type="submit">
        {button}
      </button>
    </form>
  );
}

function EditBox({ children }: { children: ReactNode }) {
  return (
    <div className="edit-box">
      <h3>
        <Pencil size={12} aria-hidden="true" /> Edit the plan
      </h3>
      {children}
    </div>
  );
}

const itemOf = (p: P, key: string) => p.plan.items.find((i) => i.key === key);

function Why({ text }: { text?: string }) {
  return text ? (
    <p>
      <span className="mut small">What the plan says it is for: </span>
      {text}
    </p>
  ) : null;
}

/** The links of a module, in both directions, each with its answer and, when editing, a way to remove it. */
function Links({ p, id }: { p: P; id: string }) {
  const { data, plan, flags, go } = p;
  const mine = Object.entries(data.edges).filter(([, l]) => l.planned && (l.a === id || l.b === id));
  const section = (title: string, out: boolean) => {
    const rows = mine.filter(([, l]) => (out ? l.a === id : l.b === id));
    return (
      <>
        <h3>{title}</h3>
        {rows.length === 0 && <p className="mut">{out ? "Nothing planned." : "Nothing planned."}</p>}
        {rows.map(([lid, l]) => {
          const other = out ? l.b : l.a;
          return (
            <div key={lid} className="prow">
              <button className="linkish" onClick={() => go({ kind: "mod", id: other })}>
                <code>{file(data.mods[other])}</code>
              </button>
              <span className={`when w-${l.when}`}>{l.when === "now" ? "link to add" : l.when === "before" ? "link to remove" : "exists today"}</span>
              <Built x={l} />
              <Answer item={itemOf(p, linkKey(l.a, l.b))} flags={flags} note={false} />
              {plan.edit && (
                <button className="btn small-btn" onClick={() => plan.edits.push(say.delLink(data, l.a, l.b))}>
                  <Trash2 size={13} aria-hidden="true" /> {l.when === "now" ? "Delete link" : "Remove link"}
                </button>
              )}
            </div>
          );
        })}
      </>
    );
  };
  return (
    <>
      {section("What it will call", true)}
      {section("What will call it", false)}
    </>
  );
}

function ModEdit({ p, id }: { p: P; id: string }) {
  const { data, plan, go } = p;
  const m = data.mods[id];
  const [why, setWhy] = useState("");
  const [stepNo, setStepNo] = useState(m.step ?? Math.max(1, ...data.plan!.steps));
  const { edits } = plan;
  const exists = m.status !== "new";
  return (
    <EditBox>
      {!exists && (
        <>
          <Field label="File name" button="Rename" initial={file(m).split("/").pop()} onDone={(to) => edits.push(say.renameMod(data, id, to))} />
          <button
            className="btn"
            onClick={() => {
              edits.push(say.delMod(data, id));
              go({ kind: "overview" });
            }}
          >
            <Trash2 size={14} aria-hidden="true" /> Delete this module from the plan
          </button>
        </>
      )}
      {exists && (
        <>
          <p className="small mut">This file exists today. Say what the plan does to it.</p>
          <label className="field-line">
            <span>What for, in one line</span>
            <input value={why} placeholder={m.why ?? "One plain sentence"} onChange={(e) => setWhy(e.target.value)} />
          </label>
          <label className="field-line">
            <span>Step</span>
            <input type="number" min={1} value={stepNo} onChange={(e) => setStepNo(Math.max(1, +e.target.value || 1))} />
          </label>
          <div className="flag-acts">
            {(["changed", "gone", "other"] as const).map((s) => (
              <button key={s} className="btn" aria-pressed={m.status === s} disabled={m.status === s} onClick={() => edits.push(say.setStatus(data, id, s, why, stepNo))}>
                {{ changed: "Mark to change", gone: "Mark to delete", other: "Take out of the plan" }[s]}
              </button>
            ))}
          </div>
        </>
      )}
      <Field label="Add a function" button="Add" placeholder="name(arguments)" onDone={(name) => edits.push(say.addFn(data, id, name))} />
      <button className="btn" onClick={() => plan.setLinking(id)}>
        <Link2 size={14} aria-hidden="true" /> Add a link from here
      </button>
      <p className="small mut">Then click the module on the map that this one calls. To remove a link, use the button next to it below.</p>
    </EditBox>
  );
}

function PlanMod({ p, id }: { p: P; id: string }) {
  const { data, plan, flags, go } = p;
  const m = data.mods[id];
  const [tab, setTab] = useState<"plan" | "file">("plan");
  const today = m.status !== "new" ? (m.file_before ?? m.file_now ?? null) : null;
  const entries = data.plan!.entries.filter((e) => e.module_id === id);
  return (
    <>
      <Crumbs go={go} items={[["Summary", { kind: "overview" }], ...(m.group ? [[m.group, { kind: "pkg", group: m.group }] as [string, View]] : []), [m.leaf, null]]} />
      <h2>
        <code>{file(m)}</code>
      </h2>
      <p>
        <Tag kind={m.status}>{PLAN_WORD[m.planned ? m.status : "other"]}</Tag> {m.step != null && m.planned && <Tag kind="other">Step {m.step}</Tag>} <Built x={m} /> <Fresh id={id} />
      </p>
      <Why text={m.why} />
      {m.planned && <Answer key={id} item={itemOf(p, id)} flags={flags} />}
      {plan.edit && <ModEdit p={p} id={id} />}
      {today != null && (
        <Tabs
          items={[
            ["plan", "The plan"],
            ["file", "Whole file"],
          ]}
          value={tab}
          onChange={setTab}
        />
      )}
      {tab === "file" && today != null ? (
        <>
          <p className="mut small">The file as it is today.</p>
          {m.file_before != null && m.file_now != null ? <FileDiff m={m} /> : <Code text={today} kind="same" />}
        </>
      ) : (
        <>
          <h3>Planned functions</h3>
          <p className="mut small">Names only: no code has been written yet.</p>
          {m.fns.length === 0 && <p className="mut">None planned.</p>}
          {m.fns.map((f, index) => (
            <div key={f.name} className="prow">
              <button className="linkish" onClick={() => go({ kind: "fn", id, index })}>
                <code>{f.sig ?? f.name}</code>
              </button>
              <Built x={f} />
              <Fresh id={fnId(id, f.name)} />
              <Answer item={itemOf(p, fnId(id, f.name))} flags={flags} note={false} />
              {plan.edit && (
                <button className="btn small-btn" onClick={() => plan.edits.push(say.delFn(data, id, f.name))}>
                  <Trash2 size={13} aria-hidden="true" /> Delete
                </button>
              )}
            </div>
          ))}
          <Links p={p} id={id} />
          {entries.length > 0 && (
            <>
              <h3>Entry points it handles</h3>
              {entries.map((e) => (
                <Row key={e.label} onClick={() => go({ kind: "entry", label: e.label })} right={<Built x={e} />}>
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

function PlanFn({ p, id, index }: { p: P; id: string; index: number }) {
  const { data, plan, flags, go } = p;
  const m = data.mods[id];
  const f = m.fns[index];
  const code = fnSource(m, f, "now") != null || fnSource(m, f, "before") != null;
  return (
    <>
      <Crumbs go={go} items={[["Summary", { kind: "overview" }], ...(m.group ? [[m.group, { kind: "pkg", group: m.group }] as [string, View]] : []), [m.leaf, { kind: "mod", id }], [f.name, null]]} />
      <h2>
        <code>{f.sig ?? f.name}</code>
      </h2>
      <p>
        <Built x={f} /> <span className="mut small">in {file(m)}</span> <Fresh id={fnId(id, f.name)} />
      </p>
      {m.planned && <Why text={m.why} />}
      {code ? <FnCode key={id + index} m={m} f={f} /> : <p className="note">No code yet. This function is a name in the plan.</p>}
      <Answer key={id + f.name} item={itemOf(p, fnId(id, f.name))} flags={flags} />
      {plan.edit && (
        <EditBox>
          <Field label="Name" button="Rename" initial={f.name} onDone={(to) => plan.edits.push(say.renameFn(data, id, f.name, to))} />
          <button
            className="btn"
            onClick={() => {
              plan.edits.push(say.delFn(data, id, f.name));
              go({ kind: "mod", id });
            }}
          >
            <Trash2 size={14} aria-hidden="true" /> Delete this function
          </button>
        </EditBox>
      )}
      <p className="mut small">A plan names links between modules, not between functions.</p>
      <Links p={p} id={id} />
    </>
  );
}

function AddModule({ p, group = "" }: { p: P; group?: string }) {
  const { data, plan, go } = p;
  const [f, setF] = useState({ file: "", group, why: "", step: Math.max(1, ...data.plan!.steps) });
  const ok = f.file.trim() && !f.file.includes("/");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!ok) return;
    const id = freshId(plan.edits.done);
    plan.edits.push(say.addMod(id, f.file.trim(), f.group.trim().replace(/\/$/, ""), f.why.trim(), f.step));
    setF({ ...f, file: "", why: "" });
    go({ kind: "mod", id });
  };
  const groups = [...new Set(Object.values(data.mods).flatMap((m) => (m.group ? [m.group] : [])))].sort();
  return (
    <form className="edit-box" onSubmit={submit}>
      <h3>
        <Plus size={12} aria-hidden="true" /> Add a module
      </h3>
      <label className="field-line">
        <span>File name</span>
        <input value={f.file} placeholder="billing.py" onChange={(e) => setF({ ...f, file: e.target.value })} />
      </label>
      <label className="field-line">
        <span>Package (folder)</span>
        <input list="packages" value={f.group} placeholder="src/app" onChange={(e) => setF({ ...f, group: e.target.value })} />
        <datalist id="packages">
          {groups.map((g) => (
            <option key={g} value={g} />
          ))}
        </datalist>
      </label>
      <label className="field-line">
        <span>What it is for, in one line</span>
        <input value={f.why} onChange={(e) => setF({ ...f, why: e.target.value })} />
      </label>
      <label className="field-line">
        <span>Build step</span>
        <input type="number" min={1} value={f.step} onChange={(e) => setF({ ...f, step: Math.max(1, +e.target.value || 1) })} />
      </label>
      <button className="btn primary" type="submit" disabled={!ok}>
        Add module
      </button>
    </form>
  );
}

function PlanPkg({ p, group }: { p: P; group: string }) {
  const { data, plan, flags, go } = p;
  const ids = Object.keys(data.mods).filter((id) => data.mods[id].group === group);
  return (
    <>
      <Crumbs
        go={go}
        items={[
          ["Summary", { kind: "overview" }],
          [group, null],
        ]}
      />
      <h2>
        <code>{group}</code>
      </h2>
      <p className="sum">{n(ids.length, "module")} in this package.</p>
      <Answer key={group} item={itemOf(p, pkgId(group))} flags={flags} />
      <h3>Modules</h3>
      {ids.map((id) => (
        <ModRow key={id} data={data} id={id} go={go} />
      ))}
      {plan.edit && <AddModule key={group} p={p} group={group} />}
    </>
  );
}

function PlanLinks({ p }: { p: P }) {
  const { data, arrow, flags, go, plan } = p;
  if (!arrow) return <p className="mut">This arrow is not on the map right now.</p>;
  const pairs = [...new Map(arrow.calls.filter((c) => c.planned).map((c) => [`${c.a}>${c.b}`, c])).values()];
  return (
    <>
      <Crumbs
        go={go}
        items={[
          ["Summary", { kind: "overview" }],
          ["link", null],
        ]}
      />
      <h2>{n(pairs.length, "link")} in this arrow</h2>
      <p className="mut small">An arrow means calls. A box that is still closed stands for every module inside it.</p>
      {pairs.map((c) => (
        <div key={`${c.a}>${c.b}`} className="prow">
          <button className="linkish" onClick={() => go({ kind: "mod", id: c.a })}>
            <code>{file(data.mods[c.a])}</code>
          </button>
          <ArrowRight size={13} aria-label="calls" />
          <button className="linkish" onClick={() => go({ kind: "mod", id: c.b })}>
            <code>{file(data.mods[c.b])}</code>
          </button>
          <span className={`when w-${c.when}`}>{c.when === "now" ? "link to add" : c.when === "before" ? "link to remove" : "exists today"}</span>
          <Built x={c} />
          <Answer item={itemOf(p, linkKey(c.a, c.b))} flags={flags} note={false} />
          {plan.edit && (
            <button className="btn small-btn" onClick={() => plan.edits.push(say.delLink(data, c.a, c.b))}>
              <Trash2 size={13} aria-hidden="true" /> {c.when === "now" ? "Delete link" : "Remove link"}
            </button>
          )}
        </div>
      ))}
    </>
  );
}

function EntryView({ p, label }: { p: P; label: string }) {
  const { data, flags, go } = p;
  const e = data.plan!.entries.find((x) => x.label === label)!;
  return (
    <>
      <Crumbs
        go={go}
        items={[
          ["Summary", { kind: "overview" }],
          [label, null],
        ]}
      />
      <h2>
        <Label text={label} className="route big" />
      </h2>
      <p>
        <Tag kind="other">{kindWord(e.kind)}</Tag>{" "}
        {e.unplanned ? (
          <Built x={e} />
        ) : (
          <>
            <Tag kind={e.status === "removed" ? "gone" : e.status === "changed" ? "changed" : "new"}>{{ added: "to add", removed: "to remove", changed: "to change" }[e.status]}</Tag>{" "}
            {e.step != null && <Tag kind="other">Step {e.step}</Tag>} <Built x={e} />
          </>
        )}
      </p>
      <Why text={e.why} />
      {entryMod(data, label).map((id) => (
        <p key={id}>
          Handled by{" "}
          <button className="linkish" onClick={() => go({ kind: "mod", id })}>
            <code>{file(data.mods[id])}</code>
          </button>
        </p>
      ))}
      {!e.unplanned && <Answer key={label} item={itemOf(p, entryKey(label))} flags={flags} />}
    </>
  );
}

function StepView({ p, n: no }: { p: P; n: number }) {
  const { data, go } = p;
  const ids = Object.keys(data.mods).filter((id) => data.mods[id].planned && data.mods[id].step === no);
  return (
    <>
      <Crumbs
        go={go}
        items={[
          ["Summary", { kind: "overview" }],
          [`Step ${no}`, null],
        ]}
      />
      <h2>Step {no}</h2>
      <p className="sum">{n(ids.length, "module")} built in this step, lit on the map.</p>
      {ids.map((id) => (
        <ModRow key={id} data={data} id={id} go={go} />
      ))}
    </>
  );
}

function GroupView({ p, of }: { p: P; of: BuiltGroup }) {
  const { data, go } = p;
  const things = builtSets(data)[of];
  return (
    <>
      <Crumbs
        go={go}
        items={[
          ["Summary", { kind: "overview" }],
          [BUILT_WORD[of], null],
        ]}
      />
      <h2>{BUILT_WORD[of]}</h2>
      <p className="sum">{tallyThings(things)}, lit on the map.</p>
      {things.map((t, i) => (
        <Row key={i} onClick={() => go(t.view)}>
          <span className="mut">{t.kind}</span>
          <code>{t.title}</code>
        </Row>
      ))}
    </>
  );
}

/** The panel of a page that shows a plan: answering and editing take the place of flags. */
export function PlanBody(p: P) {
  const v = p.view;
  const { data } = p;
  switch (v.kind) {
    case "answers":
      return <AnswersView p={p} />;
    case "mod":
      return <PlanMod key={v.id} p={p} id={v.id} />;
    case "fn":
      return <PlanFn p={p} id={v.id} index={v.index} />;
    case "pkg":
      return <PlanPkg p={p} group={v.group} />;
    case "link":
      return p.arrow && p.arrow.planned > 0 ? <PlanLinks p={p} /> : <Body {...p} />;
    case "entry":
      return <EntryView p={p} label={v.label} />;
    case "step":
      return <StepView p={p} n={v.n} />;
    case "group":
      return <GroupView p={p} of={v.of} />;
    case "overview":
      return <PlanOverview p={p} add={<AddModule p={p} />} />;
    default:
      return data ? <Body {...p} /> : null;
  }
}
