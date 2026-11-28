import type { ReactNode } from "react";
import { Code, Diff } from "./Diff";
import { hiddenIn } from "./MapView";
import { counts, ROUTE_LIST, WORD, type Data, type Fn, type Mod, type Mode, type Route, type RouteKey, type View } from "./types";

interface Props {
  data: Data;
  view: View;
  mode: Mode;
  seen: Set<string>;
  go: (v: View) => void;
}

const RANK = { new: 0, gone: 1, changed: 2, other: 3 } as const;

/** Modules the change touched, biggest change first. Never alphabetical. */
export function readingOrder(data: Data) {
  return Object.keys(data.mods)
    .filter((id) => data.mods[id].status !== "other")
    .sort((a, b) => {
      const x = data.mods[a];
      const y = data.mods[b];
      return RANK[x.status] - RANK[y.status] || y.fns.length - x.fns.length || x.name.localeCompare(y.name);
    });
}

export function firstLinks(data: Data) {
  return Object.keys(data.edges).filter((id) => data.edges[id].first);
}

export function namedMods(data: Data) {
  return Object.keys(data.mods).filter((id) => data.mods[id].consts.length > 0);
}

export function searchMods(data: Data, q: string) {
  const s = q.trim().toLowerCase();
  if (!s) return [];
  return Object.keys(data.mods).filter((id) => {
    const m = data.mods[id];
    return m.name.toLowerCase().includes(s) || m.fns.some((f) => f.name.toLowerCase().includes(s));
  });
}

function Tag({ kind }: { kind: keyof typeof WORD }) {
  return <span className={`tag t-${kind}`}>{WORD[kind]}</span>;
}

function Row({ onClick, children, right }: { onClick: () => void; children: ReactNode; right?: ReactNode }) {
  return (
    <button className="row" onClick={onClick}>
      <span className="row-main">{children}</span>
      {right && <span className="row-right">{right}</span>}
    </button>
  );
}

function Crumbs({ items, go }: { items: [string, View | null][]; go: Props["go"] }) {
  return (
    <nav className="crumbs" aria-label="Where you are">
      {items.map(([label, v], i) => (
        <span key={i}>
          {i > 0 && <span className="sep">›</span>}
          {v ? (
            <button className="linkish" onClick={() => go(v)}>
              {label}
            </button>
          ) : (
            <span>{label}</span>
          )}
        </span>
      ))}
    </nav>
  );
}

function Source({ data, file, line, side }: { data: Data; file: string | null; line: number | null; side: "before" | "now" }) {
  if (!data.repo || !file) return null;
  const sha = side === "before" ? data.bsha : data.hsha;
  return (
    <a className="src" href={`${data.repo}/blob/${sha}/${file}${line ? "#L" + line : ""}`} target="_blank" rel="noreferrer">
      Open the code {side === "before" ? "as it was" : "as it is now"} ↗
    </a>
  );
}

function ModRow({ data, id, seen, go, right }: { data: Data; id: string; seen: Set<string>; go: Props["go"]; right?: ReactNode }) {
  const m = data.mods[id];
  const c = counts(m);
  return (
    <Row
      onClick={() => go({ kind: "mod", id })}
      right={
        right ?? (
          <>
            {c.added > 0 && <span className="c-add">+{c.added}</span>}
            {c.removed > 0 && <span className="c-del">−{c.removed}</span>}
            {c.changed > 0 && <span className="c-chg">~{c.changed}</span>}
          </>
        )
      }
    >
      <span className={`dot d-${m.status}`} />
      <code>{m.name}</code>
      {seen.has(id) && <span className="seen">✓</span>}
    </Row>
  );
}

