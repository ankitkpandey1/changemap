import { useState } from "react";
import { ArrowRight, ClipboardCopy, Download, Flag as FlagIcon, Trash2 } from "lucide-react";
import { toMarkdown } from "./flags";
import { EntryView, PlanBody, StepView } from "./PlanPanel";
import { BuiltSummary, GroupView } from "./BuiltPanel";
import { FlowRow, FlowsView, FlowView } from "./FlowPanel";
import { FnView } from "./FnPanel";
import { ClsView, ModView } from "./ModPanel";
import { AuthorWords, OtherFiles } from "./Extras";
import { AgentProblems, LooseView, PartsList } from "./PartsPanel";
import { Counts, Crumbs, Explain, MarksContext, ModRow, Paged, ROOT, RefTag, Row, n, whenWord, type Props } from "./common";
import { BIG_PKG, boxName, drawnIn, hasVars, ranked, clsId, fnId, packages, pkgId, pkgLine, tally, type Arrow } from "./model";
import { fnOfView } from "./nav";
import { partsOf } from "./parts";
import { WORD, changeWord, type Data, type Flow, type Mod, type View } from "./types";

/** What a flag on the current view points at. */
function target(data: Data, view: View, arrow: Arrow | null): { key: string; title: string; where: string; flow?: { title: string; step: number } } | null {
  const name = (id: string) => boxName(data, id);
  // a stop of a flow is the function there; the flag remembers which flow it was reached from
  const at = view.kind === "flow" ? fnOfView(data, view) : null;
  if (view.kind === "flow" && view.stop && at) {
    const m = data.mods[at.id];
    const f = m.fns[at.index];
    const line = f.hline ?? f.bline;
    return {
      key: fnId(at.id, f.name),
      title: `${f.var ? "Variable" : "Function"} \`${f.name}\` in \`${m.name}\` (${changeWord(f)})`,
      where: m.file ? `${m.file}${line ? ":" + line : ""}` : "",
      flow: { title: data.flows![view.index].label, step: view.stop.n },
    };
  }
  switch (view.kind) {
    case "pkg":
      return { key: pkgId(view.group), title: `Package \`${view.group}\``, where: "" };
    case "mod": {
      const m = data.mods[view.id];
      return { key: view.id, title: `Module \`${m.name}\` (${WORD[m.status]})`, where: m.file ?? "" };
    }
    case "cls":
      return { key: clsId(view.id, view.name), title: `Class \`${view.name}\` in \`${data.mods[view.id].name}\``, where: data.mods[view.id].file ?? "" };
    case "fn": {
      const m = data.mods[view.id];
      const f = m.fns[view.index];
      const line = f.hline ?? f.bline;
      return {
        key: fnId(view.id, f.name),
        title: `${f.var ? "Variable" : "Function"} \`${f.name}\` in \`${m.name}\` (${changeWord(f)})`,
        where: m.file ? `${m.file}${line ? ":" + line : ""}` : "",
      };
    }
    case "link":
      return arrow ? { key: arrow.id, title: `Calls from \`${name(arrow.s)}\` to \`${name(arrow.t)}\``, where: arrow.calls.map((c) => `${c.fa} -> ${c.fb}`).join(", ") } : null;
    case "flow":
      return { key: "flow:" + data.flows![view.index].label, title: `Flow \`${data.flows![view.index].label}\``, where: "" };
    case "loose":
      return { key: "loose", title: "Separate edits", where: "" };
    default:
      return null;
  }
}

function FlagBox({ data, view, arrow, flags }: Props) {
  const t = target(data, view, arrow);
  const had = t ? flags.get(t.key) : undefined;
  const [note, setNote] = useState(had?.note ?? "");
  const [open, setOpen] = useState(!!had);
  if (!t) return null;
  if (!open)
    return (
      <button className="flag-btn" onClick={() => setOpen(true)}>
        <FlagIcon size={14} aria-hidden="true" /> Flag this for the author
      </button>
    );
  return (
    <div className="flag-box">
      <label>
        <span>
          <FlagIcon size={14} aria-hidden="true" /> {had ? "Flagged. Your note:" : "What is wrong or unclear here?"}
        </span>
        <textarea rows={3} value={note} autoFocus={!had} onChange={(e) => setNote(e.target.value)} placeholder="For example: nothing calls this, is it wired up?" />
      </label>
      <div className="flag-acts">
        <button className="btn primary" onClick={() => flags.set({ ...t, note })}>
          {had ? "Save note" : "Add flag"}
        </button>
        {had ? (
          <button
            className="btn"
            onClick={() => {
              flags.remove(t.key);
              setNote("");
              setOpen(false);
            }}
          >
            Remove flag
          </button>
        ) : (
          <button className="btn" onClick={() => setOpen(false)}>
            Cancel
          </button>
        )}
        {had && had.note === note && <span className="mut small">Saved. Find all flags under “Flags” at the top.</span>}
      </div>
    </div>
  );
}

