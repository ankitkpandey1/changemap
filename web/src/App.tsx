import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ReactFlowProvider } from "@xyflow/react";
import { ArrowLeft, ArrowRight, Flag, GitCompareArrows, Keyboard, ListChecks, Maximize2, Moon, Pencil, PanelRightOpen, Redo2, Search, Sun, Undo2, X } from "lucide-react";
import { useFlags, useStored, storeKey, type Verdict } from "./flags";
import { layout, type Placed } from "./layout";
import { Legend } from "./Legend";
import { KeyHelp } from "./KeyHelp";
import { LiveLine } from "./LiveLine";
import { MapView, type Badge } from "./MapView";
import { arrows, clsId, fnId, fnsOf, isCls, isFn, isPkg, parseCls, parseFn, pkgId, rep, reveal } from "./model";
import { flowSteps, focusOf, fromHash, needs, toHash, type Loc } from "./nav";
import { Panel } from "./Panel";
import { answerCounts, planItems, say, usePlanEdits, type PlanCtl } from "./plan";
import { addFresh, carry, carryView, clearMark, decodeKey, encodeKey, marks, type Link } from "./watch";
import type { Data, Mode } from "./types";

const MODES: [Mode, string][] = [
  ["before", "Before"],
  ["now", "Now"],
  ["change", "What changed"],
];
const PLAN_MODES: [Mode, string][] = [
  ["before", "Today"],
  ["now", "After the plan"],
  ["change", "What the plan changes"],
];

type Theme = "light" | "dark";

const sameSet = (a: Set<string>, b: Set<string>) => a.size === b.size && [...a].every((x) => b.has(x));

/** Boxes the reader has looked at. A live page keeps them by file name, because box ids change between builds. */
function useSeen(data: Data) {
  const live = !!data.watch?.live;
  const [raw, save] = useStored<string[]>(`${storeKey(data)}:seen`, []);
  const seen = useMemo(() => new Set(raw.flatMap((k) => (live ? (decodeKey(data, k) ?? []) : k))), [raw, data, live]);
  const mark = (id: string) => {
    const k = live ? encodeKey(data, id) : id;
    if (!raw.includes(k)) save([...raw, k]);
  };
  return [seen, mark] as const;
}

const PANEL_MIN = 320;

/** The edge between the map and the details: drag it, or use the arrow keys, to make the panel wider or narrower. */
function Grip({ width, set }: { width: number | null; set: (w: number, keep: boolean) => void }) {
  const clamp = (w: number) => Math.round(Math.max(PANEL_MIN, Math.min(innerWidth * 0.8, w)));
  const at = () => width ?? document.querySelector("aside")?.getBoundingClientRect().width ?? 420;
  return (
    <div
      className="grip"
      role="separator"
      aria-orientation="vertical"
      aria-label="Make the details panel wider or narrower"
      aria-valuenow={Math.round(at())}
      aria-valuemin={PANEL_MIN}
      tabIndex={0}
      title="Drag to resize. Double click to reset."
      onDoubleClick={() => set(0, true)}
      onKeyDown={(e) => {
        const d = e.key === "ArrowLeft" ? 40 : e.key === "ArrowRight" ? -40 : 0;
        if (!d) return;
        e.preventDefault();
        set(clamp(at() + d), true);
      }}
      onPointerDown={(e) => {
        e.preventDefault();
        const el = e.currentTarget;
        el.setPointerCapture(e.pointerId);
        const move = (m: PointerEvent) => set(clamp(innerWidth - m.clientX), false);
        const up = (m: PointerEvent) => {
          el.releasePointerCapture(e.pointerId);
          el.removeEventListener("pointermove", move);
          el.removeEventListener("pointerup", up);
          set(clamp(innerWidth - m.clientX), true);
        };
        el.addEventListener("pointermove", move);
        el.addEventListener("pointerup", up);
      }}
    />
  );
}

const GLYPH_ORDER: Verdict[] = ["ask", "reject", "accept"];

