import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { ArrowRight, ChevronLeft, ChevronRight, ClipboardCopy, Download, ExternalLink, Flag as FlagIcon, Layers, Route as RouteIcon, Trash2, Zap } from "lucide-react";
import { toMarkdown, type Flags } from "./flags";
import { Code, Diff, startLine } from "./Diff";
import { PlanBody } from "./PlanPanel";
import type { PlanCtl } from "./plan";
import type { Mark } from "./watch";
import { allCalls, boxName, changedFns, classesOf, clsId, fnId, fnTally, packages, parts, pkgId, pkgLine, quiet, tally, type Arrow, type Call } from "./model";
import { WORD, type Data, type Flow, type Fn, type Mod, type Mode, type Step, type View } from "./types";

export interface Props {
  data: Data;
  view: View;
  mode: Mode;
  seen: Set<string>;
  /** the arrow that was clicked, when the view is a link */
  arrow: Arrow | null;
  flags: Flags;
  /** answering and editing a plan; null on any other page */
  plan: PlanCtl | null;
  /** boxes just changed in a live session, by box id */
  marks: Map<string, Mark>;
  go: (view: View) => void;
}

const MarksContext = createContext<Map<string, Mark>>(new Map());

/** "just changed" next to a module or function in a list, on a live page. */
export function Fresh({ id }: { id: string }) {
  const m = useContext(MarksContext).get(id);
  return m ? <span className={`tag t-${m}`}>{m === "fresh" ? "just changed" : "changed earlier"}</span> : null;
}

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

export const n = (k: number, one: string, many = one + "s") => `${k} ${k === 1 ? one : many}`;

function Counts({ mods }: { mods: Mod[] }) {
  const c = tally(mods);
  return (
    <span className="row-right">
      {c.added > 0 && <span className="c-add">+{c.added}</span>}
      {c.removed > 0 && <span className="c-del">−{c.removed}</span>}
      {c.changed > 0 && <span className="c-chg">~{c.changed}</span>}
    </span>
  );
}

export function Row({ onClick, children, right }: { onClick: () => void; children: ReactNode; right?: ReactNode }) {
  return (
    <button className="row" onClick={onClick}>
      <span className="row-main">{children}</span>
      {right}
      <ChevronRight size={16} className="row-go" aria-hidden="true" />
    </button>
  );
}

export function Tag({ kind, children }: { kind: string; children: ReactNode }) {
  return <span className={`tag t-${kind}`}>{children}</span>;
}

export function ModRow({ data, id, go }: { data: Data; id: string; go: Props["go"] }) {
  const m = data.mods[id];
  return (
    <Row onClick={() => go({ kind: "mod", id })} right={<Counts mods={[m]} />}>
      <i className={`dot d-${quiet(m) ? "other" : m.status}`} />
      <code>{m.name}</code>
      {m.status !== "changed" && m.status !== "other" && <span className="mut">{WORD[m.status]}</span>}
      {quiet(m) && <span className="mut">only comments</span>}
      <Fresh id={id} />
    </Row>
  );
}