function Overview({ data, seen, go }: Props) {
  const order = readingOrder(data);
  const first = firstLinks(data).length;
  const names = namedMods(data).length;
  const left = order.filter((id) => !seen.has(id)).length;
  const fact = (n: number, text: string, v: View, cls = "") =>
    n > 0 && (
      <button className={`fact ${cls}`} onClick={() => go(v)}>
        <b>{n}</b>
        <span>{text}</span>
      </button>
    );
  return (
    <>
      <h2>What this change does</h2>
      <p className="mut">Click a number, a box or an arrow to see more.</p>
      <div className="facts">
        <div className="fact f-new static">
          <b>{data.counts.new}</b>
          <span>new modules</span>
        </div>
        <div className="fact f-gone static">
          <b>{data.counts.gone}</b>
          <span>modules deleted</span>
        </div>
        <div className="fact f-changed static">
          <b>{data.counts.changed}</b>
          <span>modules changed</span>
        </div>
        {fact(first, "links made for the first time", { kind: "first" })}
        {fact(data.gone_routes.length, "API routes removed", { kind: "routes", key: "gone" })}
        {fact(data.new_routes.length, "API routes added", { kind: "routes", key: "added" })}
        {fact(data.touched_routes.length, "routes that call changed code directly", { kind: "routes", key: "touched" })}
        {fact(names, "modules with new named values", { kind: "names" })}
      </div>
      <h3>
        Start here <span className="mut plain">· biggest change first · {left} of {order.length} not looked at yet</span>
      </h3>
      {order.map((id) => (
        <ModRow key={id} data={data} id={id} seen={seen} go={go} />
      ))}
      <h3>How this page was made</h3>
      <p className="mut">
        A script compared the two commits. No AI model was used, so it costs no tokens. {data.hidden} links that are the
        same before and now are left out to keep the map readable. Calls made through a variable or a passed-in object
        may be missing.
      </p>
    </>
  );
}

/** One computed line: what happened to this module. */
function summary(data: Data, id: string) {
  const m = data.mods[id];
  const n = (k: number, one: string, many = one + "s") => `${k} ${k === 1 ? one : many}`;
  const parts: string[] = [];
  const real = m.fns.filter((f) => !f.docs_only);
  const docs = m.fns.length - real.length;
  const by = (k: string) => real.filter((f) => f.kind === k).length;
  if (m.status === "new") parts.push(`New file with ${n(m.fns.length, "function")}`);
  else if (m.status === "gone") parts.push(`File deleted, with its ${n(m.fns.length, "function")}`);
  else {
    if (by("new")) parts.push(`${n(by("new"), "function")} added`);
    if (by("gone")) parts.push(`${n(by("gone"), "function")} removed`);
    if (by("sig")) parts.push(`${n(by("sig"), "signature")} changed`);
    if (by("body")) parts.push(`${n(by("body"), "function")} edited inside`);
    if (docs) parts.push(`${n(docs, "function")} with only comments changed`);
    if (!m.fns.length && m.status === "changed") parts.push("Changed outside any function (imports, settings or class fields)");
  }
  const inc = Object.values(data.edges).filter((e) => e.b === id);
  const out = Object.values(data.edges).filter((e) => e.a === id);
  const w = (list: typeof inc, when: string) => list.filter((e) => e.when === when).length;
  if (m.status === "changed") {
    if (w(inc, "now")) parts.push(`${n(w(inc, "now"), "new caller")}`);
    if (w(inc, "before")) parts.push(`${n(w(inc, "before"), "caller")} gone`);
    if (w(out, "now")) parts.push(`calls ${n(w(out, "now"), "module")} it did not call before`);
    if (w(out, "before")) parts.push(`stopped calling ${n(w(out, "before"), "module")}`);
  }
  return parts.join(" · ") + ".";
}

function FnRow({ f, onClick }: { f: Fn; onClick: () => void }) {
  return (
    <Row onClick={onClick}>
      <code className="fn-name">{f.name}</code>
      {f.route && <span className="route">{f.route}</span>}
      {f.docs_only ? <span className="tag">only comments changed</span> : <Tag kind={f.kind} />}
    </Row>
  );
}

