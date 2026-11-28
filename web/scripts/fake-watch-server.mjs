// A stand-in for `changemap --watch`, for testing the live page without a repository.
// Serves the built page with sample data, /data.json, and /events (server-sent events).
//   node scripts/fake-watch-server.mjs [data.json] [port]
// Then: /poke rebuilds with a change (box ids shift), /problem sends a failed rebuild,
// /drop closes the open event streams so the page has to reconnect.
import { createServer } from "node:http";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const first = JSON.parse(readFileSync(process.argv[2] ?? join(here, "../sample/data.json"), "utf8"));
const port = Number(process.argv[3] ?? 8791);
const page = readFileSync(join(here, "../dist/index.html"), "utf8");

/** Give every module an id from its place in name order, so a new module moves the ids after it. */
function renumber(d) {
  const names = Object.keys(d.mods).sort((a, b) => d.mods[a].name.localeCompare(d.mods[b].name));
  const to = Object.fromEntries(names.map((id, i) => [id, `n${i}`]));
  const next = structuredClone(d);
  next.mods = Object.fromEntries(names.map((id) => [to[id], d.mods[id]]));
  for (const e of Object.values(next.edges)) [e.a, e.b] = [to[e.a], to[e.b]];
  for (const f of next.flows ?? []) for (const s of [...f.before, ...f.now]) if (s.m) s.m = to[s.m];
  for (const list of [next.new_routes, next.gone_routes, next.touched_routes])
    for (const r of list) [r[2], r[3]] = [to[r[2]] ?? r[2], JSON.parse(JSON.stringify(r[3]).replace(/"n\d+"/g, (m) => `"${to[m.slice(1, -1)] ?? m.slice(1, -1)}"`))];
  return { data: next, to };
}

let version = 1;
let data = { ...first, hsha: "worktree", title: "Working tree", watch: { version, live: true, fresh: { mods: [], fns: [], at: new Date().toISOString(), files: [] } } };
let problem = null;
const clients = new Set();
const send = (res, event, body) => res.write(`event: ${event}\ndata: ${JSON.stringify(body)}\n\n`);

function poke() {
  version++;
  const base = structuredClone(data);
  const ids = Object.keys(base.mods);
  const target = ids[version % ids.length];
  const other = ids[(version * 7 + 3) % ids.length];
  const fn = `added_in_build_${version}`;
  base.mods[target].fns.push({
    name: fn,
    kind: "new",
    route: null,
    main: false,
    before: null,
    now: "def x(): pass",
    bline: null,
    hline: 1,
    cb: [],
    ch: [],
    src_before: null,
    src_now: `def ${fn}():\n    return ${version}\n`,
  });
  const fresh = `aaa.fresh_${version}`;
  base.mods["zz"] = { name: fresh, leaf: `fresh_${version}`, group: null, file: `${fresh.replace(".", "/")}.py`, status: "new", fns: [], consts: [], file_before: null, file_now: "x = 1\n" };
  const { data: next, to } = renumber(base);
  const idOf = (name) => Object.keys(next.mods).find((id) => next.mods[id].name === name);
  next.watch = {
    version,
    live: true,
    fresh: { mods: [to.zz, to[target], to[other]], fns: [[to[target], fn]], at: new Date().toISOString(), files: [next.mods[to[target]].file, next.mods[to.zz].file] },
  };
  void idOf;
  data = next;
  problem = null;
  for (const res of clients) send(res, "build", { version, at: next.watch.fresh.at });
}

createServer((req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname === "/events") {
    res.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-store" });
    res.write(": hello\n\n");
    clients.add(res);
    req.on("close", () => clients.delete(res));
    if (Number(url.searchParams.get("since") ?? 0) < version) send(res, "build", { version, at: data.watch.fresh.at });
    if (problem) send(res, "problem", { message: problem, at: new Date().toISOString() });
  } else if (url.pathname === "/data.json") {
    res.writeHead(200, { "content-type": "application/json", "cache-control": "no-store" });
    res.end(JSON.stringify(data));
  } else if (url.pathname === "/poke") {
    poke();
    res.end(`version ${version}\n`);
  } else if (url.pathname === "/problem") {
    problem = "Could not read pkg/broken.py: it has a syntax error. Showing the last good page.";
    for (const c of clients) send(c, "problem", { message: problem, at: new Date().toISOString() });
    res.end("problem sent\n");
  } else if (url.pathname === "/drop") {
    for (const c of clients) c.end();
    clients.clear();
    res.end("dropped\n");
  } else {
    res.writeHead(200, { "content-type": "text/html" });
    res.end(page.replace("__CHANGEMAP_DATA__", () => JSON.stringify(data).replaceAll("</", "<\\/")));
  }
}).listen(port, "127.0.0.1", () => console.log(`http://127.0.0.1:${port}/`));
