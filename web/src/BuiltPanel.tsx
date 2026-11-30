import { Built, Crumbs, ROOT, Row, n, type Props } from "./common";
import { BUILT_WORD, builtSets, type Thing } from "./plan";
import type { BuiltGroup, Data, Fn } from "./types";

/* The page that puts a plan next to the code that was built from it. */

export const tallyThings = (things: Thing[]) =>
  (["module", "function", "variable", "link", "entry"] as const)
    .flatMap((k) => {
      const count = things.filter((t) => t.kind === k).length;
      return count ? [n(count, k === "entry" ? "entry point" : k === "module" ? "file" : k)] : [];
    })
    .join(", ") || "nothing";

/** What was planned and built, planned and not found, and built without being planned: three cards above the summary. */
export function BuiltSummary({ data, go }: { data: Data; go: Props["go"] }) {
  const sets = builtSets(data);
  return (
    <section aria-label="The plan against what was built">
      <h2>{data.plan!.title}</h2>
      <p className="mut small">The plan next to the code that was built. The script compared names: files, functions, calls and entry points. It does not judge whether the code is right.</p>
      {(["missing", "unplanned", "built"] as const).map((g) => (
        <div key={g} className={`group-card g-${g}`}>
          <button className="linkish" onClick={() => go({ kind: "group", of: g })}>
            <b>{BUILT_WORD[g]}</b> · {tallyThings(sets[g])}
          </button>
          {g !== "built" &&
            sets[g].slice(0, 5).map((t, i) => (
              <button key={i} className="linkish block" onClick={() => go(t.view)}>
                <span className="mut small">{t.kind === "module" ? "file" : t.kind}</span>
                <span>
                  <code>{t.title}</code>
                  {t.how && <span className="mut small"> · {t.how}</span>}
                </span>
              </button>
            ))}
          {g !== "built" && sets[g].length > 5 && <span className="mut small">and {sets[g].length - 5} more</span>}
        </div>
      ))}
    </section>
  );
}

export function GroupView({ data, go, of }: Props & { of: BuiltGroup }) {
  const things = builtSets(data)[of];
  return (
    <>
      <Crumbs
        go={go}
        items={[
          [ROOT, { kind: "overview" }],
          [BUILT_WORD[of], null],
        ]}
      />
      <h2>{BUILT_WORD[of]}</h2>
      <p className="sum">{tallyThings(things)}, lit on the map.</p>
      {things.map((t, i) => (
        <Row key={i} onClick={() => go(t.view)}>
          <span className="mut">{t.kind === "module" ? "file" : t.kind}</span>
          <code>{t.title}</code>
          {t.how && <span className="mut small">{t.how}</span>}
        </Row>
      ))}
    </>
  );
}

/** What the plan said about one function, next to its real code: the line, the steps, and each planned call with whether it was found. */
export function PlanSaid({ data, f, go }: { data: Data; f: Fn; go: Props["go"] }) {
  if (!data.plan || !data.built) return null;
  if (f.unplanned)
    return (
      <p className="plan-said">
        <Built x={f} how={f.kind === "gone" ? "deleted" : f.kind === "new" ? undefined : "edited"} /> The plan did not name this {f.var ? "variable" : "function"}.
      </p>
    );
  if (!f.built && !f.does && !f.steps?.length && !f.calls?.length) return null;
  const open = (m: string, fn: string) => {
    const index = data.mods[m]?.fns.findIndex((x) => x.name === fn) ?? -1;
    go(index >= 0 ? { kind: "fn", id: m, index } : { kind: "mod", id: m });
  };
  // the plan may leave the arguments out; when it writes them and the code has others, both are shown
  const plain = (sig: string) => sig.replace(/\s+/g, "");
  const differs = f.built === "yes" && !!f.sig && !!f.now && f.sig.includes("(") && plain(f.sig) !== plain(f.now);
  return (
    <section className="plan-said" aria-label="What the plan said">
      <h3>
        What the plan said <Built x={f} />
      </h3>
      {f.var && f.value && (
        <p className="small">
          <code>{f.value}</code>
          {f.now && f.now !== f.value && (
            <>
              {" "}
              <span className="mut">The code has</span> <code>{f.now}</code>
            </>
          )}
        </p>
      )}
      {f.sig && !f.var && (
        <p className="small">
          <code>{f.sig}</code>
          {differs && (
            <>
              {" "}
              <span className="mut">The code has</span> <code>{f.now}</code>
            </>
          )}
        </p>
      )}
      {f.does && <p className="plan-does">{f.does}</p>}
      {!!f.steps?.length && (
        <ol className="plan-steps">
          {f.steps.map((s) => (
            <li key={s.key}>
              {s.text}
              {s.call && (
                <>
                  {s.text ? ": calls " : "Calls "}
                  <code>{s.call}</code>
                </>
              )}
            </li>
          ))}
        </ol>
      )}
      {!!f.calls?.length && (
        <>
          <p className="mut small">Planned calls, and whether the code makes them:</p>
          {f.calls.map((c) => (
            <div key={c.key} className="prow">
              <button className="linkish" onClick={() => open(c.m, c.fn)}>
                <code>{c.fn}</code>
              </button>
              <span className="mut small">in {data.mods[c.m]?.file}</span>
              <Built x={c} />
            </div>
          ))}
        </>
      )}
      {!!f.extra?.length && (
        <p className="small">
          Calls in the code that the plan did not name: <code>{f.extra.join(", ")}</code>.
        </p>
      )}
    </section>
  );
}