function ModView({ data, view, mode, seen, go }: Props & { view: { kind: "mod"; id: string } }) {
  const m: Mod = data.mods[view.id];
  const main = m.fns.map((f, i) => [f, i] as const).filter(([f]) => f.main);
  const helpers = m.fns.map((f, i) => [f, i] as const).filter(([f]) => !f.main);
  const links = Object.entries(data.edges);
  const out = links.filter(([, e]) => e.a === view.id);
  const inc = links.filter(([, e]) => e.b === view.id);
  const linkRow = (id: string, other: string) => {
    const e = data.edges[id];
    const word = e.when === "now" ? "new" : e.when === "before" ? "removed" : "before and now";
    return (
      <ModRow
        key={id}
        data={data}
        id={other}
        seen={seen}
        go={() => go({ kind: "link", id })}
        right={<span className={`when w-${e.when}`}>{word + (e.first ? " · first time" : "")}</span>}
      />
    );
  };
  return (
    <>
      <Crumbs items={[["Overview", { kind: "overview" }], [m.name, null]]} go={go} />
      <h2>
        <code>{m.name}</code>
      </h2>
      <p>
        <Tag kind={m.status} /> <span className="mut">{m.file}</span>
      </p>
      <p className="sum">{summary(data, view.id)}</p>
      {hiddenIn(mode, m.status) && (
        <p className="note">This module is not on the map in this view. Switch to “What changed” to see it.</p>
      )}
      <Source data={data} file={m.file} line={null} side={m.status === "gone" ? "before" : "now"} />
      {main.length > 0 && <h3>Main functions</h3>}
      {main.map(([f, i]) => (
        <FnRow key={i} f={f} onClick={() => go({ kind: "fn", id: view.id, index: i })} />
      ))}
      {helpers.length > 0 && (
        <details>
          <summary>{helpers.length} helper functions</summary>
          {helpers.map(([f, i]) => (
            <FnRow key={i} f={f} onClick={() => go({ kind: "fn", id: view.id, index: i })} />
          ))}
        </details>
      )}
      {out.length > 0 && <h3>Calls</h3>}
      {out.map(([id, e]) => linkRow(id, e.b))}
      {inc.length > 0 && <h3>Is called by</h3>}
      {inc.map(([id, e]) => linkRow(id, e.a))}
      {m.consts.length > 0 && <h3>New named values</h3>}
      {m.consts.map(([k, v]) => (
        <div className="kv" key={k}>
          <code>{k}</code>
          <code className="mut">{v}</code>
        </div>
      ))}
    </>
  );
}

function CallList({ title, items, cls }: { title: string; items: string[]; cls: string }) {
  if (!items.length) return null;
  return (
    <>
      <h3>{title}</h3>
      {items.map((c) => (
        <div className={`call ${cls}`} key={c}>
          <code>{c}</code>
        </div>
      ))}
    </>
  );
}

function FnView({ data, view, go }: Props & { view: { kind: "fn"; id: string; index: number } }) {
  const m = data.mods[view.id];
  const f = m.fns[view.index];
  const added = f.ch.filter((c) => !f.cb.includes(c));
  const dropped = f.cb.filter((c) => !f.ch.includes(c));
  const kept = f.ch.filter((c) => f.cb.includes(c));
  const same = f.before === f.now;
  return (
    <>
      <Crumbs items={[["Overview", { kind: "overview" }], [m.name, { kind: "mod", id: view.id }], [f.name, null]]} go={go} />
      <h2>
        <code>{f.name}</code>
      </h2>
      <p>
        {f.docs_only ? <span className="tag">only comments changed</span> : <Tag kind={f.kind} />}{" "}
        {f.route && <span className="route">{f.route}</span>}
      </p>
      {f.src_before && f.src_now ? (
        <>
          <h3>What changed inside</h3>
          <Diff before={f.src_before} now={f.src_now} />
        </>
      ) : f.src_now ? (
        <>
          <h3>The new code</h3>
          <Code text={f.src_now} kind="add" />
        </>
      ) : f.src_before ? (
        <>
          <h3>The deleted code</h3>
          <Code text={f.src_before} kind="del" />
        </>
      ) : null}
      {f.before && (
        <>
          <h3>{same ? "Signature (not changed)" : "Signature before"}</h3>
          <pre className={same ? "sig" : "sig s-before"}>{f.before}</pre>
        </>
      )}
      {f.now && !same && (
        <>
          <h3>{f.before ? "Signature now" : "Signature"}</h3>
          <pre className="sig s-now">{f.now}</pre>
        </>
      )}
      <CallList title="Now also calls" items={added} cls="c-new" />
      <CallList title="No longer calls" items={dropped} cls="c-gone" />
      <CallList title={f.kind === "new" || f.kind === "gone" ? "Calls" : "Still calls"} items={kept} cls="" />
      <div className="srcs">
        {f.before && <Source data={data} file={m.file} line={f.bline} side="before" />}
        {f.now && <Source data={data} file={m.file} line={f.hline} side="now" />}
      </div>
    </>
  );
}

