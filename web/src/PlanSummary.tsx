import { useState, type ReactNode } from "react";
import { CircleCheck, ClipboardCopy, Download } from "lucide-react";
import { Crumbs, Row, Skipped, n } from "./Panel";
import type { P } from "./PlanPanel";
import { BUILT_WORD, answerCounts, builtSets, flagOf, planFile, planMarkdown, VERDICT, type Thing } from "./plan";
import { entryMod } from "./nav";

function save(name: string, text: string, type: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type }));
  a.download = name;
  a.click();
  URL.revokeObjectURL(a.href);
}

/** Every answer and edit in one place, with the buttons that hand them back. */
export function AnswersView({ p }: { p: P }) {
  const { data, plan, flags, go } = p;
  const done = plan.edits.done;
  const md = planMarkdown(data, plan.items, flags, done);
  const [copied, setCopied] = useState(false);
  const { answered, total } = answerCounts(plan.items, flags);
  const open = plan.items.filter((i) => !flags.get(i.key)?.verdict);
  return (
    <>
      <Crumbs
        go={go}
        items={[
          ["Summary", { kind: "overview" }],
          ["Your answers", null],
        ]}
      />
      <h2>Your answers</h2>
      <p className="sum">
        {answered} of {total} answered.
      </p>
      <p className="mut small">Kept in this browser. Copy them back to the AI that wrote the plan: it re-plans from your answers and your edits.</p>
      <div className="flag-acts">
        <button
          className="btn primary"
          onClick={() =>
            navigator.clipboard.writeText(md).then(
              () => setCopied(true),
              () => setCopied(false),
            )
          }
        >
          <ClipboardCopy size={14} aria-hidden="true" /> {copied ? "Copied" : "Copy for the AI"}
        </button>
        <button className="btn" onClick={() => save("changemap-plan-review.md", md, "text/markdown")}>
          <Download size={14} aria-hidden="true" /> Download .md
        </button>
        <button className="btn" onClick={() => save("plan.json", JSON.stringify(planFile(data), null, 2) + "\n", "application/json")}>
          <Download size={14} aria-hidden="true" /> Download edited plan.json
        </button>
      </div>
      {open.length > 0 && (
        <button className="btn" onClick={() => flags.set(...open.map((i) => flagOf(i, flags, { verdict: "accept" })))}>
          <CircleCheck size={14} aria-hidden="true" /> Accept everything not yet answered ({open.length})
        </button>
      )}
      {done.length > 0 && (
        <>
          <h3>What you changed</h3>
          <ul className="story">
            {done.map((e, i) => (
              <li key={i}>You changed: {e.say}.</li>
            ))}
          </ul>
        </>
      )}
      <h3>Every item</h3>
      {plan.items.map((i) => {
        const f = flags.get(i.key);
        return (
          <Row key={i.key} onClick={() => go(i.view)} right={<span className={`when ans-w-${f?.verdict ?? "none"}`}>{f?.verdict ? VERDICT[f.verdict] : "Not answered"}</span>}>
            <span className="mut small">{i.kind}</span>
            <span>{i.title}</span>
            {f?.note.trim() && <span className="mut small">{f.note.trim()}</span>}
          </Row>
        );
      })}
      <h3>What will be copied</h3>
      <pre className="md">{md}</pre>
    </>
  );
}

export const tallyThings = (things: Thing[]) =>
  (["module", "function", "link"] as const).flatMap((k) => (things.some((t) => t.kind === k) ? [n(things.filter((t) => t.kind === k).length, k)] : [])).join(", ") || "nothing";

export function PlanOverview({ p, add }: { p: P; add: ReactNode }) {
  const { data, plan, go } = p;
  const plan_ = data.plan!;
  const mods = Object.entries(data.mods).filter(([, m]) => m.planned);
  const count = (s: string) => mods.filter(([, m]) => m.status === s).length;
  const links = Object.values(data.edges).filter((l) => l.planned);
  const sets = data.built ? builtSets(data) : null;
  const { answered, total } = answerCounts(plan.items, p.flags);
  return (
    <>
      <h2>{plan_.title}</h2>
      <p className="note small">{plan_.note}</p>
      <ul className="story">
        <li>
          <b>{count("new")}</b> modules to add, <b>{count("changed")}</b> to change, <b>{count("gone")}</b> to delete.
        </li>
        <li>
          <b>{links.filter((l) => l.when === "now").length}</b> links to add, <b>{links.filter((l) => l.when === "before").length}</b> to remove.
        </li>
        <li>
          You have answered {answered} of {total} items.
        </li>
      </ul>
      {plan.edit && add}
      {sets && (
        <>
          <h3>Plan against what was built</h3>
          {(["built", "missing", "unplanned"] as const).map((g) => (
            <div key={g} className={`group-card g-${g}`}>
              <button className="linkish" onClick={() => go({ kind: "group", of: g })}>
                <b>{BUILT_WORD[g]}</b> · {tallyThings(sets[g])}
              </button>
              {sets[g].slice(0, 5).map((t, i) => (
                <button key={i} className="linkish block" onClick={() => go(t.view)}>
                  <span className="mut small">{t.kind}</span> <code>{t.title}</code>
                </button>
              ))}
              {sets[g].length > 5 && <span className="mut small">and {sets[g].length - 5} more</span>}
            </div>
          ))}
        </>
      )}
      <h3>Build order · click a step to light it up</h3>
      <div className="cards">
        {plan_.steps.map((no) => {
          const ids = mods.filter(([, m]) => m.step === no).map(([id]) => id);
          const cmds = plan_.entries.filter((e) => e.step === no).length;
          return (
            <button key={no} className="card" onClick={() => go({ kind: "step", n: no })}>
              <span className="card-main">
                <b>Step {no}</b>
                <span className="mut">{[ids.map((id) => data.mods[id].leaf).join(", "), cmds && `${n(cmds, "command or route")}`].filter(Boolean).join(" and ") || "nothing planned"}</span>
              </span>
            </button>
          );
        })}
      </div>
      {plan_.entries.length > 0 && (
        <>
          <h3>Commands and routes the plan adds</h3>
          {plan_.entries.map((e) => (
            <Row key={e.label} onClick={() => go({ kind: "entry", label: e.label })} right={<span className="when">{entryMod(data, e.label).map((id) => data.mods[id].leaf)}</span>}>
              <code>{e.label}</code>
            </Row>
          ))}
        </>
      )}
      <Skipped data={data} />
      <h3>What happens next</h3>
      <ol className="story">
        <li>Open any box. Accept it, reject it, or ask a question. Turn on “Edit the plan” to rename, add, delete or link.</li>
        <li>
          <button className="linkish" onClick={() => go({ kind: "answers" })}>
            Open your answers
          </button>{" "}
          and press “Copy for the AI”.
        </li>
        <li>Paste it to the AI. It plans again from your answers and edits. No code is written until you accept the plan.</li>
      </ol>
    </>
  );
}
