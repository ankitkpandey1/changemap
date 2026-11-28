import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ReactFlowProvider } from "@xyflow/react";
import { ArrowLeft, ArrowRight, Flag, GitCompareArrows, Maximize2, Moon, PanelRightOpen, Search, Sun, X } from "lucide-react";
import { useFlags } from "./flags";
import { layout, type Placed } from "./layout";
import { MapView, type Badge } from "./MapView";
import { allCalls, arrows, classesOf, classOf, clsId, fnId, fnsOf, isCls, isFn, isPkg, packages, parseCls, parseFn, parts, pkgId, rep, reveal } from "./model";
import { Panel, searchHits } from "./Panel";
import type { Data, Mode, Step, View } from "./types";

const MODES: [Mode, string][] = [
  ["before", "Before"],
  ["now", "Now"],
  ["change", "What changed"],
];

interface Loc {
  mode: Mode;
  view: View;
  /** the summary is open beside the map; only matters on the whole picture */
  panel?: boolean;
}

type Theme = "light" | "dark";

/** The address holds the view, so any view can be linked and Back works. */
function toHash({ mode, view, panel }: Loc) {
  const v = (() => {
    switch (view.kind) {
      case "pkg":
        return `pkg/${view.group}`;
      case "mod":
        return `mod/${view.id}`;
      case "cls":
        return `cls/${view.id}/${encodeURIComponent(view.name)}`;
      case "fn":
        return `fn/${view.id}/${view.index}`;
      case "link":
        return `link/${encodeURIComponent(view.id)}`;
      case "flow":
        return `flow/${view.index}`;
      case "part":
        return `part/${view.index}`;
      case "search":
        return `q/${encodeURIComponent(view.q)}`;
      case "overview":
        return panel ? "summary" : "";
      default:
        return view.kind;
    }
  })();
  return `#${mode}${v ? "/" + v : ""}`;
}

