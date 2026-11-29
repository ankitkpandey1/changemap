import { useState } from "react";
import { ArrowRight, ClipboardCopy, Download, Flag as FlagIcon, Layers, Trash2 } from "lucide-react";
import { toMarkdown } from "./flags";
import { PlanBody } from "./PlanPanel";
import { FlowRow, FlowsView, FlowView } from "./FlowPanel";
import { FnView } from "./FnPanel";
import { ClsView, ModView } from "./ModPanel";
import { Counts, Crumbs, MarksContext, ModRow, Paged, RefTag, Row, n, whenWord, type Props } from "./common";
import { BIG_PKG, boxName, drawnIn, ranked, clsId, fnId, packages, parts, pkgId, pkgLine, tally, type Arrow } from "./model";
import { WORD, type Data, type Flow, type Mod, type View } from "./types";

/** What a flag on the current view points at. */
function target(data: Data, view: View, arrow: Arrow | null): { key: string; title: string; where: string } | null {
  const name = (id: string) => boxName(data, id);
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
        title: `Function \`${f.name}\` in \`${m.name}\` (${f.docs_only ? "only comments changed" : WORD[f.kind]})`,
        where: m.file ? `${m.file}${line ? ":" + line : ""}` : "",
      };
    }
    case "link":
      return arrow ? { key: arrow.id, title: `Calls from \`${name(arrow.s)}\` to \`${name(arrow.t)}\``, where: arrow.calls.map((c) => `${c.fa} -> ${c.fb}`).join(", ") } : null;
    case "flow":
      return { key: "flow:" + data.flows![view.index].label, title: `Flow \`${data.flows![view.index].label}\``, where: "" };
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
          ["All packages", { kind: "overview" }],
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