function Pairs({ title, pairs, cls }: { title: string; pairs: [string, string][]; cls: string }) {
  if (!pairs.length) return null;
  return (
    <>
      <h3>{title}</h3>
      {pairs.map(([a, b], i) => (
        <div className={`call ${cls}`} key={i}>
          <code>{a}</code> <span className="mut">calls</span> <code>{b}</code>
        </div>
      ))}
    </>
  );
}

function LinkView({ data, view, mode, go }: Props & { view: { kind: "link"; id: string } }) {
  const e = data.edges[view.id];
  const a = data.mods[e.a];
  const b = data.mods[e.b];
  const key = (p: [string, string]) => p.join(" ");
  const was = new Set(e.before.map(key));
  const is = new Set(e.now.map(key));
  const text =
    e.when === "now"
      ? e.first
        ? "New. These two parts had no call between them before this change."
        : "New link between these two modules."
      : e.when === "before"
        ? "Removed. These calls no longer exist."
        : "This link was there before and still is. The calls may have changed.";
  return (
    <>
      <Crumbs items={[["Overview", { kind: "overview" }], [a.name, { kind: "mod", id: e.a }], ["calls " + b.name, null]]} go={go} />
      <h2 className="linkhead">
        <button className="linkish" onClick={() => go({ kind: "mod", id: e.a })}>
          <code>{a.name}</code>
        </button>
        <span className="mut"> calls </span>
        <button className="linkish" onClick={() => go({ kind: "mod", id: e.b })}>
          <code>{b.name}</code>
        </button>
      </h2>
      <p className={`when w-${e.when}`}>{text}</p>
      {((mode === "before" && e.when === "now") || (mode === "now" && e.when === "before")) && (
        <p className="note">This arrow is not on the map in this view. Switch to “What changed” to see it.</p>
      )}
      <Pairs title="New calls" pairs={e.now.filter((p) => !was.has(key(p)))} cls="c-new" />
      <Pairs title="Calls removed" pairs={e.before.filter((p) => !is.has(key(p)))} cls="c-gone" />
      <Pairs title="Calls that stayed" pairs={e.now.filter((p) => was.has(key(p)))} cls="" />
    </>
  );
}

function routesOf(data: Data, key: RouteKey): Route[] {
  return data[ROUTE_LIST[key].field];
}

function RoutesView({ data, view, go }: Props & { view: { kind: "routes"; key: RouteKey } }) {
  const list = routesOf(data, view.key);
  return (
    <>
      <Crumbs items={[["Overview", { kind: "overview" }], [ROUTE_LIST[view.key].title, null]]} go={go} />
      <h2>{ROUTE_LIST[view.key].title}</h2>
      <p className="mut">Click a route to light up the code it reaches.</p>
      {list.map((r, i) => (
        <Row key={i} onClick={() => go({ kind: "flow", key: view.key, index: i })}>
          <span className="route">{r[0]}</span>
          <code className="mut">{r[1]}</code>
        </Row>
      ))}
    </>
  );
}