function FlagsView({ data, flags, go }: Props) {
  const md = toMarkdown(data, flags.list);
  const [copied, setCopied] = useState(false);
  const download = () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([md], { type: "text/markdown" }));
    a.download = "changemap-review.md";
    a.click();
    URL.revokeObjectURL(a.href);
  };
  return (
    <>
      <Crumbs
        go={go}
        items={[
          [ROOT, { kind: "overview" }],
          ["Flags", null],
        ]}
      />
      <h2>Your flags</h2>
      {flags.list.length === 0 ? (
        <p className="mut">Nothing flagged yet. Open a package, module, function, arrow or flow and press “Flag this for the author”.</p>
      ) : (
        <>
          <p className="mut small">Kept in this browser. Copy them as Markdown to give to the AI agent or to paste in the pull request.</p>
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
              <ClipboardCopy size={14} aria-hidden="true" /> {copied ? "Copied" : "Copy as Markdown"}
            </button>
            <button className="btn" onClick={download}>
              <Download size={14} aria-hidden="true" /> Download .md
            </button>
          </div>
          {flags.list.map((f) => (
            <div key={f.key} className="flag-item">
              <div className="flag-title">{f.title.replace(/`/g, "")}</div>
              {f.where && <code className="small">{f.where}</code>}
              <p>{f.note || <span className="mut">No note.</span>}</p>
              <button className="linkish" onClick={() => flags.remove(f.key)}>
                <Trash2 size={13} aria-hidden="true" /> Remove
              </button>
            </div>
          ))}
          <h3>What will be copied</h3>
          <pre className="md">{md}</pre>
        </>
      )}
    </>
  );
}

/** A gone module and a new one in the same package that share function names: the code moved. */
function moves(data: Data) {
  const out: { from: string; to: string; shared: number }[] = [];
  for (const [a, ma] of Object.entries(data.mods)) {
    if (ma.status !== "gone") continue;
    const names = new Set(ma.fns.map((f) => f.name));
    for (const [b, mb] of Object.entries(data.mods)) {
      const shared = mb.fns.filter((f) => names.has(f.name)).length;
      if (mb.status === "new" && mb.group === ma.group && shared) out.push({ from: a, to: b, shared });
    }
  }
  return out;
}

/** The files that were not read, and how many, from any of the shapes the data may use. */
export function skippedOf(data: Data): { count: number; files: { path: string; reason: string }[] } {
  const s = data.skipped;
  const files = (Array.isArray(s) ? s : s && typeof s === "object" ? (s.files ?? []) : []).map((f) => ({ path: f.path, reason: f.reason ?? f.why ?? "not read" }));
  const count = typeof s === "number" ? s : Array.isArray(s) ? s.length : s ? Math.max(s.count, files.length) : 0;
  return { count, files };
}

/** Source files the script could not read, so a reader does not assume they were looked at. */
export function Skipped({ data }: { data: Data }) {
  const { count, files } = skippedOf(data);
  if (!count) return null;
  const by = new Map<string, string[]>();
  for (const f of files) by.set(f.reason, [...(by.get(f.reason) ?? []), f.path]);
  return (
    <>
      <h3>Files the script did not read</h3>
      <p className="note small">
        {n(count, "source file")} {count === 1 ? "was" : "were"} not read, so the map may leave out what is in {count === 1 ? "it" : "them"}.
        {files.length > 0 && files.length < count && ` The list below names ${files.length} of them.`}
      </p>
      {[...by].map(([reason, paths]) => (
        <details key={reason} className="skipped">
          <summary>
            {n(paths.length, "file")} · {reason}
          </summary>
          <ul className="missed">
            {paths.map((p) => (
              <li key={p}>
                <code>{p}</code>
              </li>
            ))}
          </ul>
        </details>
      ))}
    </>
  );
}

/** The languages that were read, for a sentence: "Python, Rust and HTML". */
export function languages({ reader }: Data) {
  const names = reader?.languages ?? (reader?.language ? [reader.language] : []);
  return names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}` : (names[0] ?? "");
}

/** The size of the whole change in one line: functions by kind, and the lines when the data says. */
function headline(mods: Mod[]) {
  const c = tally(mods);
  const lines = mods.flatMap((m) => m.fns.filter((f) => !f.docs_only && f.lines)).reduce((t, f) => [t[0] + f.lines![0], t[1] + f.lines![1]], [0, 0]);
  return { ...c, lines: lines[0] || lines[1] ? lines : null, mods: mods.length, fns: c.added + c.removed + c.changed };
}

function Overview({ data, go, lens, seen, mode }: Props) {
  // against a plan only what the code has is counted: a planned thing that was not found is not a change
  const judged = !!data.plan && !!data.built;
  const mods = judged
    ? Object.values(data.mods)
        .filter((m) => m.built !== "no" && m.status !== "other")
        .map((m) => ({ ...m, fns: m.fns.filter((f) => f.built !== "no") }))
    : Object.values(data.mods);
  const flows = data.flows ?? [];
  const h = headline(mods);
  const ownParts = judged && flows.some((f) => f.planned);
  const parts = partsOf(data, lens.agent);
  const showParts = lens.parts && !!parts;
  const newPkgs = [...packages(data)].filter(([, ids]) => ids.every((id) => data.mods[id].status === "new"));
  const size = (m: Mod) => m.fns.filter((f) => !f.docs_only).length;
  const big = Object.keys(data.mods)
    .filter((id) => size(data.mods[id]) > 0)
    .sort((a, b) => size(data.mods[b]) - size(data.mods[a]) || a.localeCompare(b))
    .slice(0, 6);
  const entries = flows.flatMap((f, i) => (f.kind === "group" || f.by ? [] : [i]));
  const count = (s: Flow["state"]) => entries.filter((i) => flows[i].state === s).length;
  const groups = [...packages(data)];
  return (
    <>
      {data.plan && data.built && <BuiltSummary data={data} go={go} />}
      {judged ? (
        <>
          <h3>The code that was built</h3>
          <p className="mut small">These numbers are worked out from the code of the two commits.{ownParts ? " The parts are the plan's." : ""}</p>
        </>
      ) : (
        <>
          <h2 title="The numbers, the parts and the biggest changes are worked out from the code of the two commits. No AI wrote them.">The change at a glance</h2>
        </>
      )}
      {data.notice && mods.length > 0 && (
        <p className="note" role="note">
          {data.notice}
        </p>
      )}
      <AuthorWords data={data} />
      <p className="headline">
        <b>{(h.fns - h.vars).toLocaleString()}</b> {h.fns - h.vars === 1 ? "function" : "functions"}
        {h.vars > 0 && (
          <>
            {" "}
            and <b>{h.vars.toLocaleString()}</b> {h.vars === 1 ? "variable" : "variables"}
          </>
        )}{" "}
        changed in <b>{h.mods.toLocaleString()}</b> {h.mods === 1 ? "module" : "modules"}: <span className="c-add">+{h.added.toLocaleString()} new</span>,{" "}
        <span className="c-chg">~{h.changed.toLocaleString()} edited</span>, <span className="c-del">−{h.removed.toLocaleString()} removed</span>
        {h.lines ? (
          <>
            {" "}
            · +{h.lines[0].toLocaleString()} −{h.lines[1].toLocaleString()} lines
          </>
        ) : null}
        .
      </p>

      {showParts && (
        <>
          {ownParts ? (
            <>
              <h3>Part by part</h3>
              <p className="mut small">Each part of the plan with what the code has of it, then the changed code that is in no part. Click one to open it.</p>
            </>
          ) : (
            <>
              <h3>The change in {parts!.list.filter((p) => p.by !== "loose").length === 1 ? "one part" : `${parts!.list.filter((p) => p.by !== "loose").length.toLocaleString()} parts`}</h3>
              <Explain
                fact={
                  <>
                    {parts!.inParts.toLocaleString()} of the {parts!.total.toLocaleString()} changes are in a part · {(parts!.total - parts!.inParts).toLocaleString()} on their own.
                  </>
                }
              >
                The numbers and the parts are worked out from the code of the two commits. No AI wrote them. A part is changed functions that call each other
                {h.vars > 0 ? ", with the variables they use" : ""}. The map draws the parts in the order to read them, a part before the parts it calls, and the smaller ones in a grid below. Click
                one to open it. Start opens the first change of part 1; Next then goes on, part after part, to the last change.
              </Explain>
            </>
          )}
          <PartsList data={data} agent={lens.agent} seen={seen} mode={mode} go={go} />
          {!ownParts && <AgentProblems data={data} go={go} />}
        </>
      )}

      {!showParts && (
        <>
          <h3>Packages</h3>
          <p className="mut small">The map draws these. Click one to open it.</p>
          {groups.slice(0, 12).map(([g, ids]) => (
            <Row key={g} onClick={() => go({ kind: "pkg", group: g })} right={judged ? undefined : <Counts mods={ids.map((id) => data.mods[id])} />}>
              <code>{g}</code>
              {!judged && <span className="mut small">{pkgLine(data, ids)}</span>}
            </Row>
          ))}
          {groups.length > 12 && <p className="mut small">and {groups.length - 12} more packages, on the map.</p>}
        </>
      )}

      {entries.length > 0 && (
        <>
          <h3>Entry points that run changed code</h3>
          <p className="mut small">
            {[
              count("added") && `${n(count("added"), "entry point")} new`,
              count("moved") && `${count("moved")} moved`,
              count("removed") && `${count("removed")} removed`,
              count("touched") && `${count("touched")} run changed code`,
            ]
              .filter(Boolean)
              .join(", ")}
            . Open one to see what it runs, before and now.
          </p>
          {/* by part an entry point is a part on the map already: its rows are one click away, not listed a second time */}
          {!showParts && entries.slice(0, 5).map((i) => <FlowRow key={i} data={data} index={i} go={go} />)}
          {(showParts || entries.length > 5) && (
            <button className="more" onClick={() => go({ kind: "flows" })}>
              All {entries.length} entry points <ArrowRight size={14} aria-hidden="true" />
            </button>
          )}
        </>
      )}

      {!judged &&
        (showParts ? (
          <details className="skipped fold">
            <summary>Biggest changes by file · {big.length}</summary>
            {big.map((id) => (
              <ModRow key={id} data={data} id={id} go={go} />
            ))}
          </details>
        ) : (
          <>
            <h3>Biggest changes</h3>
            {big.map((id) => (
              <ModRow key={id} data={data} id={id} go={go} />
            ))}
          </>
        ))}

      <OtherFiles data={data} />

      <h3>Also</h3>
      <ul className="story">
        <li>
          <b>{data.counts.new}</b> {data.counts.new === 1 ? "module is" : "modules are"} new, <b>{data.counts.gone}</b> deleted, <b>{data.counts.changed}</b> changed.
        </li>
        {moves(data).map((m) => (
          <li key={m.from + m.to}>
            <code>{data.mods[m.from].name}</code> is deleted. {n(m.shared, "function")} with the same name now {m.shared === 1 ? "lives" : "live"} in the new <code>{data.mods[m.to].name}</code>.
          </li>
        ))}
        {newPkgs.map(([g, ids]) => (
          <li key={g}>
            New package <code>{g}</code> with {n(ids.length, "module")}.
          </li>
        ))}
        {entries.length === 0 && <li>No web route, command or event that runs this code was found, so there is no before and after run order for an entry point.</li>}
        {h.docs > 0 && <li>{n(h.docs, "function")} changed only in comments. They are drawn grey.</li>}
        {data.reader && (
          <li>
            {languages(data) ? `Read: ${languages(data)}. ` : ""}How the calls were found:
            <ul className="tight">
              <li>
                <b>{data.reader.followed.toLocaleString()}</b> followed for certain
              </li>
              <li>
                <b>{data.reader.guessed.toLocaleString()}</b> matched by method name only, so a guess
              </li>
              <li>
                <b>{data.reader.missed.toLocaleString()}</b> not followed
              </li>
              {data.reader.refs ? (
                <li>
                  <b>{data.reader.refs.toLocaleString()}</b> places only refer to a function, for example in a table or as a callback. They are not counted as calls.
                </li>
              ) : null}
            </ul>
            {data.reader.scope && <span className="mut small">{data.reader.scope}</span>}
            {data.reader.partial && <p className="small">{data.reader.partial}</p>}
          </li>
        )}
      </ul>

      <Skipped data={data} />
    </>
  );
}

function PkgView({ data, view, go }: Props & { view: { kind: "pkg"; group: string } }) {
  const ids = packages(data).get(view.group) ?? [];
  return (
    <>
      <Crumbs
        go={go}
        items={[
          [ROOT, { kind: "overview" }],
          [view.group, null],
        ]}
      />
      <h2>
        <code>{view.group}</code>
      </h2>
      <p className="sum">{pkgLine(data, ids)}</p>
      {ids.length > BIG_PKG && (
        <p className="note small">
          This package has {ids.length} modules. The map draws the {drawnIn(data, new Set(), view.group).drawn} with the most edits, and any module you open from this list.
        </p>
      )}
      <h3>Modules</h3>
      <Paged items={ranked(data, ids)} show={(id) => <ModRow key={id} data={data} id={id} go={go} />} />
    </>
  );
}

function LinkView({ data, arrow, go }: Props) {
  if (!arrow) return <p className="mut">This arrow is not on the map right now.</p>;
  const name = (id: string) => boxName(data, id);
  const fn = (mod: string, f: string): View => {
    const index = data.mods[mod].fns.findIndex((x) => x.name === f);
    return index >= 0 ? { kind: "fn", id: mod, index } : { kind: "mod", id: mod };
  };
  const order = { now: 0, before: 1, both: 2 };
  const allRefs = arrow.refs > 0 && arrow.refs === arrow.calls.length;
  const allUses = arrow.uses > 0 && arrow.uses === arrow.calls.length;
  const [one, link] = allRefs ? ["reference", "refers to"] : allUses ? ["use", "uses"] : ["call", "calls"];
  return (
    <>
      <Crumbs
        go={go}
        items={[
          [ROOT, { kind: "overview" }],
          ["arrow", null],
        ]}
      />
      <h2>
        <code>{name(arrow.s)}</code> <ArrowRight size={16} aria-label={link} /> <code>{name(arrow.t)}</code>
      </h2>
      <p className="sum">{[arrow.added && n(arrow.added, `new ${one}`), arrow.gone && `${n(arrow.gone, one)} removed`, arrow.kept && `${arrow.kept} as before`].filter(Boolean).join("; ")}.</p>
      {allRefs && <p className="mut small">This arrow only refers to its target: the code names it, for example in a table or as a callback, and does not call it there.</p>}
      {!allRefs && arrow.refs > 0 && <p className="mut small">{n(arrow.refs, "of these is", "of these are")} only a reference, not a call.</p>}
      {allUses && <p className="mut small">Nothing is called along this arrow: the functions on its left read or write the changed variables on its right.</p>}
      {!allUses && arrow.uses > 0 && <p className="mut small">{n(arrow.uses, "of these is", "of these are")} a use of a changed variable, not a call.</p>}
      <h3>{allRefs ? "The references" : allUses ? "The uses" : "The calls"} · click a name to see its code</h3>
      {[...arrow.calls]
        .sort((x, y) => order[x.when] - order[y.when])
        .map((c, i) => (
          <div key={i} className={`pair p-${c.when}`}>
            <button className="linkish" onClick={() => go(fn(c.a, c.fa))}>
              <code>{c.fa}</code>
            </button>
            <ArrowRight size={14} aria-label={c.ref ? "refers to" : c.use ? "uses" : "calls"} />
            <button className="linkish" onClick={() => go(fn(c.b, c.fb))}>
              <code>{c.fb}</code>
            </button>
            {c.guess && <span className="tag t-guess">matched by name</span>}
            {c.ref && <RefTag />}
            <span className={`when w-${c.when}`}>{whenWord(c)}</span>
          </div>
        ))}
    </>
  );
}

let lastHits: { data: Data; q: string; hits: { mods: string[]; fns: { id: string; index: number; name: string }[] } } | null = null;
/** The modules and changed functions whose name has the words typed. The last search is kept: the map and the panel both ask for it. */
export function searchHits(data: Data, q: string) {
  if (lastHits && lastHits.data === data && lastHits.q === q) return lastHits.hits;
  const s = q.toLowerCase();
  const mods = Object.keys(data.mods).filter((id) => data.mods[id].name.toLowerCase().includes(s));
  const fns = Object.entries(data.mods).flatMap(([id, m]) => m.fns.map((f, index) => ({ id, index, name: f.name })).filter((f) => f.name.toLowerCase().includes(s)));
  lastHits = { data, q, hits: { mods, fns } };
  return lastHits.hits;
}

/** Matches drawn at first, and how many more each click on "Show more" adds: a huge change can match tens of thousands. */
const SHOWN = 40;
const MORE = 200;

function SearchView({ data, view, go }: Props & { view: { kind: "search"; q: string } }) {
  const { mods, fns } = searchHits(data, view.q);
  // the reader asks for more of one search; a new search starts short again
  const [more, setMore] = useState<{ q: string; mods: number; fns: number }>({ q: view.q, mods: 0, fns: 0 });
  const extra = more.q === view.q ? more : { q: view.q, mods: 0, fns: 0 };
  const shownMods = mods.slice(0, SHOWN + extra.mods);
  const shown = fns.slice(0, SHOWN + extra.fns);
  const rest = (n: number) => (n <= MORE ? `Show the rest (${n.toLocaleString()} more)` : `Show ${MORE} more of the other ${n.toLocaleString()}`);
  return (
    <>
      <h2>Found “{view.q}”</h2>
      {!mods.length && !fns.length && <p className="mut">{data.plan && !data.built ? "Nothing in this plan has that name." : "Nothing in this change has that name."}</p>}
      {mods.length > 0 && <h3>Modules</h3>}
      {mods.length > shownMods.length && (
        <p className="mut small">
          {shownMods.length} of {mods.length.toLocaleString()} modules. Type more of the name to narrow it down.
        </p>
      )}
      {shownMods.map((id) => (
        <ModRow key={id} data={data} id={id} go={go} />
      ))}
      {mods.length > shownMods.length && (
        <button className="btn" onClick={() => setMore({ ...extra, mods: extra.mods + MORE })}>
          {rest(mods.length - shownMods.length)}
        </button>
      )}
      {fns.length > 0 && <h3>{data.plan && !data.built ? "Functions in the plan" : hasVars(data) ? "Functions and variables that changed" : "Functions that changed"}</h3>}
      {fns.length > shown.length && (
        <p className="mut small">
          {shown.length} of {fns.length.toLocaleString()} functions.
        </p>
      )}
      {shown.map((f) => (
        <Row key={f.id + f.index} onClick={() => go({ kind: "fn", id: f.id, index: f.index })}>
          <span className="mut">{data.mods[f.id].name}</span>
          <code>{f.name}</code>
        </Row>
      ))}
      {fns.length > shown.length && (
        <button className="btn" onClick={() => setMore({ ...extra, fns: extra.fns + MORE })}>
          {rest(fns.length - shown.length)}
        </button>
      )}
    </>
  );
}

export function Panel(p: Props) {
  const key = JSON.stringify(p.view);
  return (
    <MarksContext.Provider value={p.marks}>
      {p.plan ? (
        <PlanBody {...p} plan={p.plan} />
      ) : (
        <>
          <Body {...p} />
          <FlagBox key={key} {...p} />
        </>
      )}
    </MarksContext.Provider>
  );
}

export function Body(p: Props) {
  const v = p.view;
  switch (v.kind) {
    case "flags":
      return <FlagsView {...p} />;
    case "pkg":
      return <PkgView {...p} view={v} />;
    case "mod":
      return <ModView key={v.id} {...p} view={v} />;
    case "cls":
      return <ClsView key={v.id + v.name} {...p} view={v} />;
    case "fn":
      return <FnView {...p} view={v} />;
    case "link":
      return <LinkView {...p} />;
    case "flows":
      return <FlowsView {...p} />;
    case "flow": {
      // a stop of the flow is its function, with the flow's place kept above it
      const at = v.stop ? fnOfView(p.data, v) : null;
      if (v.stop && at) return <FnView key={`${v.index}:${v.stop.side}:${v.stop.n}`} {...p} view={{ kind: "fn", id: at.id, index: at.index }} flow={{ index: v.index, stop: v.stop }} />;
      return <FlowView {...p} view={v} />;
    }
    case "loose":
      return <LooseView {...p} />;
    case "entry":
      return p.data.plan ? <EntryView p={p} label={v.label} /> : <Overview {...p} />;
    case "step":
      return p.data.plan ? <StepView p={p} n={v.n} /> : <Overview {...p} />;
    case "group":
      return p.data.built ? <GroupView {...p} of={v.of} /> : <Overview {...p} />;
    case "search":
      return <SearchView {...p} view={v} />;
    default:
      return <Overview {...p} />;
  }
}
