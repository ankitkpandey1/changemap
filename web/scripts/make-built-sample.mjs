// Makes a plan-against-built sample from the plan sample: some items built, some missing, some built but never planned.
//   node scripts/make-built-sample.mjs
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const d = JSON.parse(readFileSync(join(here, "../sample/plan-data.json"), "utf8"));

d.built = true;
d.hsha = "b7c1e90";
// steps 1 and 2 were built; step 3 was not started
for (const m of Object.values(d.mods)) {
  m.built = (m.step ?? 1) <= 2 ? "yes" : "no";
  if (m.built === "yes") m.fns.forEach((f, i) => (f.built = i === m.fns.length - 1 && m.fns.length > 1 ? "no" : "yes"));
  else m.fns.forEach((f) => (f.built = "no"));
}
for (const e of Object.values(d.edges)) e.built = d.mods[e.a].built === "yes" && d.mods[e.b].built === "yes" ? "yes" : "no";

// entry points: the first two were built, the third was not found, and two real ones were never planned
d.plan.entries.forEach((e, i) => (e.built = i < 2 ? "yes" : "no"));
const cliId = Object.keys(d.mods).find((id) => d.mods[id].file === "changemap/cli.py");
d.plan.entries.push(
  { label: "main · changemap.cli", kind: "main", status: "added", module_id: cliId, step: null, why: "", unplanned: true },
  { label: "changemap --version", kind: "command", status: "added", module_id: cliId, step: null, why: "", unplanned: true },
);

// real code that nobody planned: a new module, a new function in a planned module, and the links to them
const fn = (name, src) => ({ name, kind: "new", route: null, main: false, before: null, now: null, bline: null, hline: 1, cb: [], ch: [], src_before: null, src_now: src, unplanned: true });
const [cli] = Object.entries(d.mods).find(([, m]) => m.file === "changemap/cli.py");
const [py] = Object.entries(d.mods).find(([, m]) => m.file === "changemap/extract/python.py");
d.mods[cli].fns.push(fn("print_progress", "def print_progress(n):\n    print(n)\n"));
d.mods.u0 = {
  name: "extract.cache",
  leaf: "cache",
  group: "changemap/extract",
  file: "changemap/extract/cache.py",
  status: "new",
  fns: [fn("load", "def load(key):\n    return None\n")],
  consts: [],
  file_before: null,
  file_now: "def load(key):\n    return None\n",
  unplanned: true,
};
d.edges.x0 = { a: py, b: "u0", when: "now", first: false, before: [], now: [["resolve_calls", "load"]], unplanned: true };

// "How it runs" has real flows at the built commit: two entry points that reach the code that was built
const mod = (id) => d.mods[id].name;
const step = (id, fn, depth) => ({ m: id, mod: mod(id), fn, d: depth, st: "only" });
const [delta] = Object.entries(d.mods).find(([, m]) => m.file === "changemap/delta.py");
const [git] = Object.entries(d.mods).find(([, m]) => m.file === "changemap/git.py");
d.flows = [
  { label: "main · changemap.cli", kind: "main", state: "added", before: [], now: [step(cliId, "main", 0), step(cliId, "run", 1), step(delta, "build_delta", 2), step(git, "list_files", 3)] },
  { label: "changemap BASE HEAD", kind: "command", state: "added", before: [], now: [step(cliId, "resolve_commits", 0), step(git, "merge_base", 1)] },
];

writeFileSync(join(here, "../sample/plan-built-data.json"), JSON.stringify(d, null, 1) + "\n");
console.log("wrote sample/plan-built-data.json");