function fromHash(hash: string, data: Data): Loc {
  const [m, kind, a, b] = hash.replace(/^#/, "").split("/");
  const mode: Mode = m === "before" || m === "now" ? m : "change";
  let view: View = { kind: "overview" };
  if (kind === "pkg" && packages(data).has(a)) view = { kind, group: a };
  else if (kind === "mod" && data.mods[a]) view = { kind, id: a };
  else if (kind === "cls" && data.mods[a] && classesOf(data, a).has(decodeURIComponent(b ?? ""))) view = { kind, id: a, name: decodeURIComponent(b) };
  else if (kind === "fn" && data.mods[a]?.fns[+b]) view = { kind, id: a, index: +b };
  else if (kind === "link" && a) view = { kind, id: decodeURIComponent(a) };
  else if (kind === "flows" || kind === "flags") view = { kind };
  else if (kind === "flow" && data.flows?.[+a]) view = { kind, index: +a };
  else if (kind === "part" && parts(data)[+a]) view = { kind, index: +a };
  else if (kind === "q" && a) view = { kind: "search", q: decodeURIComponent(a) };
  return { mode, view, panel: kind === "summary" };
}

/** Boxes that must be open for a view to be seen on the map. */
function needs(data: Data, view: View): string[] {
  switch (view.kind) {
    case "pkg":
      return [pkgId(view.group)];
    case "mod":
      return [...reveal(data, view.id, false), view.id];
    case "cls":
      return [...reveal(data, view.id, true), clsId(view.id, view.name)];
    case "fn":
      return reveal(data, view.id, data.mods[view.id].fns[view.index].name);
    case "flow": {
      const f = data.flows![view.index];
      return [...f.before, ...f.now].flatMap((s) => (s.m ? reveal(data, s.m, s.fn) : []));
    }
    case "part":
      return parts(data)[view.index].mods.flatMap((id) => reveal(data, id, false));
    case "link":
      // keep both ends of the arrow on the map
      return view.id.split(">").flatMap((id) => (isPkg(id) ? [] : isFn(id) ? reveal(data, parseFn(id).mod, parseFn(id).fn) : isCls(id) ? reveal(data, parseCls(id).mod, true) : data.mods[id] ? reveal(data, id, false) : []));
    default:
      return [];
  }
}

function flowSteps(data: Data, view: View, mode: Mode): [Step, "before" | "now"][] {
  if (view.kind !== "flow") return [];
  const f = data.flows![view.index];
  const now = f.now.map((s) => [s, "now"] as [Step, "now"]);
  const before = f.before.map((s) => [s, "before"] as [Step, "before"]);
  return mode === "before" ? before : mode === "now" ? now : [...now, ...before];
}

/** What stays lit on the map for a view. null lights everything. */
function focusOf(data: Data, open: Set<string>, { view, mode }: Loc): Set<string> | null {
  const s = new Set<string>();
  const box = (id: string) => rep(data, open, id, "\u0000");
  const modBox = (id: string) => {
    const b = box(id);
    return isFn(b) ? id : b;
  };
  const around = (hit: (mod: string, fn: string) => boolean) => {
    for (const c of allCalls(data)) {
      if ((mode === "before" && c.when === "now") || (mode === "now" && c.when === "before")) continue;
      if (hit(c.a, c.fa) || hit(c.b, c.fb)) s.add(rep(data, open, c.a, c.fa)).add(rep(data, open, c.b, c.fb));
    }
  };
  switch (view.kind) {
    case "pkg":
      s.add(pkgId(view.group));
      around((m) => data.mods[m].group === view.group);
      return s;
    case "mod":
      s.add(modBox(view.id));
      around((m) => m === view.id);
      return s;
    case "cls":
      s.add(clsId(view.id, view.name));
      around((m, f) => m === view.id && classOf(f) === view.name);
      return s;
    case "fn": {
      const name = data.mods[view.id].fns[view.index].name;
      s.add(fnId(view.id, name));
      around((m, f) => m === view.id && f === name);
      return s;
    }
    case "link": {
      const [a, b] = view.id.split(">");
      return s.add(a).add(b);
    }
    case "flow":
      for (const [st] of flowSteps(data, view, mode)) if (st.m) s.add(rep(data, open, st.m, st.fn));
      return s;
    case "part":
      for (const id of parts(data)[view.index].mods) s.add(modBox(id));
      return s;
    case "search": {
      const hits = searchHits(data, view.q);
      for (const id of hits.mods) s.add(modBox(id));
      for (const f of hits.fns) s.add(rep(data, open, f.id, f.name));
      return s;
    }
    default:
      return null;
  }
}

const sameSet = (a: Set<string>, b: Set<string>) => a.size === b.size && [...a].every((x) => b.has(x));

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
  const [loc, setLoc] = useState<Loc>(() => fromHash(location.hash, data));
  // Boxes the reader opened by hand stay open. Boxes a view needs close again when the view is left,
  // so the map does not fill up while moving between flows and functions.
  const [pinned, setPinned] = useState<Set<string>>(() => new Set());
  const openKey = [...new Set([...pinned, ...needs(data, loc.view)])].sort().join(" ");
  const open = useMemo(() => new Set(openKey ? openKey.split(" ") : []), [openKey]);
  const [lay, setLay] = useState<Placed | null>(null);
  const [fitKey, setFitKey] = useState(0);
  const [seen, markSeen] = useSeen(`changemap:${data.bsha}:${data.hsha}`);
  const search = useRef<HTMLInputElement>(null);
  const flags = useFlags(data);
  const flagged = useMemo(() => new Set(flags.list.map((f) => f.key)), [flags.list]);
  const [theme, setTheme] = useState<Theme>(() => {
    try {
      const t = localStorage.getItem("changemap:theme");
      if (t === "light" || t === "dark") return t;
    } catch {
      /* fall through to the system setting */
    }
    return matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  });
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  const flip = () => {
    const next: Theme = theme === "dark" ? "light" : "dark";
    setTheme(next);
    try {
      localStorage.setItem("changemap:theme", next);
    } catch {
      /* the choice lasts for this visit only */
    }
  };

  useEffect(() => {
    let live = true;
    layout(data, open).then((l) => live && setLay(l));
    return () => {
      live = false;
    };
  }, [data, open]);

  const show = useCallback(
    (next: Loc) => {
      setLoc(next);
      setFitKey((k) => k + 1);
    },
    [],
  );

  useEffect(() => {
    const on = () => show(fromHash(location.hash, data));
    window.addEventListener("hashchange", on);
    window.addEventListener("popstate", on);
    return () => {
      window.removeEventListener("hashchange", on);
      window.removeEventListener("popstate", on);
    };
  }, [data, show]);

  const go = useCallback(
    (next: Loc) => {
      const h = toHash(next);
      if (next.view.kind === "search" && location.hash.startsWith(`#${next.mode}/q/`)) history.replaceState(null, "", h);
      else if (h !== location.hash) history.pushState(null, "", h);
      show(next);
    },
    [show],
  );

  useEffect(() => {
    const v = loc.view;
    if (v.kind === "mod") markSeen(v.id);
    if (v.kind === "cls") markSeen(clsId(v.id, v.name));
    if (v.kind === "fn") markSeen(fnId(v.id, data.mods[v.id].fns[v.index].name));
  }, [loc, data, markSeen]);

  const whole = useCallback(() => {
    setPinned(new Set());
    go({ mode: loc.mode, view: { kind: "overview" } });
  }, [go, loc.mode]);

  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const typing = document.activeElement === search.current;
      if (e.key === "/" && !typing) {
        e.preventDefault();
        search.current?.focus();
      } else if (e.key === "Escape") {
        search.current?.blur();
        go({ mode: loc.mode, view: { kind: "overview" } });
      }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [go, loc.mode]);

  const onBox = (id: string) => {
    const close = (drop: (x: string) => boolean) => setPinned((old) => new Set([...old].filter((x) => !drop(x))));
    const pin = (...ids: string[]) => setPinned((old) => new Set([...old, ...ids]));
    if (isPkg(id)) {
      const group = id.slice(2);
      if (open.has(id)) {
        close((x) => x === id || data.mods[x]?.group === group || (isCls(x) && data.mods[parseCls(x).mod]?.group === group));
        go({ mode: loc.mode, view: { kind: "overview" } });
      } else {
        pin(id);
        go({ mode: loc.mode, view: { kind: "pkg", group } });
      }
    } else if (isCls(id)) {
      const { mod, cls } = parseCls(id);
      if (open.has(id)) {
        close((x) => x === id);
        go({ mode: loc.mode, view: { kind: "mod", id: mod } });
      } else {
        pin(...reveal(data, mod, true), id);
        go({ mode: loc.mode, view: { kind: "cls", id: mod, name: cls } });
      }
    } else if (isFn(id)) {
      const { mod, fn } = parseFn(id);
      const index = data.mods[mod].fns.findIndex((f) => f.name === fn);
      go({ mode: loc.mode, view: index >= 0 ? { kind: "fn", id: mod, index } : { kind: "mod", id: mod } });
    } else if (open.has(id) && fnsOf(data, id).length) {
      close((x) => x === id || (isCls(x) && parseCls(x).mod === id));
      const g = data.mods[id].group;
      go({ mode: loc.mode, view: g ? { kind: "pkg", group: g } : { kind: "overview" } });
    } else {
      pin(...reveal(data, id, false), id);
      go({ mode: loc.mode, view: { kind: "mod", id } });
    }
  };

  // The map is drawn from the layout, so what is lit and numbered is worked out for the boxes it was made for.
  const drawn = lay?.open ?? open;
  const focus = useMemo(() => focusOf(data, drawn, loc), [data, drawn, loc]);
  const badges = useMemo(() => {
    const out = new Map<string, Badge>();
    const count = { before: 0, now: 0 };
    for (const [s, side] of flowSteps(data, loc.view, loc.mode)) {
      const n = ++count[side];
      if (!s.m) continue;
      const id = rep(data, drawn, s.m, s.fn);
      if (!out.has(id)) out.set(id, { n, side });
    }
    return out;
  }, [data, drawn, loc]);
  const arrow = useMemo(() => (loc.view.kind === "link" ? (arrows(data, drawn, loc.mode).find((a) => a.id === (loc.view as { id: string }).id) ?? null) : null), [data, drawn, loc]);

  const v = loc.view;
  const picked = v.kind === "pkg" ? pkgId(v.group) : v.kind === "mod" ? v.id : v.kind === "cls" ? clsId(v.id, v.name) : v.kind === "fn" ? fnId(v.id, data.mods[v.id].fns[v.index].name) : v.kind === "link" ? v.id : null;
  // Arrows between the functions of one module are drawn for the picked function and the steps of a flow only.
  const inside = useMemo(() => {
    const out = new Set<string>();
    const fn = v.kind === "fn" ? data.mods[v.id].fns[v.index].name : null;
    const steps = new Set(flowSteps(data, v, loc.mode).map(([s]) => `${s.m}\0${s.fn}`));
    for (const a of arrows(data, drawn, loc.mode))
      if (a.inner && (a.id === picked || a.calls.some((c) => (v.kind === "fn" && ((c.a === v.id && c.fa === fn) || (c.b === v.id && c.fb === fn))) || (steps.has(`${c.a}\0${c.fa}`) && steps.has(`${c.b}\0${c.fb}`))))) out.add(a.id);
    return out;
  }, [data, drawn, v, loc.mode, picked]);
  // what to keep in sight when the lit boxes do not fit: the picked box, or the first step of a flow
  const first = flowSteps(data, v, loc.mode).find(([s]) => s.m)?.[0];
  const primary = v.kind === "flow" ? (first ? rep(data, drawn, first.m!, first.fn) : null) : picked;
  const short = (s: string) => s.slice(0, 7);
  const q = v.kind === "search" ? v.q : "";
  // The map has the whole width until something is clicked; details then open beside it.
  const side = v.kind !== "overview" || !!loc.panel;

  return (
    <div className="app">
      <header>
        <div className="nav">
          <button className="icon" onClick={() => history.back()} aria-label="Back" title="Back (Alt + left arrow)">
            <ArrowLeft size={17} aria-hidden="true" />
          </button>
          <button className="icon" onClick={() => history.forward()} aria-label="Forward" title="Forward (Alt + right arrow)">
            <ArrowRight size={17} aria-hidden="true" />
          </button>
        </div>
        <div className="brand">
          <GitCompareArrows size={18} aria-hidden="true" /> changemap
        </div>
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
            <button key={m} aria-pressed={loc.mode === m} onClick={() => go({ ...loc, mode: m })}>
              {label}
            </button>
          ))}
        </div>
        <label className="find">
          <Search size={15} aria-hidden="true" />
          <input
            ref={search}
            type="search"
            placeholder="Find a module or function"
            aria-label="Find a module or function"
            value={q}
            onChange={(e) => go({ mode: loc.mode, view: e.target.value ? { kind: "search", q: e.target.value } : { kind: "overview" } })}
          />
          <kbd>/</kbd>
        </label>
        <button className={`pill${flags.list.length ? " has" : ""}`} onClick={() => go({ mode: loc.mode, view: { kind: "flags" } })}>
          <Flag size={14} aria-hidden="true" /> Flags{flags.list.length ? ` · ${flags.list.length}` : ""}
        </button>
        <button className="icon" onClick={flip} aria-label={theme === "dark" ? "Switch to light" : "Switch to dark"} title={theme === "dark" ? "Switch to light" : "Switch to dark"}>
          {theme === "dark" ? <Sun size={17} aria-hidden="true" /> : <Moon size={17} aria-hidden="true" />}
        </button>
      </header>
      <main>
        <section className="map" aria-label="Map of the change">
          {lay ? (
            <ReactFlowProvider>
              <MapView
                data={data}
                layout={lay}
                open={lay.open}
                mode={loc.mode}
                focus={focus}
                picked={picked}
                primary={primary}
                trail={v.kind === "flow"}
                inside={inside}
                badges={badges}
                seen={seen}
                flagged={flagged}
                fitKey={fitKey}
                ready={sameSet(lay.open, open)}
                onBox={onBox}
                onArrow={(id) => go({ mode: loc.mode, view: { kind: "link", id } })}
                onNothing={() => go({ mode: loc.mode, view: { kind: "overview" } })}
              />
            </ReactFlowProvider>
          ) : (
            <p className="mut wait">Drawing the map…</p>
          )}
          <div className="map-top">
            {!side && (
              <button className="pill" onClick={() => go({ mode: loc.mode, view: { kind: "overview" }, panel: true })}>
                <PanelRightOpen size={14} aria-hidden="true" /> Summary
              </button>
            )}
            {(pinned.size > 0 || v.kind !== "overview") && (
              <button className="pill" onClick={whole}>
                <Maximize2 size={14} aria-hidden="true" /> Whole picture
              </button>
            )}
          </div>
          <div className="legend">
            <span><i className="d-new" />new</span>
            <span><i className="d-gone" />deleted</span>
            <span><i className="d-changed" />changed</span>
            <span><i className="d-other" />not edited</span>
            <span><i className="ln l-now" />new call</span>
            <span><i className="ln l-before" />call removed</span>
            <span><i className="ln l-mixed" />calls added and removed</span>
            <span><i className="ln l-guess" />matched by name only</span>
            <span className="mut">+3 −1 ~2 = functions added, removed, changed</span>
            <span className="mut">Click a box to open it, its title to close it. An arrow means “calls”.</span>
            <a href="https://github.com/ankitkpandey1/changemap/issues/new?template=feedback.yml" target="_blank" rel="noreferrer">Feedback</a>
          </div>
        </section>
        {side && (
          <aside aria-label="Details" className={v.kind === "fn" || v.kind === "flow" ? "wide" : ""}>
            <button className="icon close" onClick={() => go({ mode: loc.mode, view: { kind: "overview" } })} aria-label="Close this panel" title="Close (Esc)">
              <X size={17} aria-hidden="true" />
            </button>
            <Panel data={data} view={v} mode={loc.mode} seen={seen} arrow={arrow} flags={flags} go={(view) => go({ mode: loc.mode, view, panel: true })} />
          </aside>
        )}
      </main>
    </div>
  );
}