export function Crumbs({ items, go }: { items: [string, View | null][]; go: Props["go"] }) {
  return (
    <nav className="crumbs" aria-label="Where you are">
      {items.map(([label, view], i) => (
        <span key={i}>
          {i > 0 && <ChevronRight size={13} aria-hidden="true" />}
          {view ? (
            <button className="linkish" onClick={() => go(view)}>
              {label}
            </button>
          ) : (
            <b>{label}</b>
          )}
        </span>
      ))}
    </nav>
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

/** What a flow starts at, in words; kinds added later are shown as they are named. */
export const KIND_WORD: Record<string, string> = { route: "API route", event: "Event listener", task: "Background task", command: "Command", main: "Entry point" };

function flowWord(f: Flow) {
  return { added: "new", removed: "removed", moved: "moved to another module", touched: "runs changed code" }[f.state];
}

function FlowRow({ data, index, go }: { data: Data; index: number; go: Props["go"] }) {
  const f = data.flows![index];
  return (
    <Row onClick={() => go({ kind: "flow", index })} right={<span className={`when w-${f.state}`}>{flowWord(f)}</span>}>
      {f.kind === "route" || f.kind === "command" ? <RouteIcon size={14} aria-hidden="true" /> : <Zap size={14} aria-hidden="true" />}
      <span className="route">{f.label}</span>
    </Row>
  );
}

/** Source files the script could not read, so a reader does not assume they were looked at. */
export function Skipped({ data }: { data: Data }) {
  const s = data.skipped;
  if (!s || (Array.isArray(s) && !s.length)) return null;
  return (
    <>
      <h3>Files the script could not read</h3>
      {Array.isArray(s) ? (
        <ul className="missed">
          {s.map((f) => (
            <li key={f.path}>
              <code>{f.path}</code> <span className="mut">{f.why}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="note small">
          {n(s, "source file")} could not be read, so the map may leave out what is in {s === 1 ? "it" : "them"}.
        </p>
      )}
    </>
  );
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
        {docs > 0 && <li>{n(docs, "function")} changed only in comments. They are drawn grey.</li>}
        {data.reader && (
          <li>
            Calls followed: {data.reader.followed} certain, {data.reader.guessed} matched by method name, {data.reader.missed} not followed.
          </li>
        )}
      </ul>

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
          {flows.slice(0, 5).map((_, i) => (
            <FlowRow key={i} data={data} index={i} go={go} />
          ))}
          {flows.length > 5 && (
            <button className="more" onClick={() => go({ kind: "flows" })}>
              All {flows.length} routes and events <ArrowRight size={14} aria-hidden="true" />
            </button>
          )}
        </>
      )}

      <Skipped data={data} />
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
      <h3>Modules</h3>
      {ids.map((id) => (
        <ModRow key={id} data={data} id={id} go={go} />
      ))}
    </>
  );
}

function summary(data: Data, id: string) {
  const m = data.mods[id];
  const out: string[] = [];
  const real = m.fns.filter((f) => !f.docs_only);
  const docs = m.fns.length - real.length;
  const by = (k: string) => real.filter((f) => f.kind === k).length;
  if (m.status === "new") out.push(`New file with ${n(m.fns.length, "function")}`);
  else if (m.status === "gone") out.push(`File deleted, with its ${n(m.fns.length, "function")}`);
  else {
    if (by("new")) out.push(`${n(by("new"), "function")} added`);
    if (by("gone")) out.push(`${n(by("gone"), "function")} removed`);
    if (by("sig")) out.push(`${n(by("sig"), "signature")} changed`);
    if (by("body")) out.push(`${n(by("body"), "function")} edited inside`);
    if (docs) out.push(`${n(docs, "function")} with only comments changed`);
  }
  const calls = allCalls(data).filter((c) => c.b === id && c.a !== id);
  const added = calls.filter((c) => c.when === "now").length;
  const gone = calls.filter((c) => c.when === "before").length;
  if (added) out.push(`${n(added, "new caller")}`);
  if (gone) out.push(`${n(gone, "caller")} removed`);
  return out.join("; ") || "Not edited";
}

function CallList({ data, calls, side, go, own }: { data: Data; calls: Call[]; side: "a" | "b"; go: Props["go"]; own?: boolean }) {
  if (!calls.length) return <p className="mut">None found. The script follows direct calls and emitted events; a call through an object it cannot type is not seen.</p>;
  const order = { now: 0, before: 1, both: 2 };
  return (
    <>
      {[...calls]
        .sort((x, y) => order[x.when] - order[y.when])
        .map((c, i) => {
          const mod = side === "a" ? c.a : c.b;
          const fn = side === "a" ? c.fa : c.fb;
          const index = data.mods[mod].fns.findIndex((f) => f.name === fn);
          return (
            <Row
              key={i}
              onClick={() => go(index >= 0 ? { kind: "fn", id: mod, index } : { kind: "mod", id: mod })}
              right={<span className={`when w-${c.when}`}>{c.when === "now" ? "new call" : c.when === "before" ? "call removed" : "as before"}</span>}
            >
              {own && side === "b" && (
                <>
                  <code>{c.fa}</code>
                  <ArrowRight size={13} aria-label="calls" />
                </>
              )}
              <span className="mut">{data.mods[mod].name}</span>
              <code>{fn}</code>
              {c.guess && <span className="tag t-guess">matched by name</span>}
              {own && side === "a" && (
                <>
                  <ArrowRight size={13} aria-label="calls" />
                  <code>{c.fb}</code>
                </>
              )}
            </Row>
          );
        })}
    </>
  );
}

function FnRow({ data, id, index, go }: { data: Data; id: string; index: number; go: Props["go"] }) {
  const f = data.mods[id].fns[index];
  return (
    <Row onClick={() => go({ kind: "fn", id, index })} right={<Tag kind={f.docs_only ? "other" : f.kind}>{f.docs_only ? "only comments" : WORD[f.kind]}</Tag>}>
      <code>{f.name}</code>
      {f.route && <span className="route">{f.route}</span>}
      <Fresh id={fnId(id, f.name)} />
    </Row>
  );
}

/** Why no arrows are drawn between the functions of one module until one is picked. */
function InsideNote({ data, id }: { data: Data; id: string }) {
  if (!allCalls(data).some((c) => c.a === id && c.b === id)) return null;
  return <p className="mut small">Arrows inside this module show when you pick a function.</p>;
}

function ClsView({ data, view, go }: Props & { view: { kind: "cls"; id: string; name: string } }) {
  const m = data.mods[view.id];
  const fns = classesOf(data, view.id).get(view.name) ?? [];
  const t = fnTally(fns);
  const real = fns.filter((f) => f.index >= 0 && !f.docs);
  const words = [t.added && `${t.added} new`, t.removed && `${t.removed} deleted`, t.changed && `${t.changed} changed`, fns.length - real.length && `${fns.length - real.length} not edited`].filter(
    Boolean,
  );
  return (
    <>
      <Crumbs
        go={go}
        items={[["All packages", { kind: "overview" }], ...(m.group ? [[m.group, { kind: "pkg", group: m.group }] as [string, View]] : []), [m.leaf, { kind: "mod", id: view.id }], [view.name, null]]}
      />
      <h2>
        <code>{view.name}</code>
      </h2>
      <p className="mut small">
        Class in {m.name}
        {m.file ? ` · ${m.file}` : ""}
      </p>
      <p className="sum">
        {n(fns.length, "method")}
        {words.length ? `: ${words.join(", ")}` : ""}.
      </p>
      <InsideNote data={data} id={view.id} />
      {real.length > 0 && (
        <>
          <h3>Methods that changed · click one to see its code</h3>
          {real.map((f) => (
            <FnRow key={f.index} data={data} id={view.id} index={f.index} go={go} />
          ))}
        </>
      )}
    </>
  );
}

function ModView({ data, view, go }: Props & { view: { kind: "mod"; id: string } }) {
  const m = data.mods[view.id];
  const [tab, setTab] = useState<"list" | "file">("list");
  const hasFile = m.file_before != null || m.file_now != null;
  const real = m.fns.map((f, i) => [f, i] as const).filter(([f]) => !f.docs_only);
  const docs = m.fns.map((f, i) => [f, i] as const).filter(([f]) => f.docs_only);
  const calls = allCalls(data);
  return (
    <>
      <Crumbs go={go} items={[["All packages", { kind: "overview" }], ...(m.group ? [[m.group, { kind: "pkg", group: m.group }] as [string, View]] : []), [m.leaf, null]]} />
      <h2>
        <code>{m.name}</code>
      </h2>
      <p>
        <Tag kind={m.status}>{WORD[m.status]}</Tag> {m.file && <span className="mut small">{m.file}</span>}
      </p>
      <p className="sum">{summary(data, view.id)}.</p>
      <InsideNote data={data} id={view.id} />
      {hasFile && (
        <Tabs
          items={[
            ["list", "Functions and calls"],
            ["file", "Whole file"],
          ]}
          value={tab}
          onChange={setTab}
        />
      )}
      {tab === "file" ? (
        <FileDiff m={m} />
      ) : (
        <>
          {real.length > 0 && (
            <>
              <h3>Functions that changed · click one to see its code</h3>
              {real.map(([, i]) => (
                <FnRow key={i} data={data} id={view.id} index={i} go={go} />
              ))}
            </>
          )}
          {docs.length > 0 && (
            <details>
              <summary>{n(docs.length, "function")} with only comments changed</summary>
              {docs.map(([, i]) => (
                <FnRow key={i} data={data} id={view.id} index={i} go={go} />
              ))}
            </details>
          )}
          <h3>Is called by</h3>
          <CallList data={data} calls={calls.filter((c) => c.b === view.id && c.a !== view.id)} side="a" go={go} own />
          <h3>Calls</h3>
          <CallList data={data} calls={calls.filter((c) => c.a === view.id && c.b !== view.id)} side="b" go={go} own />
        </>
      )}
    </>
  );
}

function Source({ data, side, file, line }: { data: Data; side: "before" | "now"; file: string | null; line: number | null }) {
  if (!data.repo || !file) return null;
  const sha = side === "before" ? data.bsha : data.hsha;
  return (
    <a className="src" href={`${data.repo}/blob/${sha}/${file}${line ? "#L" + line : ""}`} target="_blank" rel="noreferrer">
      Whole file {side === "before" ? "as it was" : "as it is now"} <ExternalLink size={13} aria-hidden="true" />
    </a>
  );
}

export function Tabs<T extends string>({ items, value, onChange }: { items: [T, string][]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="tabs" role="tablist">
      {items.map(([k, label]) => (
        <button key={k} role="tab" aria-selected={value === k} onClick={() => onChange(k)}>
          {label}
        </button>
      ))}
    </div>
  );
}

/** The whole file, before and now, with unchanged runs folded. A new or deleted file is shown once. */
export function FileDiff({ m, f }: { m: Mod; f?: Fn }) {
  const before = m.file_before ?? null;
  const now = m.file_now ?? null;
  if (before === null && now === null) return <p className="mut">The file is not in the page.</p>;
  if (before === null || now === null) return <Code text={(now ?? before)!} kind={now === null ? "del" : "add"} />;
  return <Diff before={before} now={now} scrollA={f?.src_before ? startLine(before, f.src_before, f.bline) : null} scrollB={f?.src_now ? startLine(now, f.src_now, f.hline) : null} />;
}

export function FnCode({ m, f }: { m: Mod; f: Fn }) {
  const both = f.src_before != null && f.src_now != null;
  const [tab, setTab] = useState<"diff" | "file" | "before" | "now">("diff");
  const hasFile = m.file_before != null || m.file_now != null;
  const startBefore = startLine(m.file_before, f.src_before, f.bline);
  const startNow = startLine(m.file_now, f.src_now, f.hline);
  const items: ["diff" | "file" | "before" | "now", string][] = [["diff", "What changed"], ...(hasFile ? [["file", "Whole file"] as ["file", string]] : []), ["before", "Before"], ["now", "Now"]];
  if (!both) {
    const text = f.src_now ?? f.src_before;
    if (!text) return <p className="mut">The code of this function is not in the page.</p>;
    const isNew = f.src_before == null;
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
        <Diff before={f.src_before!} now={f.src_now!} startBefore={startBefore} startNow={startNow} />
      ) : tab === "file" ? (
        <FileDiff m={m} f={f} />
      ) : (
        <Code text={tab === "before" ? f.src_before! : f.src_now!} kind="same" start={tab === "before" ? startBefore : startNow} />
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

function FnView({ data, view, go }: Props & { view: { kind: "fn"; id: string; index: number } }) {
  const m = data.mods[view.id];
  const f = m.fns[view.index];
  const calls = allCalls(data);
  return (
    <>
      <Crumbs
        go={go}
        items={[["All packages", { kind: "overview" }], ...(m.group ? [[m.group, { kind: "pkg", group: m.group }] as [string, View]] : []), [m.leaf, { kind: "mod", id: view.id }], [f.name, null]]}
      />
      <Walk data={data} view={view} go={go} />
      <h2>
        <code>{f.name}</code>
      </h2>
      <p>
        <Tag kind={f.docs_only ? "other" : f.kind}>{f.docs_only ? "only comments changed" : WORD[f.kind]}</Tag> {f.route && <span className="route">{f.route}</span>}{" "}
        <span className="mut small">in {m.name}</span>
      </p>
      <FnCode key={view.id + view.index} m={m} f={f} />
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
      {(!f.route || calls.some((c) => c.b === view.id && c.fb === f.name)) && <CallList data={data} calls={calls.filter((c) => c.b === view.id && c.fb === f.name)} side="a" go={go} />}
      <h3>Calls</h3>
      <CallList data={data} calls={calls.filter((c) => c.a === view.id && c.fa === f.name)} side="b" go={go} />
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

function LinkView({ data, arrow, go }: Props) {
  if (!arrow) return <p className="mut">This arrow is not on the map right now.</p>;
  const name = (id: string) => boxName(data, id);
  const fn = (mod: string, f: string): View => {
    const index = data.mods[mod].fns.findIndex((x) => x.name === f);
    return index >= 0 ? { kind: "fn", id: mod, index } : { kind: "mod", id: mod };
  };
  const order = { now: 0, before: 1, both: 2 };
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
        <code>{name(arrow.s)}</code> <ArrowRight size={16} aria-label="calls" /> <code>{name(arrow.t)}</code>
      </h2>
      <p className="sum">{[arrow.added && n(arrow.added, "new call"), arrow.gone && `${n(arrow.gone, "call")} removed`, arrow.kept && `${arrow.kept} as before`].filter(Boolean).join("; ")}.</p>
      <h3>The calls · click a name to see its code</h3>
      {[...arrow.calls]
        .sort((x, y) => order[x.when] - order[y.when])
        .map((c, i) => (
          <div key={i} className={`pair p-${c.when}`}>
            <button className="linkish" onClick={() => go(fn(c.a, c.fa))}>
              <code>{c.fa}</code>
            </button>
            <ArrowRight size={14} aria-label="calls" />
            <button className="linkish" onClick={() => go(fn(c.b, c.fb))}>
              <code>{c.fb}</code>
            </button>
            {c.guess && <span className="tag t-guess">matched by name</span>}
            <span className={`when w-${c.when}`}>{c.when === "now" ? "new call" : c.when === "before" ? "call removed" : "as before"}</span>
          </div>
        ))}
    </>
  );
}

const stepKey = (s: Step) => `${s.mod}\u0000${s.fn}`;

function StepCard({ data, s, i, side, lone, go }: { data: Data; s: Step; i: number; side: "before" | "now"; lone: boolean; go: Props["go"] }) {
  const kind = s.st === "same" ? "other" : s.st === "changed" ? "changed" : side === "now" ? "new" : "gone";
  const word = s.st === "same" ? "not edited" : s.st === "changed" ? (side === "now" ? "code changed" : "as it was, before the edit") : side === "now" ? "new code" : "code deleted";
  const index = s.m ? data.mods[s.m].fns.findIndex((f) => f.name === s.fn) : -1;
  const body = (
    <>
      <span className={`step-no s-${side}`}>{i + 1}</span>
      <span className="step-main">
        <span className="mut small">{s.mod}</span>
        <code>{s.fn}</code>
        <span className="small">{word}</span>
        {(lone || s.g) && (
          <span className="step-tags">
            {lone && <span className="tag t-flow">{side === "now" ? "new in this flow" : "no longer runs"}</span>}
            {s.g && <span className="tag t-guess">matched by name</span>}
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
    <button className={`step t-${kind}`} style={style} onClick={() => go(index >= 0 ? { kind: "fn", id: s.m!, index } : { kind: "mod", id: s.m! })}>
      {body}
    </button>
  );
}

/** Two or more unedited steps in a row fold into one row; the steps keep their true numbers. */
function FlowCol({ data, side, steps, other, go }: { data: Data; side: "before" | "now"; steps: Step[]; other: Step[]; go: Props["go"] }) {
  const [opened, setOpened] = useState<Set<number>>(() => new Set());
  const there = new Set(other.map(stepKey));
  const lone = (s: Step) => !there.has(stepKey(s));
  const out: ReactNode[] = [];
  for (let i = 0; i < steps.length; i++) {
    const start = i;
    let j = i;
    // only a step that is unedited and also runs on the other side can be folded away
    while (j < steps.length && steps[j].st === "same" && !lone(steps[j])) j++;
    const card = (k: number) => <StepCard key={k} data={data} s={steps[k]} i={k} side={side} lone={lone(steps[k])} go={go} />;
    if (j - start < 2) out.push(card(start));
    else if (opened.has(start)) for (let k = start; k < j; k++) out.push(card(k));
    else
      out.push(
        <button key={start} className="step step-fold" onClick={() => setOpened(new Set(opened).add(start))}>
          {j - start} steps not edited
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

function FlowView({ data, view, go }: Props & { view: { kind: "flow"; index: number } }) {
  const f = data.flows![view.index];
  const col = (side: "before" | "now") => {
    const steps = f[side];
    return (
      <div className="flow-col">
        <div className="flow-head">{side === "before" ? "Before" : "Now"}</div>
        {steps.length ? (
          <FlowCol key={view.index + side} data={data} side={side} steps={steps} other={f[side === "now" ? "before" : "now"]} go={go} />
        ) : (
          <div className="step empty">{side === "before" ? "Did not exist" : "Removed"}</div>
        )}
      </div>
    );
  };
  return (
    <>
      <Crumbs
        go={go}
        items={[
          ["All packages", { kind: "overview" }],
          ["How it runs", { kind: "flows" }],
          [f.label, null],
        ]}
      />
      <h2>
        <span className="route big">{f.label}</span>
      </h2>
      <p className="sum">
        {KIND_WORD[f.kind] ?? f.kind}: {flowWord(f)}. {n(f.before.length, "step")} before, {f.now.length} now.
      </p>
      <p className="mut small">Steps are in the order the calls are written in the code. A step set further right is called by the one above it. Click a step to see its code.</p>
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

function FlowsView({ data, go }: Props) {
  return (
    <>
      <Crumbs
        go={go}
        items={[
          ["All packages", { kind: "overview" }],
          ["How it runs", null],
        ]}
      />
      <h2>How it runs · before and now</h2>
      {data.flows?.length ? (
        <>
          <p className="mut small">Routes, events and tasks that are new, moved, removed, or that run code this change edited.</p>
          {data.flows.map((_, i) => (
            <FlowRow key={i} data={data} index={i} go={go} />
          ))}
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
