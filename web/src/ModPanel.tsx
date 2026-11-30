import { useState } from "react";
import { Crumbs, CallList, FnRow, ROOT, Tabs, Tag, n, type Props } from "./common";
import { FileDiff } from "./FnPanel";
import { FLOW_MAX } from "./layout";
import { allCalls, classesOf, fnsOf, fnTally, things } from "./model";
import { WORD, type Data, type Fn, type View } from "./types";

function summary(data: Data, id: string) {
  const m = data.mods[id];
  const out: string[] = [];
  const real = m.fns.filter((f) => !f.docs_only);
  const docs = m.fns.length - real.length;
  const vars = real.filter((f) => f.var);
  const by = (k: string) => real.filter((f) => !f.var && f.kind === k).length;
  const v = (k: string) => vars.filter((f) => f.kind === k).length;
  if (m.status === "new") out.push(`New file with ${things(m.fns.length - vars.length, vars.length)}`);
  else if (m.status === "gone") out.push(`File deleted, with its ${things(m.fns.length - vars.length, vars.length)}`);
  else {
    if (by("new")) out.push(`${n(by("new"), "function")} added`);
    if (by("gone")) out.push(`${n(by("gone"), "function")} removed`);
    if (by("sig")) out.push(`${n(by("sig"), "signature")} changed`);
    if (by("body")) out.push(`${n(by("body"), "function")} edited inside`);
    if (docs) out.push(`${n(docs, "function")} with only comments changed`);
    if (v("new")) out.push(`${n(v("new"), "variable")} added`);
    if (v("gone")) out.push(`${n(v("gone"), "variable")} deleted`);
    if (v("body") + v("sig")) out.push(`${n(v("body") + v("sig"), "variable")} changed`);
  }
  const calls = allCalls(data).filter((c) => c.b === id && c.a !== id);
  const added = calls.filter((c) => !c.use && c.when === "now").length;
  const gone = calls.filter((c) => !c.use && c.when === "before").length;
  if (added) out.push(`${n(added, "new caller")}`);
  if (gone) out.push(`${n(gone, "caller")} removed`);
  return out.join("; ") || "Not edited";
}

/** Why a long module draws no arrows between its functions until one is picked. A shorter one is laid out by them. */
function InsideNote({ data, id }: { data: Data; id: string }) {
  if (fnsOf(data, id).length <= FLOW_MAX || !allCalls(data).some((c) => c.a === id && c.b === id)) return null;
  return <p className="mut small">This module is long, so it is drawn as a list. The arrows between its functions show when you pick one.</p>;
}

/** Changed lines of a function, or 0 when the data does not say. */
const weight = (f: Fn) => (f.lines ? f.lines[0] + f.lines[1] : 0);

/** The functions that matter first: the most changed lines at the top, by name when the data has no line counts. */
function ordered<T>(list: T[], fn: (x: T) => Fn): { list: T[]; how: string } {
  const counted = list.some((x) => fn(x).lines);
  const by = [...list].sort((a, b) => (counted ? weight(fn(b)) - weight(fn(a)) : 0) || fn(a).name.localeCompare(fn(b).name));
  return { list: by, how: counted ? "most changed lines first" : "by name" };
}

export function ClsView({ data, view, go }: Props & { view: { kind: "cls"; id: string; name: string } }) {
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
        items={[[ROOT, { kind: "overview" }], ...(m.group ? [[m.group, { kind: "pkg", group: m.group }] as [string, View]] : []), [m.leaf, { kind: "mod", id: view.id }], [view.name, null]]}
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
          <h3>
            {real.some((f) => f.var) ? "Methods and fields" : "Methods"} that changed · {ordered(real, (f) => m.fns[f.index]).how} · click one to see its code
          </h3>
          {ordered(real, (f) => m.fns[f.index]).list.map((f) => (
            <FnRow key={f.index} data={data} id={view.id} index={f.index} go={go} />
          ))}
        </>
      )}
    </>
  );
}

export function ModView({ data, view, go }: Props & { view: { kind: "mod"; id: string } }) {
  const m = data.mods[view.id];
  const [tab, setTab] = useState<"list" | "file">("list");
  const hasFile = m.file_before != null || m.file_now != null;
  const real = m.fns.map((f, i) => [f, i] as const).filter(([f]) => !f.docs_only);
  const docs = m.fns.map((f, i) => [f, i] as const).filter(([f]) => f.docs_only);
  const calls = allCalls(data);
  const into = calls.filter((c) => c.b === view.id && c.a !== view.id);
  const out = calls.filter((c) => c.a === view.id && c.b !== view.id);
  return (
    <>
      <Crumbs go={go} items={[[ROOT, { kind: "overview" }], ...(m.group ? [[m.group, { kind: "pkg", group: m.group }] as [string, View]] : []), [m.leaf, null]]} />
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
              <h3>
                {real.every(([f]) => f.var) ? "Variables" : real.some(([f]) => f.var) ? "Functions and variables" : "Functions"} that changed · {ordered(real, ([f]) => f).how} · click one to see its
                code
              </h3>
              {ordered(real, ([f]) => f).list.map(([, i]) => (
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
          <h3>{into.some((c) => c.use) ? (into.every((c) => c.use) ? "Is used by" : "Is called or used by") : "Is called by"}</h3>
          <CallList data={data} calls={into} side="a" go={go} own />
          <h3>{out.some((c) => c.use) ? "Calls or uses" : "Calls"}</h3>
          <CallList data={data} calls={out} side="b" go={go} own />
        </>
      )}
    </>
  );
}
