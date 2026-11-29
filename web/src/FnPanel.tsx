import { useEffect, useState } from "react";
import { ChevronLeft, ChevronRight, ExternalLink } from "lucide-react";
import { Code, Diff } from "./Diff";
import { CallList, Crumbs, Tabs, Tag, type Props } from "./common";
import { allCalls, changedFns } from "./model";
import { fnSource, startLine, type Side } from "./source";
import { WORD, type Data, type Fn, type Mod, type View } from "./types";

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

export function FnView({ data, view, go }: Props & { view: { kind: "fn"; id: string; index: number } }) {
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
      <Signature f={f} />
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