export function App({ source, link }: { source: Data; link: Link | null }) {
  const flags = useFlags(source);
  const edits = usePlanEdits(source, flags);
  const data = edits.data;
  const plan = !!data.plan;
  const [loc, setLoc] = useState<Loc>(() => fromHash(location.hash, data));
  // Boxes the reader opened by hand stay open. Boxes a view needs close again when the view is left,
  // so the map does not fill up while moving between flows and functions.
  const [pinned, setPinned] = useState<Set<string>>(() => new Set());
  const [trail, setTrail] = useState(() => addFresh(new Map(), source));
  const [edit, setEdit] = useState(false);
  const [linking, setLinking] = useState<string | null>(null);
  const [help, setHelp] = useState(false);
  const [kept, keepWidth] = useStored<number | null>("changemap:panel", null);
  const [dragged, drag] = useState<number | null>(null);
  const panelW = dragged ?? (kept && kept > 0 ? kept : null);

  // A live page got new data: the reader stays where they are, with ids worked out again from file and function names.
  const [shown, setShown] = useState(source);
  if (shown !== source) {
    setShown(source);
    setLoc((l) => ({ ...l, view: carryView(shown, source, l.view) }));
    setPinned((p) => new Set([...p].flatMap((id) => carry(shown, source, id) ?? [])));
    setTrail((t) => addFresh(t, source));
    setLinking(null);
  }

  const openKey = [...new Set([...pinned, ...needs(data, loc.view)])].sort().join(" ");
  const open = useMemo(() => new Set(openKey ? openKey.split(" ") : []), [openKey]);
  const [lay, setLay] = useState<(Placed & { of: Data }) | null>(null);
  const [fitKey, setFitKey] = useState(0);
  const [seen, markSeen] = useSeen(source);
  const search = useRef<HTMLInputElement>(null);
  const flagged = useMemo(() => new Set(plan ? [] : flags.list.map((f) => f.key)), [flags.list, plan]);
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
    layout(data, open).then((l) => live && setLay({ ...l, of: data }));
    return () => {
      live = false;
    };
  }, [data, open]);

  const show = useCallback((next: Loc) => {
    setLoc(next);
    setFitKey((k) => k + 1);
  }, []);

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
      const h = toHash(next, data);
      if (next.view.kind === "search" && location.hash.startsWith(`#${next.mode}/q/`)) history.replaceState(null, "", h);
      else if (h !== location.hash) history.pushState(null, "", h);
      show(next);
    },
    [show, data],
  );

  // opening a box clears its "just changed" mark
  const v0 = loc.view;
  const looked = v0.kind === "mod" ? v0.id : v0.kind === "cls" ? clsId(v0.id, v0.name) : v0.kind === "fn" && data.mods[v0.id]?.fns[v0.index] ? fnId(v0.id, data.mods[v0.id].fns[v0.index].name) : null;
  const [lastLooked, setLastLooked] = useState<string | null>(null);
  if (looked !== lastLooked) {
    setLastLooked(looked);
    if (looked) setTrail((t) => clearMark(t, data, looked));
  }
  useEffect(() => {
    if (looked) markSeen(looked);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [looked]);

  const whole = useCallback(() => {
    setPinned(new Set());
    go({ mode: loc.mode, view: { kind: "overview" } });
  }, [go, loc.mode]);

  const items = useMemo(() => (plan ? planItems(data) : []), [data, plan]);
  const ctl: PlanCtl | null = plan ? { items, edit, edits, linking, setLinking } : null;
  const typing = () => {
    const el = document.activeElement;
    return el instanceof HTMLElement && (el === search.current || el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName));
  };

  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (e.key === "/" && !typing()) {
        e.preventDefault();
        search.current?.focus();
      } else if (e.key === "?" && !typing() && !e.ctrlKey && !e.metaKey && !e.altKey) {
        e.preventDefault();
        setHelp(true);
      } else if (e.key === "Escape") {
        search.current?.blur();
        if (linking) setLinking(null);
        else go({ mode: loc.mode, view: { kind: "overview" } });
      } else if (plan && (e.ctrlKey || e.metaKey) && !typing() && (e.key === "z" || e.key === "Z" || e.key === "y")) {
        e.preventDefault();
        if (e.key === "y" || e.shiftKey) edits.redo();
        else edits.undo();
      }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  });

  const onBox = (id: string) => {
    const close = (drop: (x: string) => boolean) => setPinned((old) => new Set([...old].filter((x) => !drop(x))));
    const pin = (...ids: string[]) => setPinned((old) => new Set([...old, ...ids]));
    // drawing a link: the next module clicked is where it ends; a package opens so its modules can be reached
    if (linking && !isPkg(id)) {
      const target = isFn(id) ? parseFn(id).mod : isCls(id) ? parseCls(id).mod : id;
      if (target !== linking) {
        edits.push(say.addLink(data, linking, target));
        setLinking(null);
        go({ mode: loc.mode === "before" ? "change" : loc.mode, view: { kind: "mod", id: linking } });
      }
      return;
    }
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
  const drawn = lay && lay.of === data ? lay.open : open;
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

  // your answers, drawn on the boxes and arrows they are about
  const verdicts = useMemo(() => {
    const out = new Map<string, Verdict>();
    for (const i of items) {
      const v = flags.get(i.key)?.verdict;
      if (v && (i.kind === "package" || i.kind === "module" || i.kind === "function")) out.set(i.key, v);
    }
    return out;
  }, [items, flags]);
  const arrowVerdicts = useMemo(() => {
    const out = new Map<string, Verdict>();
    if (!plan) return out;
    for (const a of arrows(data, drawn, loc.mode)) {
      const each = a.calls.filter((c) => c.planned).map((c) => flags.get(`l:${c.a}>${c.b}`)?.verdict);
      if (each.length && each.every(Boolean))
        out.set(
          a.id,
          GLYPH_ORDER.find((v) => each.includes(v))!,
        );
    }
    return out;
  }, [data, drawn, loc.mode, plan, flags]);
  const fresh = useMemo(() => marks(data, trail), [data, trail]);

  const v = loc.view;
  const picked =
    v.kind === "pkg"
      ? pkgId(v.group)
      : v.kind === "mod"
        ? v.id
        : v.kind === "cls"
          ? clsId(v.id, v.name)
          : v.kind === "fn"
            ? fnId(v.id, data.mods[v.id].fns[v.index].name)
            : v.kind === "link"
              ? v.id
              : null;
  // Arrows between the functions of one module are drawn for the picked function and the steps of a flow only.
  const inside = useMemo(() => {
    const out = new Set<string>();
    const fn = v.kind === "fn" ? data.mods[v.id].fns[v.index].name : null;
    const steps = new Set(flowSteps(data, v, loc.mode).map(([s]) => `${s.m}\0${s.fn}`));
    for (const a of arrows(data, drawn, loc.mode))
      if (
        a.inner &&
        (a.id === picked ||
          a.calls.some((c) => (v.kind === "fn" && ((c.a === v.id && c.fa === fn) || (c.b === v.id && c.fb === fn))) || (steps.has(`${c.a}\0${c.fa}`) && steps.has(`${c.b}\0${c.fb}`))))
      )
        out.add(a.id);
    return out;
  }, [data, drawn, v, loc.mode, picked]);
  // what to keep in sight when the lit boxes do not fit: the picked box, or the first step of a flow
  const first = flowSteps(data, v, loc.mode).find(([s]) => s.m)?.[0];
  const primary = v.kind === "flow" ? (first ? rep(data, drawn, first.m!, first.fn) : null) : picked;
  const short = (s: string) => s.slice(0, 7);
  const q = v.kind === "search" ? v.q : "";
  // The map has the whole width until something is clicked; details then open beside it.
  const side = v.kind !== "overview" || !!loc.panel;
  const modes = data.plan && data.built ? [...PLAN_MODES, ["built", "Plan against built"] as [Mode, string]] : plan ? PLAN_MODES : MODES;
  const { answered, total } = answerCounts(items, flags);
  const hasRefs = useMemo(() => !!data.reader?.refs || Object.values(data.edges).some((e) => e.refs?.length), [data]);
  const empty = !!data.notice && !Object.keys(data.mods).length;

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
          {plan ? (
            <>
              <span className="kind">Plan</span> {data.plan!.title}
              <span className="mut">on {short(data.plan!.base_sha)}</span>
            </>
          ) : (
            <>
              {data.repo && !data.watch?.live ? (
                <a href={`${data.repo}/compare/${data.bsha}...${data.hsha}`} target="_blank" rel="noreferrer">
                  {data.title ?? data.repo.replace("https://github.com/", "")}
                </a>
              ) : (
                (data.title ?? "Change")
              )}
              <span className="mut">{data.watch?.live ? `${short(data.bsha)} → working tree` : `${short(data.bsha)} → ${short(data.hsha)}`}</span>
            </>
          )}
        </div>
        {link && <LiveLine data={data} link={link} />}
        <div className="tools">
          <div className="seg" role="group" aria-label="Which side to show">
            {modes.map(([m, label]) => (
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
          {plan ? (
            <>
              <button className="icon wide-icon" onClick={edits.undo} disabled={!edits.done.length} title="Undo (Ctrl + Z)">
                <Undo2 size={16} aria-hidden="true" /> Undo
              </button>
              <button className="icon wide-icon" onClick={edits.redo} disabled={!edits.canRedo} title="Redo (Ctrl + Shift + Z)">
                <Redo2 size={16} aria-hidden="true" /> Redo
              </button>
              <button className={`pill${edit ? " on" : ""}`} aria-pressed={edit} onClick={() => setEdit(!edit)} title="Turns on the buttons that rename, add and delete parts of the plan">
                <Pencil size={14} aria-hidden="true" /> Edit the plan
              </button>
              <button className={`pill${answered ? " has" : ""}`} onClick={() => go({ mode: loc.mode, view: { kind: "answers" }, panel: true })}>
                <ListChecks size={14} aria-hidden="true" /> {answered} of {total} answered
              </button>
            </>
          ) : (
            <button className={`pill${flags.list.length ? " has" : ""}`} onClick={() => go({ mode: loc.mode, view: { kind: "flags" } })}>
              <Flag size={14} aria-hidden="true" /> Flags{flags.list.length ? ` · ${flags.list.length}` : ""}
            </button>
          )}
          <button className="icon" onClick={() => setHelp(true)} aria-label="Keyboard keys" title="Keys (?)">
            <Keyboard size={17} aria-hidden="true" />
          </button>
          <button className="icon" onClick={flip} aria-label={theme === "dark" ? "Switch to light" : "Switch to dark"} title={theme === "dark" ? "Switch to light" : "Switch to dark"}>
            {theme === "dark" ? <Sun size={17} aria-hidden="true" /> : <Moon size={17} aria-hidden="true" />}
          </button>
        </div>
      </header>
      {plan && (
        <p className="claim" role="note">
          Dashed means planned by a model. It is a claim, not computed from code.
        </p>
      )}
      {data.notice && !empty && !plan && (
        <p className="claim" role="note">
          {data.notice}
        </p>
      )}
      <main>
        <section className="map" aria-label="Map of the change">
          {empty && (
            <div className="notice" role="status">
              {data.notice}
            </div>
          )}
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
                plan={plan}
                verdicts={verdicts}
                arrowVerdicts={arrowVerdicts}
                fresh={fresh}
                fitKey={fitKey}
                ready={lay.of === data && sameSet(lay.open, open)}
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
            {lay && !(lay.of === data && sameSet(lay.open, open)) && (
              <span className="picking" role="status">
                Drawing the map…
              </span>
            )}
            {linking && (
              <span className="picking" role="status">
                Click the module that <b>{data.mods[linking]?.leaf}</b> calls.
                <button className="btn" onClick={() => setLinking(null)}>
                  Cancel
                </button>
              </span>
            )}
          </div>
          <Legend plan={plan} mode={loc.mode} live={!!source.watch?.live} refs={hasRefs} />
        </section>
        {side && <Grip width={panelW} set={(w, keep) => (keep ? (drag(null), keepWidth(w)) : drag(w))} />}
        {side && (
          <aside aria-label="Details" className={v.kind === "fn" || v.kind === "flow" ? "wide" : ""} style={panelW ? { width: panelW, maxWidth: "80vw" } : undefined}>
            <div className="panel-bar">
              <button className="icon close" onClick={() => go({ mode: loc.mode, view: { kind: "overview" } })} aria-label="Close this panel" title="Close (Esc)">
                <X size={17} aria-hidden="true" />
              </button>
            </div>
            <Panel data={data} view={v} mode={loc.mode} seen={seen} arrow={arrow} flags={flags} plan={ctl} marks={fresh} go={(view) => go({ mode: loc.mode, view, panel: true })} />
          </aside>
        )}
      </main>
      {help && <KeyHelp onClose={() => setHelp(false)} />}
    </div>
  );
}