function Overview({ data, go }: Props) {
  const mods = Object.values(data.mods);
  const flows = data.flows ?? [];
  const docs = tally(mods).docs;
  const newPkgs = [...packages(data)].filter(([, ids]) => ids.every((id) => data.mods[id].status === "new"));
  const ps = parts(data);
  const size = (m: Mod) => m.fns.filter((f) => !f.docs_only).length;
  const big = Object.keys(data.mods)
    .filter((id) => size(data.mods[id]) > 0)
    .sort((a, b) => size(data.mods[b]) - size(data.mods[a]) || a.localeCompare(b))
    .slice(0, 6);
  const count = (s: Flow["state"]) => flows.filter((f) => f.state === s).length;
  return (
    <>
      <h2>What this change does</h2>
      <p className="mut small">Worked out from the code of the two commits. No AI wrote this.</p>
      {data.notice && Object.keys(data.mods).length > 0 && (
        <p className="note" role="note">
          {data.notice}
        </p>
      )}
      <ul className="story">
        <li>
          <b>{data.counts.new}</b> modules are new, <b>{data.counts.gone}</b> deleted, <b>{data.counts.changed}</b> changed.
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
        {flows.length > 0 && (
          <li>
            {[
              count("added") && `${n(count("added"), "entry point")} new`,
              count("moved") && `${count("moved")} moved`,
              count("removed") && `${count("removed")} removed`,
              count("touched") && `${count("touched")} run changed code`,
            ]
              .filter(Boolean)
              .join(", ")}
            .
          </li>
        )}
        {flows.length === 0 && (
          <li>
            No web route, command or event that runs this code was found, so there is no before and after run order. Open a module under “Biggest changes”, then a function, to see what calls it and
            what it calls.
          </li>
        )}
        {docs > 0 && <li>{n(docs, "function")} changed only in comments. They are drawn grey.</li>}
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

      {ps.length > 1 && (
        <>
          <h3>Parts of this change</h3>
          <p className="mut small">Modules joined by a new or removed call. Click one to light it up on the map.</p>
          <div className="cards">
            {ps.map((p, i) => (
              <button key={i} className="card" onClick={() => go({ kind: "part", index: i })}>
                <Layers size={15} aria-hidden="true" />
                <span className="card-main">
                  <b>{p.label}</b>
                  <span className="mut">{n(p.mods.length, "module")}</span>
                </span>
                <Counts mods={p.mods.map((id) => data.mods[id])} />
              </button>
            ))}
          </div>
        </>
      )}

      {flows.length > 0 && (
        <>
          <h3>How it runs · before and now</h3>
          <p className="mut small">Each row is a way code starts running, such as a web route, a command or an event. Open one to see what it runs, before and now.</p>
          {flows.slice(0, 5).map((_, i) => (
            <FlowRow key={i} data={data} index={i} go={go} />
          ))}
          {flows.length > 5 && (
            <button className="more" onClick={() => go({ kind: "flows" })}>
              All {flows.length} entry points <ArrowRight size={14} aria-hidden="true" />
            </button>
          )}
        </>
      )}

      <h3>Biggest changes</h3>
      {big.map((id) => (
        <ModRow key={id} data={data} id={id} go={go} />
      ))}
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
          ["All packages", { kind: "overview" }],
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
  return (
    <>
      <Crumbs
        go={go}
        items={[
          ["All packages", { kind: "overview" }],
          ["arrow", null],
        ]}
      />
      <h2>
        <code>{name(arrow.s)}</code> <ArrowRight size={16} aria-label={allRefs ? "refers to" : "calls"} /> <code>{name(arrow.t)}</code>
      </h2>
      <p className="sum">
        {[arrow.added && n(arrow.added, allRefs ? "new reference" : "new call"), arrow.gone && `${n(arrow.gone, allRefs ? "reference" : "call")} removed`, arrow.kept && `${arrow.kept} as before`]
          .filter(Boolean)
          .join("; ")}
        .
      </p>
      {allRefs && <p className="mut small">This arrow only refers to its target: the code names it, for example in a table or as a callback, and does not call it there.</p>}
      {!allRefs && arrow.refs > 0 && <p className="mut small">{n(arrow.refs, "of these is", "of these are")} only a reference, not a call.</p>}
      <h3>{allRefs ? "The references" : "The calls"} · click a name to see its code</h3>
      {[...arrow.calls]
        .sort((x, y) => order[x.when] - order[y.when])
        .map((c, i) => (
          <div key={i} className={`pair p-${c.when}`}>
            <button className="linkish" onClick={() => go(fn(c.a, c.fa))}>
              <code>{c.fa}</code>
            </button>
            <ArrowRight size={14} aria-label={c.ref ? "refers to" : "calls"} />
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

function PartView({ data, view, go }: Props & { view: { kind: "part"; index: number } }) {
  const p = parts(data)[view.index];
  return (
    <>
      <Crumbs
        go={go}
        items={[
          ["All packages", { kind: "overview" }],
          [p.label, null],
        ]}
      />
      <h2>{p.label}</h2>
      <p className="sum">{n(p.mods.length, "module")}, lit on the map.</p>
      {p.mods.map((id) => (
        <ModRow key={id} data={data} id={id} go={go} />
      ))}
    </>
  );
}

export function searchHits(data: Data, q: string) {
  const s = q.toLowerCase();
  const mods = Object.keys(data.mods).filter((id) => data.mods[id].name.toLowerCase().includes(s));
  const fns = Object.entries(data.mods).flatMap(([id, m]) => m.fns.map((f, index) => ({ id, index, name: f.name })).filter((f) => f.name.toLowerCase().includes(s)));
  return { mods, fns };
}

function SearchView({ data, view, go }: Props & { view: { kind: "search"; q: string } }) {
  const { mods, fns } = searchHits(data, view.q);
  return (
    <>
      <h2>Found “{view.q}”</h2>
      {!mods.length && !fns.length && <p className="mut">Nothing in this change has that name.</p>}
      {mods.length > 0 && <h3>Modules</h3>}
      {mods.map((id) => (
        <ModRow key={id} data={data} id={id} go={go} />
      ))}
      {fns.length > 0 && <h3>Functions that changed</h3>}
      {fns.slice(0, 40).map((f) => (
        <Row key={f.id + f.index} onClick={() => go({ kind: "fn", id: f.id, index: f.index })}>
          <span className="mut">{data.mods[f.id].name}</span>
          <code>{f.name}</code>
        </Row>
      ))}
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
    case "flow":
      return <FlowView {...p} view={v} />;
    case "part":
      return <PartView {...p} view={v} />;
    case "search":
      return <SearchView {...p} view={v} />;
    default:
      return <Overview {...p} />;
  }
}