function FlowView({ data, view, mode, seen, go }: Props & { view: { kind: "flow"; key: RouteKey; index: number } }) {
  const r = routesOf(data, view.key)[view.index];
  const before = new Set(r[3].before.nodes);
  const now = new Set(r[3].now.nodes);
  const added = [...now].filter((n) => !before.has(n));
  const dropped = [...before].filter((n) => !now.has(n));
  const kept = [...now].filter((n) => before.has(n));
  const list = (title: string, ids: string[]) =>
    ids.length > 0 && (
      <>
        <h3>{title}</h3>
        {ids.map((id) => (
          <ModRow key={id} data={data} id={id} seen={seen} go={go} />
        ))}
      </>
    );
  return (
    <>
      <Crumbs
        items={[["Overview", { kind: "overview" }], [ROUTE_LIST[view.key].title, { kind: "routes", key: view.key }], [r[0], null]]}
        go={go}
      />
      <h2>
        <span className="route">{r[0]}</span>
      </h2>
      <p>
        Handled by <code>{r[1]}</code>
      </p>
      <p className="mut">
        The map shows what this route reaches {mode === "before" ? "before the change" : "now"}. Use the switch at the
        top to compare.
      </p>
      {list("Reaches now, did not before", added)}
      {list("No longer reaches", dropped)}
      {list(before.size && now.size ? "Reaches before and now" : "Reaches", kept.length ? kept : [...before, ...now].filter((n, i, a) => a.indexOf(n) === i && !added.includes(n) && !dropped.includes(n)))}
    </>
  );
}

export function Panel(p: Props) {
  const { data, view, seen, go } = p;
  switch (view.kind) {
    case "mod":
      return <ModView {...p} view={view} />;
    case "fn":
      return <FnView {...p} view={view} />;
    case "link":
      return <LinkView {...p} view={view} />;
    case "routes":
      return <RoutesView {...p} view={view} />;
    case "flow":
      return <FlowView {...p} view={view} />;
    case "first": {
      const ids = firstLinks(data);
      return (
        <>
          <Crumbs items={[["Overview", { kind: "overview" }], ["First-time links", null]]} go={go} />
          <h2>Done here for the first time</h2>
          <p className="mut">These two parts had no call between them before this change.</p>
          {ids.map((id) => {
            const e = data.edges[id];
            return (
              <Row key={id} onClick={() => go({ kind: "link", id })}>
                <code>{data.mods[e.a].name}</code> <span className="mut">now calls</span> <code>{data.mods[e.b].name}</code>
              </Row>
            );
          })}
        </>
      );
    }
    case "names":
      return (
        <>
          <Crumbs items={[["Overview", { kind: "overview" }], ["New named values", null]]} go={go} />
          <h2>New named values</h2>
          <p className="mut">Constants and settings this change adds.</p>
          {namedMods(data).map((id) => (
            <div key={id}>
              <ModRow data={data} id={id} seen={seen} go={go} right={<></>} />
              {data.mods[id].consts.map(([k, v]) => (
                <div className="kv" key={k}>
                  <code>{k}</code>
                  <code className="mut">{v}</code>
                </div>
              ))}
            </div>
          ))}
        </>
      );
    case "search": {
      const ids = searchMods(data, view.q);
      const s = view.q.trim().toLowerCase();
      return (
        <>
          <Crumbs items={[["Overview", { kind: "overview" }], ["Search", null]]} go={go} />
          <h2>
            {ids.length} {ids.length === 1 ? "module matches" : "modules match"} “{view.q}”
          </h2>
          {ids.map((id) => (
            <div key={id}>
              <ModRow data={data} id={id} seen={seen} go={go} />
              {data.mods[id].fns.map(
                (f, i) =>
                  f.name.toLowerCase().includes(s) && (
                    <div className="sub" key={i}>
                      <FnRow f={f} onClick={() => go({ kind: "fn", id, index: i })} />
                    </div>
                  ),
              )}
            </div>
          ))}
        </>
      );
    }
    default:
      return <Overview {...p} />;
  }
}
