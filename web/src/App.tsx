import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ReactFlowProvider } from "@xyflow/react";
import { layout, type Layout } from "./layout";
import { MapView } from "./MapView";
import { firstLinks, namedMods, Panel, searchMods } from "./Panel";
import { ROUTE_LIST, type Data, type Mode, type RouteKey, type View } from "./types";

const MODES: [Mode, string][] = [
  ["before", "Before"],
  ["now", "Now"],
  ["change", "What changed"],
];

interface Loc {
  mode: Mode;
  view: View;
}

/** The address holds the whole state, so any view can be linked and Back works. */
function toHash({ mode, view }: Loc) {
  const v = (() => {
    switch (view.kind) {
      case "mod":
        return `mod/${view.id}`;
      case "fn":
        return `fn/${view.id}/${view.index}`;
      case "link":
        return `link/${view.id}`;
      case "routes":
        return `routes/${view.key}`;
      case "flow":
        return `flow/${view.key}/${view.index}`;
      case "search":
        return `q/${encodeURIComponent(view.q)}`;
      case "overview":
        return "";
      default:
        return view.kind;
    }
  })();
  return `#${mode}${v ? "/" + v : ""}`;
}

function fromHash(hash: string, data: Data): Loc {
  const [m, kind, a, b] = hash.replace(/^#/, "").split("/");
  const mode: Mode = m === "before" || m === "now" ? m : "change";
  const key = (a in ROUTE_LIST ? a : null) as RouteKey | null;
  let view: View = { kind: "overview" };
  if (kind === "mod" && data.mods[a]) view = { kind, id: a };
  else if (kind === "fn" && data.mods[a]?.fns[+b]) view = { kind, id: a, index: +b };
  else if (kind === "link" && data.edges[a]) view = { kind, id: a };
  else if (kind === "routes" && key) view = { kind, key };
  else if (kind === "flow" && key && data[ROUTE_LIST[key].field][+b]) view = { kind, key, index: +b };
  else if (kind === "first" || kind === "names") view = { kind };
  else if (kind === "q" && a) view = { kind: "search", q: decodeURIComponent(a) };
  return { mode, view };
}

function shown(when: string, mode: Mode) {
  return !((mode === "before" && when === "now") || (mode === "now" && when === "before"));
}

/** What stays lit on the map for a view. null lights everything. */
function focusOf(data: Data, { view, mode }: Loc): Set<string> | null {
  const s = new Set<string>();
  const addLink = (id: string) => {
    const e = data.edges[id];
    s.add(id).add(e.a).add(e.b);
  };
  switch (view.kind) {
    case "overview":
      return null;
    case "mod":
    case "fn":
      s.add(view.id);
      for (const [id, e] of Object.entries(data.edges))
        if ((e.a === view.id || e.b === view.id) && shown(e.when, mode)) addLink(id);
      return s;
    case "link":
      addLink(view.id);
      return s;
    case "routes":
      for (const r of data[ROUTE_LIST[view.key].field]) if (r[2]) s.add(r[2]);
      return s;
    case "flow": {
      const r = data[ROUTE_LIST[view.key].field][view.index][3];
      for (const side of mode === "before" ? [r.before] : mode === "now" ? [r.now] : [r.before, r.now]) {
        side.nodes.forEach((n) => s.add(n));
        side.edges.forEach((e) => s.add(e));
      }
      return s;
    }
    case "first":
      firstLinks(data).forEach(addLink);
      return s;
    case "names":
      return new Set(namedMods(data));
    case "search":
      return new Set(searchMods(data, view.q));
  }
}

function useSeen(key: string) {
  const [seen, setSeen] = useState<Set<string>>(() => {
    try {
      return new Set(JSON.parse(localStorage.getItem(key) ?? "[]"));
    } catch {
      return new Set();
    }
  });
  const mark = useCallback(
    (id: string) =>
      setSeen((old) => {
        if (old.has(id)) return old;
        const next = new Set(old).add(id);
        try {
          localStorage.setItem(key, JSON.stringify([...next]));
        } catch {
          /* private window: the marks last for this visit only */
        }
        return next;
      }),
    [key],
  );
  return [seen, mark] as const;
}

export function App({ data }: { data: Data }) {
  const [lay, setLay] = useState<Layout | null>(null);
  const [loc, setLoc] = useState<Loc>(() => fromHash(location.hash, data));
  const [fitKey, setFitKey] = useState(0);
  const [seen, markSeen] = useSeen(`changemap:${data.bsha}:${data.hsha}`);
  const search = useRef<HTMLInputElement>(null);

  useEffect(() => {
    layout(data).then(setLay);
  }, [data]);

  useEffect(() => {
    const on = () => setLoc(fromHash(location.hash, data));
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, [data]);

  const go = useCallback((next: Loc, fit: boolean) => {
    const h = toHash(next);
    if (next.view.kind === "search" && location.hash.startsWith(`#${next.mode}/q/`)) history.replaceState(null, "", h);
    else if (h !== location.hash) history.pushState(null, "", h);
    setLoc(next);
    if (fit) setFitKey((k) => k + 1);
  }, []);

  useEffect(() => {
    if (loc.view.kind === "mod" || loc.view.kind === "fn") markSeen(loc.view.id);
  }, [loc, markSeen]);

  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const typing = document.activeElement === search.current;
      if (e.key === "/" && !typing) {
        e.preventDefault();
        search.current?.focus();
      } else if (e.key === "Escape") {
        search.current?.blur();
        go({ mode: loc.mode, view: { kind: "overview" } }, true);
      }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [go, loc.mode]);

  const focus = useMemo(() => focusOf(data, loc), [data, loc]);
  const picked = "id" in loc.view ? loc.view.id : null;
  const short = (s: string) => s.slice(0, 7);
  const q = loc.view.kind === "search" ? loc.view.q : "";

  return (
    <div className="app">
      <header>
        <div className="brand">changemap</div>
        <div className="what">
          {data.repo ? (
            <a href={`${data.repo}/compare/${data.bsha}...${data.hsha}`} target="_blank" rel="noreferrer">
              {data.title ?? data.repo.replace("https://github.com/", "")}
            </a>
          ) : (
            (data.title ?? "Change")
          )}
          <span className="mut">
            {short(data.bsha)} → {short(data.hsha)}
          </span>
        </div>
        <div className="seg" role="group" aria-label="Which side to show">
          {MODES.map(([m, label]) => (
            <button key={m} aria-pressed={loc.mode === m} onClick={() => go({ ...loc, mode: m }, false)}>
              {label}
            </button>
          ))}
        </div>
        <input
          ref={search}
          type="search"
          placeholder="Find a module or function ( / )"
          aria-label="Find a module or function"
          value={q}
          onChange={(e) =>
            go({ mode: loc.mode, view: e.target.value ? { kind: "search", q: e.target.value } : { kind: "overview" } }, true)
          }
        />
      </header>
      <main>
        <section className="map" aria-label="Map of the change">
          {lay ? (
            <ReactFlowProvider>
              <MapView
                data={data}
                layout={lay}
                mode={loc.mode}
                focus={focus}
                picked={picked}
                seen={seen}
                fitKey={fitKey}
                onPick={(id) =>
                  go(
                    {
                      mode: loc.mode,
                      view: !id ? { kind: "overview" } : data.mods[id] ? { kind: "mod", id } : { kind: "link", id },
                    },
                    false,
                  )
                }
              />
            </ReactFlowProvider>
          ) : (
            <p className="mut wait">Drawing the map…</p>
          )}
          <div className="legend">
            <span><i className="d-new" />new</span>
            <span><i className="d-gone" />deleted</span>
            <span><i className="d-changed" />changed</span>
            <span><i className="d-other" />not edited</span>
            <span><i className="ln l-now" />new call</span>
            <span><i className="ln l-before" />call removed</span>
            <span className="mut">An arrow means “calls”. +3 −1 ~2 = functions added, removed, changed.</span>
          </div>
        </section>
        <aside aria-label="Details" className={loc.view.kind === "fn" ? "wide" : ""}>
          <Panel data={data} view={loc.view} mode={loc.mode} seen={seen} go={(view) => go({ mode: loc.mode, view }, true)} />
        </aside>
      </main>
    </div>
  );
}
