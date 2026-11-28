import { useState } from "react";
import { Crumbs, CallList, FnRow, Tabs, Tag, n, type Props } from "./common";
import { FileDiff } from "./FnPanel";
import { allCalls, classesOf, fnTally } from "./model";
import { WORD, type Data, type View } from "./types";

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

/** Why no arrows are drawn between the functions of one module until one is picked. */
function InsideNote({ data, id }: { data: Data; id: string }) {
  if (!allCalls(data).some((c) => c.a === id && c.b === id)) return null;
  return <p className="mut small">Arrows inside this module show when you pick a function.</p>;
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

export function ModView({ data, view, go }: Props & { view: { kind: "mod"; id: string } }) {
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
