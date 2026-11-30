import { n } from "./common";
import type { Data, Other } from "./types";

/** The author's own words about the change: commit subjects and the description. Shown as written, not checked. */
export function AuthorWords({ data }: { data: Data }) {
  const commits = data.commits ?? [];
  const about = data.about?.trim();
  if (!commits.length && !about) return null;
  const long = commits.length > 5 || (about?.length ?? 0) > 500;
  const body = (
    <>
      {about && <p className="about">{about}</p>}
      {commits.length > 0 && (
        <ol className="commits">
          {commits.map((c, i) => (
            <li key={i + c.id}>
              <code className="sha">{c.id.slice(0, 7)}</code> <span>{c.subject}</span>
            </li>
          ))}
        </ol>
      )}
    </>
  );
  const said = [commits.length && `${n(commits.length, "commit subject")}`, about && "the description"].filter(Boolean).join(" and ");
  return (
    <section className="author" aria-label="The author's words">
      {long ? (
        <details>
          <summary>
            <b>The author's words</b> <span className="mut small">· {said} · not checked against the code</span>
          </summary>
          {body}
        </details>
      ) : (
        <>
          <h3>
            The author's words <span className="mut small plain">· not checked against the code</span>
          </h3>
          {body}
        </>
      )}
    </section>
  );
}

const KIND_WORD: Record<string, string> = {
  test: "Tests",
  tests: "Tests",
  docs: "Documentation",
  doc: "Documentation",
  config: "Configuration",
  dependencies: "Dependencies",
  dependency: "Dependencies",
  migration: "Migrations",
  migrations: "Migrations",
  ci: "CI",
  data: "Data files",
  source: "Other source files",
};
const kindWord = (kind: string) => KIND_WORD[kind.toLowerCase()] ?? kind.charAt(0).toUpperCase() + kind.slice(1);
const STATE_WORD: Record<string, string> = { added: "new", new: "new", removed: "deleted", deleted: "deleted", gone: "deleted", changed: "changed", renamed: "renamed" };

/** Changed files that are not drawn on the map, grouped by kind, so the reader knows what else was touched. */
export function OtherFiles({ data }: { data: Data }) {
  const other = data.other ?? [];
  if (!other.length) return null;
  const by = new Map<string, Other[]>();
  for (const o of other) by.set(o.kind, [...(by.get(o.kind) ?? []), o]);
  const lines = (list: Other[]) => list.reduce<[number, number]>((t, o) => [t[0] + (o.lines?.[0] ?? 0), t[1] + (o.lines?.[1] ?? 0)], [0, 0]);
  // the data lists at most so many rows; `other_total` and `other_more` say how many files there really are
  const total = data.other_total?.files ?? other.length + (data.other_more ?? 0);
  const more = Math.max(0, total - other.length);
  return (
    <>
      <h3>Also changed, outside the map</h3>
      <p className="mut small">
        {more > 0
          ? `${total.toLocaleString()} changed files · showing ${other.length.toLocaleString()}. The map does not draw them. Line counts are for the files shown.`
          : `${n(other.length, "changed file")} that the map does not draw, by kind.`}
      </p>
      {[...by]
        .sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]))
        .map(([kind, list]) => {
          const [a, r] = lines(list);
          return (
            <details key={kind} className="skipped">
              <summary>
                {kindWord(kind)} · {n(data.other_total?.kinds?.[kind] ?? list.length, "file")}
                {(data.other_total?.kinds?.[kind] ?? list.length) > list.length ? ` · showing ${list.length.toLocaleString()}` : ""}
                {a || r ? ` · +${a.toLocaleString()} −${r.toLocaleString()} lines` : ""}
              </summary>
              <ul className="missed">
                {list.map((o) => (
                  <li key={o.path}>
                    <code>{o.path}</code>
                    <span className="mut small">
                      {o.state ? ` ${STATE_WORD[o.state] ?? o.state}` : ""}
                      {Array.isArray(o.lines) ? ` · +${o.lines[0]} −${o.lines[1]}` : ""}
                    </span>
                  </li>
                ))}
              </ul>
            </details>
          );
        })}
    </>
  );
}

/** The changed test files that name a function. Null when the data does not list the other changed files. */
export function testFilesFor(data: Data, mod: string, name: string): Other[] | null {
  if (!data.other) return null;
  const id = `${data.mods[mod].module ?? data.mods[mod].name}:${name}`;
  return data.other.filter((o) => /^tests?$/i.test(o.kind) && o.names?.some((x) => x === name || x === id));
}

/** A plain fact about a function: which changed test files name it. No judgement is made from it. */
export function TestFiles({ data, mod, name }: { data: Data; mod: string; name: string }) {
  const files = testFilesFor(data, mod, name);
  if (!files) return null;
  if (!files.length) {
    const id = `${data.mods[mod].module ?? data.mods[mod].name}:${name}`;
    // a name search could not answer for this function (or the list of test files is cut short): say so, not "none"
    if (data.tests_unknown?.includes(id) || (!data.other_total && ((data.other_more ?? 0) > 0 || data.other?.some((o) => o.names_more))))
      return <p className="mut small test-fact">Not known whether a changed test names it.</p>;
    return <p className="mut small test-fact">No changed test file names it.</p>;
  }
  return (
    <div className="test-fact">
      <p className="mut small">Named in {n(files.length, "changed test file")}:</p>
      <ul className="missed">
        {files.slice(0, 8).map((o) => (
          <li key={o.path}>
            <code>{o.path}</code>
          </li>
        ))}
        {files.length > 8 && <li className="mut small">and {files.length - 8} more</li>}
      </ul>
    </div>
  );
}
