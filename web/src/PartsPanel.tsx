import { Bot, Layers, PackageOpen } from "lucide-react";
import { Crumbs, FnRow, Paged, ROOT, Row, n, type Props } from "./common";
import { fnById, partsOf, type Part } from "./parts";
import { FlowRow } from "./FlowPanel";
import type { Data, View } from "./types";

/** Where a part is opened: its flow, or the separate edits. */
export const partView = (p: Part): View => (p.flow === null ? { kind: "loose" } : { kind: "flow", index: p.flow });

const plural = (k: number, one: string) => n(k, one);

/** +new ~changed −removed, the same three numbers the box on the map shows. */
export function PartCounts({ p }: { p: Pick<Part, "added" | "changed" | "removed"> }) {
  return (
    <span className="row-right">
      {p.added > 0 && <span className="c-add">+{p.added}</span>}
      {p.changed > 0 && <span className="c-chg">~{p.changed}</span>}
      {p.removed > 0 && <span className="c-del">−{p.removed}</span>}
    </span>
  );
}

/** One part in a list, with the same title and numbers as its box on the map. */
export function PartCard({ p, go }: { p: Part; go: Props["go"] }) {
  const k = p.fns.filter((f) => f.index >= 0 && !f.docs).length;
  return (
    <button className="card part-card" onClick={() => go(partView(p))}>
      {p.by === "agent" ? <Bot size={15} aria-label="written by the agent, not checked" /> : p.by === "loose" ? <PackageOpen size={15} aria-hidden="true" /> : <Layers size={15} aria-hidden="true" />}
      <span className="card-main">
        <b>{p.title}</b>
        {p.starts && <span className="mut small one-line">{p.starts}</span>}
        <span className="mut small">
          {plural(k, "function")}
          {p.lines ? ` · +${p.lines[0].toLocaleString()} −${p.lines[1].toLocaleString()} lines` : ""}
          {p.by === "agent" ? " · written by the agent, not checked" : ""}
        </span>
      </span>
      <PartCounts p={p} />
    </button>
  );
}

/** The parts, in the order the map draws them. The ones the agent says are mechanical are folded at the bottom. */
export function PartsList({ data, agent, go }: { data: Data; agent: boolean; go: Props["go"] }) {
  const parts = partsOf(data, agent);
  if (!parts) return null;
  const main = parts.list.filter((p) => !p.skim);
  const skim = parts.list.filter((p) => p.skim);
  return (
    <>
      <div className="cards">
        {main.map((p) => (
          <PartCard key={p.id} p={p} go={go} />
        ))}
      </div>
      {skim.length > 0 && (
        <details className="skipped">
          <summary>Mechanical, safe to skim (the agent says) · {skim.length}</summary>
          <div className="cards">
            {skim.map((p) => (
              <PartCard key={p.id} p={p} go={go} />
            ))}
          </div>
        </details>
      )}
      {parts.covered.length > 0 && (
        <details className="skipped">
          <summary>Computed flows already covered by the agent's flows · {parts.covered.length}</summary>
          {parts.covered.map((i) => (
            <FlowRow key={i} data={data} index={i} go={go} />
          ))}
        </details>
      )}
    </>
  );
}

/** What the agent's file got wrong, and what it left out: shown as problems, never hidden. */
export function AgentProblems({ data, go }: { data: Data; go: Props["go"] }) {
  const notes = data.flow_notes ?? [];
  const left = data.unclaimed ?? [];
  if (!notes.length && !left.length) return null;
  return (
    <>
      {notes.length > 0 && (
        <>
          <h3>Problems with the agent's file</h3>
          <ul className="problems">
            {notes.map((t, i) => (
              <li key={i} className="note small">
                {t}
              </li>
            ))}
          </ul>
        </>
      )}
      {left.length > 0 && (
        <>
          <h3>Changed, but in none of the agent's flows: {left.length.toLocaleString()}</h3>
          <p className="mut small">The agent's flows do not name these. They are drawn under “Separate edits”.</p>
          <Paged
            step={12}
            items={left}
            show={(id) => {
              const at = fnById(data, id);
              return at ? (
                <FnRow key={id} data={data} id={at.mod} index={at.index} go={go} />
              ) : (
                <Row key={id} onClick={() => go({ kind: "overview" })}>
                  <code>{id}</code>
                </Row>
              );
            }}
          />
        </>
      )}
    </>
  );
}

/** The separate edits: changed functions no other changed function calls, grouped by module. */
export function LooseView({ data, lens, go }: Props) {
  const all = partsOf(data, lens.agent);
  const p = all?.list.find((x) => x.flow === null);
  const folded = all?.folded ?? [];
  const by = new Map<string, number[]>();
  for (const f of p?.fns ?? []) if (f.index >= 0) by.set(f.mod, [...(by.get(f.mod) ?? []), f.index]);
  const groups = [...by].sort((a, b) => b[1].length - a[1].length || data.mods[a[0]].name.localeCompare(data.mods[b[0]].name));
  const total = groups.reduce((t, [, l]) => t + l.length, 0);
  return (
    <>
      <Crumbs
        go={go}
        items={[
          [ROOT, { kind: "overview" }],
          ["Separate edits", null],
        ]}
      />
      <h2>Separate edits</h2>
      <p className="sum">
        {plural(total, "changed function")} in {plural(groups.length, "module")}.
      </p>
      <p className="mut small">{p?.starts || "Changed functions that no other changed function calls."}</p>
      {groups.length === 0 && <p className="mut">Every changed function is in one of the parts.</p>}
      {!!folded.length && (
        <>
          <h3>Small groups drawn here</h3>
          <p className="mut small">Changed functions that call each other, too few to be a box of their own. Click one to walk it.</p>
          {folded.map((i) => (
            <FlowRow key={i} data={data} index={i} go={go} />
          ))}
          <h3>Edits on their own</h3>
        </>
      )}
      <Paged
        step={20}
        items={groups}
        show={([id, list]) => (
          <section key={id} className="loose-mod">
            <Row onClick={() => go({ kind: "mod", id })} right={<span className="mut small">{plural(list.length, "function")}</span>}>
              <code>{data.mods[id].name}</code>
            </Row>
            {list.slice(0, 6).map((index) => (
              <FnRow key={index} data={data} id={id} index={index} go={go} />
            ))}
            {list.length > 6 && (
              <button className="more" onClick={() => go({ kind: "mod", id })}>
                and {list.length - 6} more in this module
              </button>
            )}
          </section>
        )}
      />
    </>
  );
}
