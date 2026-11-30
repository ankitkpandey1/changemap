import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ReactFlowProvider } from "@xyflow/react";
import { ArrowLeft, ArrowRight, Bot, Flag, FolderTree, GitCompareArrows, Keyboard, LayoutGrid, ListChecks, Maximize2, Moon, PanelRightOpen, Search, Sun, X } from "lucide-react";
import { callKey, useAnswers } from "./answers";
import { useFlags, useStored, storeKey } from "./flags";
import { layout, peek, type Placed } from "./layout";
import { LOOSE, NONE, ONLY_BEFORE, ONLY_NOW, isPartBox, lensIds, type Lens, partBox } from "./lens";
import { partsOf, worthParts } from "./parts";
import { Legend } from "./Legend";
import { KeyHelp } from "./KeyHelp";
import { LiveLine } from "./LiveLine";
import { MapView, type Badge } from "./MapView";
import { arrows, clsId, fnId, fnsOf, hasVars, isCls, isFn, isPkg, parseCls, parseFn, pkgId, rep, reveal } from "./model";
import { defaultPins, flowSteps, fnOfView, focusOf, fromHash, likelyOpens, needs, stopsOf, toHash, tourStep, type Loc } from "./nav";
import { Panel } from "./Panel";
import { SendBar } from "./PlanSummary";
import { addFresh, carry, carryView, clearMark, decodeKey, encodeKey, marks, type Link, type Mark } from "./watch";
import type { Data, Mode, Verdict } from "./types";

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

const GLYPH_ORDER: Verdict[] = ["reject", "ask", "more", "accept"];
const KEYS: Record<string, Verdict> = { a: "accept", x: "reject", q: "ask", m: "more" };

export function App({ source, link }: { source: Data; link: Link | null }) {
  const flags = useFlags(source);
  const data = source;
  const plan = !!data.plan;
  // a plan that is not built yet is answered; null on every other page
  const answers = useAnswers(data, link?.kind === "lost");
  const asking = !!answers;
  const [loc, setLoc] = useState<Loc>(() => fromHash(location.hash, data));
  // Boxes the reader opened by hand stay open. Boxes a view needs close again when the view is left,
  // so the map does not fill up while moving between flows and functions.
  const [pinned, setPinned] = useState<Set<string>>(() => defaultPins(data));
  // by part or by folder: the page picks the one that shows the change best, until the reader picks
  const [chosen, choose] = useStored<"parts" | "folders" | null>("changemap:lens", null);
  const [agentOn, setAgentOn] = useStored<boolean>("changemap:agent", true);
  // A flow is read as a list from top to bottom, and that list is drawn by part. A flow opened from By folder
  // is shown by part until the reader is back at the whole picture, which is drawn as they chose.
  const [flowAsList, setFlowAsList] = useState(false);
  // the parts of a plan are the plan itself, so they cannot be hidden
  const withAgent = asking || agentOn;
  const hasParts = useMemo(() => !!partsOf(data, withAgent)?.list.some((p) => p.by !== "loose"), [data, withAgent]);
  const byChoice = hasParts && (chosen ? chosen === "parts" : worthParts(data));
  const listNow = loc.view.kind === "overview" ? false : flowAsList || (loc.view.kind === "flow" && hasParts && !byChoice && needs(data, loc.view, { parts: true, agent: withAgent }).length > 0);
  if (listNow !== flowAsList) setFlowAsList(listNow);
  const lens: Lens = useMemo(() => ({ parts: byChoice || (hasParts && listNow), agent: withAgent }), [byChoice, hasParts, listNow, withAgent]);
  const hasAgent = !asking && !!data.flows?.some((f) => f.by === "agent");
  const planParts = !!data.built && !!data.flows?.some((f) => f.planned);
  const canParts = !!partsOf(data, true)?.list.some((p) => p.by !== "loose");
  const [trail, setTrail] = useState(() => addFresh(new Map(), source));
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
  }

  // A flow drawn as a list of its own stays on the map while the reader looks at a step of it that is not a stop:
  // a function that was not edited opens as a function or a module, and the list it was clicked in does not go away.
  const [listed, setListed] = useState<number | null>(null);
  const view0 = loc.view;
  const ownList = view0.kind === "flow" && lens.parts && !partsOf(data, lens.agent)?.list.some((p) => p.flow === view0.index) ? view0.index : null;
  const onList = (i: number) => {
    const steps = [...(data.flows?.[i]?.now ?? []), ...(data.flows?.[i]?.before ?? [])];
    if (view0.kind === "mod") return steps.some((s) => s.m === view0.id);
    return view0.kind === "fn" && steps.some((s) => s.m === view0.id && s.fn === data.mods[view0.id].fns[view0.index].name);
  };
  const keptList = ownList ?? (listed !== null && lens.parts && onList(listed) ? listed : null);
  if (keptList !== listed) setListed(keptList);
  const need = keptList !== null && ownList === null ? [partBox(keptList)] : [...needs(data, loc.view, lens)];
  // an open part is drawn from the steps of the side that is shown
  const oneSide = lens.parts && (loc.mode === "before" || loc.mode === "now") && need.some(isPartBox) ? [loc.mode === "before" ? ONLY_BEFORE : ONLY_NOW] : [];
  const openKey = [...new Set([...(lens.parts ? [] : pinned), ...need, ...lensIds(lens), ...oneSide])].sort().join(" ");
  const open = useMemo(() => new Set(openKey ? openKey.split(" ") : []), [openKey]);
  const [made, setLay] = useState<(Placed & { of: Data }) | null>(null);
  // a layout made before is used in the same render, so Back and Forward draw at once
  const reuse = peek(data, open);
  const lay = useMemo(() => (reuse ? { ...reuse, of: data } : made), [reuse, made, data]);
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

  // when the picture is up and the page is quiet, the boxes a click is likely to open are laid out on a second worker
  const ready = !!lay && lay.of === data;
  useEffect(() => {
    if (!ready) return;
    let live = true;
    const todo = likelyOpens(data, lens, pinned);
    const next = (i: number) => {
      if (!live || i >= todo.length) return;
      layout(data, todo[i], true).then(
        () => next(i + 1),
        () => next(i + 1),
      );
    };
    const t = setTimeout(() => next(0), 400);
    return () => {
      live = false;
      clearTimeout(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, data, lens]);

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
  const at = fnOfView(data, v0);
  const looked = v0.kind === "mod" ? v0.id : v0.kind === "cls" ? clsId(v0.id, v0.name) : at ? fnId(at.id, data.mods[at.id].fns[at.index].name) : null;
  const [lastLooked, setLastLooked] = useState<string | null>(null);
  if (looked !== lastLooked) {
    setLastLooked(looked);
    if (looked) setTrail((t) => clearMark(t, data, looked));
  }
  useEffect(() => {
    if (looked) markSeen(looked);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [looked]);

  // the opening picture: everything as it was drawn first, with the summary beside it
  const whole = useCallback(() => {
    setPinned(defaultPins(data));
    go({ mode: loc.mode, view: { kind: "overview" }, panel: true });
  }, [go, loc.mode, data]);
  const pickLens = (next: "parts" | "folders") => {
    choose(next);
    setPinned(defaultPins(data));
    go({ mode: loc.mode, view: { kind: "overview" }, panel: true });
  };

  const typing = () => {
    const el = document.activeElement;
    return el instanceof HTMLElement && (el === search.current || el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName));
  };

  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      // while a dialog is open the keys belong to it, not to the page behind
      if (document.querySelector('[aria-modal="true"]')) return;
      if (e.key === "/" && !typing()) {
        e.preventDefault();
        search.current?.focus();
      } else if (e.key === "?" && !typing() && !e.ctrlKey && !e.metaKey && !e.altKey) {
        e.preventDefault();
        setHelp(true);
      } else if (e.key === "Escape") {
        // Esc in a box you are typing in only leaves the box: the view stays, so the next key is about the same thing
        const el = document.activeElement;
        if (el instanceof HTMLElement && el !== search.current && el.tagName !== "SELECT" && typing()) return el.blur();
        search.current?.blur();
        // back to the opening picture; once more closes the summary
        if (loc.view.kind !== "overview") go({ mode: loc.mode, view: { kind: "overview" }, panel: true });
        else go({ mode: loc.mode, view: { kind: "overview" } });
      } else if (["n", "p", "j", "k"].includes(e.key) && !typing() && !e.ctrlKey && !e.metaKey && !e.altKey) {
        // j and k do what n and p do
        const to = tourStep(data, lens.agent, loc.view, loc.mode, e.key === "n" || e.key === "j" ? 1 : -1);
        if (to) go({ mode: loc.mode, view: to, panel: true });
      } else if (asking && KEYS[e.key] && !typing() && !e.ctrlKey && !e.metaKey && !e.altKey) {
        // the answer keys press the buttons of the open panel, so a key and a click do the same
        const button = document.querySelector<HTMLButtonElement>(`[data-answer="main"] .a-${KEYS[e.key]}`);
        if (button) {
          e.preventDefault();
          button.click();
        }
      }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  });

  const onBox = (id: string) => {
    const close = (drop: (x: string) => boolean) => setPinned((old) => new Set([...old].filter((x) => !drop(x))));
    const pin = (...ids: string[]) => setPinned((old) => new Set([...old, ...ids]));
    if (isPartBox(id)) {
      const part = partsOf(data, lens.agent)?.list.find((p) => p.id === id);
      const here = v0.kind === "loose" ? LOOSE : v0.kind === "flow" ? (partsOf(data, lens.agent)?.list.find((p) => p.flow === v0.index)?.id ?? null) : null;
      if (!part || here === id) go({ mode: loc.mode, view: { kind: "overview" }, panel: true });
      else go({ mode: loc.mode, view: part.flow === null ? { kind: "loose" } : { kind: "flow", index: part.flow } });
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
      // a function of the flow being walked is a stop of it; in a part it is a stop of the part's flow
      const flow =
        v0.kind === "flow" ? v0.index : lens.parts ? (partsOf(data, lens.agent)?.list.find((p) => p.mods.includes(mod) && p.fns.some((x) => x.mod === mod && x.name === fn))?.flow ?? null) : null;
      const stop = flow === null ? undefined : stopsOf(data, flow, loc.mode).find((w) => w.step.m === mod && w.step.fn === fn)?.stop;
      go({ mode: loc.mode, view: stop ? { kind: "flow", index: flow!, stop } : index >= 0 ? { kind: "fn", id: mod, index } : { kind: "mod", id: mod } });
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
      if (id !== NONE && !out.has(id)) out.set(id, { n, side });
    }
    return out;
  }, [data, drawn, loc]);
  // hops the agent claims: dotted lines from the step above, since there is no call to draw
  const claims = useMemo(() => {
    const out = new Map<string, [string, string]>();
    if (loc.view.kind !== "flow") return [];
    const f = data.flows![loc.view.index];
    for (const side of loc.mode === "before" ? (["before"] as const) : loc.mode === "now" ? (["now"] as const) : (["now", "before"] as const)) {
      f[side].forEach((s, i, list) => {
        let j = i - 1;
        while (j >= 0 && list[j].d !== s.d - 1) j--;
        if (!s.claimed || !s.m || j < 0 || !list[j].m) return;
        const [a, b] = [rep(data, drawn, list[j].m!, list[j].fn), rep(data, drawn, s.m, s.fn)];
        if (a !== b && isFn(a) && isFn(b)) out.set(`${a}>${b}`, [a, b]);
      });
    }
    return [...out.values()];
  }, [data, drawn, loc]);
  const arrow = useMemo(() => (loc.view.kind === "link" ? (arrows(data, drawn, loc.mode).find((a) => a.id === (loc.view as { id: string }).id) ?? null) : null), [data, drawn, loc]);

  // your answers, drawn on the boxes and arrows they are about
  const verdicts = useMemo(() => {
    const out = new Map<string, Verdict>();
    for (const i of answers?.items ?? []) {
      const v = answers!.get(i.key)?.verdict;
      if (v && i.box) out.set(i.box, v);
    }
    // an answer to a call or a step shows on the function it is in, unless the function has its own
    for (const i of answers?.items ?? []) {
      const v = answers!.get(i.key)?.verdict;
      if (!v || v === "accept" || (i.what !== "call" && i.what !== "step") || i.view.kind !== "fn") continue;
      const box = fnId(i.view.id, data.mods[i.view.id].fns[i.view.index].name);
      if (!out.has(box)) out.set(box, v);
    }
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [answers?.items, answers?.all, data]);
  const arrowVerdicts = useMemo(() => {
    const out = new Map<string, Verdict>();
    if (!answers) return out;
    const file = (id: string) => data.mods[id]?.file;
    for (const a of arrows(data, drawn, loc.mode)) {
      const each = a.calls.filter((c) => c.planned).map((c) => answers.get(c.fa ? callKey(data, c.a, c.fa, c.b, c.fb) : `l:${file(c.a)}>${file(c.b)}`)?.verdict);
      const worst = GLYPH_ORDER.find((v) => each.includes(v));
      if (worst) out.set(a.id, worst);
    }
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, drawn, loc.mode, answers?.all]);
  // on a plan the dots say what the agent added or changed since the answers were last sent
  const fresh = useMemo(() => {
    if (!answers) return marks(data, trail);
    const out = new Map<string, Mark>();
    for (const i of answers.items) {
      const how = answers.round.fresh[i.key];
      if (!how) continue;
      const box = i.box ?? (i.view.kind === "fn" ? fnId(i.view.id, data.mods[i.view.id].fns[i.view.index].name) : undefined);
      if (box && out.get(box) !== "new") out.set(box, i.box ? how : "changed");
    }
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, trail, answers?.items, answers?.round]);

  const v = loc.view;
  const here = fnOfView(data, v);
  const picked =
    v.kind === "pkg"
      ? pkgId(v.group)
      : v.kind === "mod"
        ? v.id
        : v.kind === "cls"
          ? clsId(v.id, v.name)
          : here
            ? fnId(here.id, data.mods[here.id].fns[here.index].name)
            : v.kind === "link"
              ? v.id
              : null;
  // Arrows between the functions of one module are drawn for the picked function and the steps of a flow only.
  const inside = useMemo(() => {
    const out = new Set<string>();
    const fn = here ? data.mods[here.id].fns[here.index].name : null;
    const steps = new Set(flowSteps(data, v, loc.mode).map(([s]) => `${s.m}\0${s.fn}`));
    for (const a of arrows(data, drawn, loc.mode))
      if (
        a.inner &&
        (a.id === picked || a.calls.some((c) => (here && ((c.a === here.id && c.fa === fn) || (c.b === here.id && c.fb === fn))) || (steps.has(`${c.a}\0${c.fa}`) && steps.has(`${c.b}\0${c.fb}`))))
      )
        out.add(a.id);
    return out;
  }, [data, drawn, v, here, loc.mode, picked]);
  // what to keep in sight when the lit boxes do not fit: the picked box, or the first step of a flow
  const first = flowSteps(data, v, loc.mode).find(([s]) => s.m)?.[0];
  const primary = v.kind === "flow" && !here ? (first ? rep(data, drawn, first.m!, first.fn) : null) : picked;
  // the stops either side of the one being walked come into view with it
  const near = useMemo(() => {
    if (v.kind !== "flow" || !v.stop) return [];
    const list = stopsOf(data, v.index, loc.mode);
    const at = list.findIndex((w) => w.stop.side === v.stop!.side && w.stop.n === v.stop!.n);
    // and the functions the picked one calls, since those are where the flow goes
    const calls = picked ? arrows(data, drawn, loc.mode).flatMap((a) => (a.s === picked && a.t !== picked ? [a.t] : [])) : [];
    return [...new Set([...list.slice(Math.max(at - 1, 0), at + 2).flatMap((w) => (w.step.m ? [rep(data, drawn, w.step.m, w.step.fn)] : [])), ...calls])].filter((id) => id !== NONE);
  }, [data, drawn, v, loc.mode, picked]);
  // the box Next goes to, which says "next" on the map
  const nextStep = useMemo(() => {
    const to = (v.kind === "flow" && v.stop) || v.kind === "fn" ? tourStep(data, lens.agent, v, loc.mode, 1) : null;
    const step = to?.kind === "flow" && to.stop ? data.flows![to.index][to.stop.side][to.stop.n - 1] : null;
    const at = step?.m ? { mod: step.m, fn: step.fn } : to?.kind === "fn" ? { mod: to.id, fn: data.mods[to.id].fns[to.index].name } : null;
    const box = at ? rep(data, drawn, at.mod, at.fn) : NONE;
    return box === NONE ? null : box;
  }, [data, drawn, v, loc.mode, lens.agent]);
  const short = (s: string) => s.slice(0, 7);
  const q = v.kind === "search" ? v.q : "";
  // The map has the whole width until something is clicked; details then open beside it.
  const side = v.kind !== "overview" || !!loc.panel;
  const modes = data.plan && data.built ? [...PLAN_MODES, ["built", "Plan against built"] as [Mode, string]] : plan ? PLAN_MODES : MODES;
  const vars = useMemo(() => hasVars(data), [data]);
  const hasRefs = useMemo(() => !!data.reader?.refs || Object.values(data.edges).some((e) => e.refs?.length), [data]);
  const empty = !!data.notice && !Object.keys(data.mods).length;

  return (
    <div className="app">
      <button
        className="skip"
        onClick={() => {
          // the box at the top left of the map, where reading starts: not the first in the page's own order
          const boxes = [...document.querySelectorAll<HTMLElement>(".react-flow__node:not(.parent)")].map((el) => ({ el, r: el.getBoundingClientRect() }));
          boxes.sort((p, q) => Math.round(p.r.top / 40) - Math.round(q.r.top / 40) || p.r.left - q.r.left);
          boxes[0]?.el.focus();
        }}
      >
        Skip to the map
      </button>
      <header className={data.plan ? "planning" : undefined}>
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
              <span className="kind">{data.built ? "Plan against built" : `Plan · round ${data.plan!.round?.n ?? 1}`}</span>
              <span className="title" title={data.plan!.title}>
                {data.plan!.title}
              </span>
              <span className="mut" title={data.built ? undefined : `The plan is drawn on the code of commit ${short(data.bsha)}`}>
                {data.built ? `${short(data.bsha)} → ${short(data.hsha)}` : short(data.bsha)}
              </span>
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
        {link && <LiveLine data={data} link={link} answers={answers} />}
        <div className="tools">
          {plan ? (
            // a plan's header also holds the answers and the send buttons, so the rarely changed choice folds into one control
            <label className="show">
              <span>Show</span>
              <select aria-label="What the map shows" value={loc.mode} onChange={(e) => go({ ...loc, mode: e.target.value as Mode })}>
                {modes.map(([m, label]) => (
                  <option key={m} value={m}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <div className="seg" role="group" aria-label="Which side to show">
              {modes.map(([m, label]) => (
                <button key={m} aria-pressed={loc.mode === m} onClick={() => go({ ...loc, mode: m })}>
                  {label}
                </button>
              ))}
            </div>
          )}
          <label className="find">
            <Search size={15} aria-hidden="true" />
            <input
              ref={search}
              type="search"
              placeholder={data.plan ? "Find" : vars ? "Find a function or variable" : "Find a module or function"}
              aria-label={vars ? "Find a module, function or variable" : "Find a module or function"}
              value={q}
              onChange={(e) => go({ mode: loc.mode, view: e.target.value ? { kind: "search", q: e.target.value } : { kind: "overview" } })}
              onKeyDown={(e) => {
                // Enter opens the first thing found, as a click on it would
                if (e.key !== "Enter" || loc.view.kind !== "search") return;
                const first = document.querySelector<HTMLElement>("aside button.row");
                if (!first) return;
                e.preventDefault();
                search.current?.blur();
                first.click();
              }}
            />
            <kbd>/</kbd>
          </label>
          {answers ? (
            <>
              <button
                className={`pill${answers.asked + answers.accepted ? " has" : ""}`}
                onClick={() => go({ mode: loc.mode, view: { kind: "answers" }, panel: true })}
                title="Everything you have answered, in one list"
              >
                <ListChecks size={14} aria-hidden="true" /> Your answers{answers.asked + answers.accepted ? ` · ${answers.asked + answers.accepted}` : ""}
              </button>
              <SendBar plan={answers} short />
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
      {data.notice && !empty && !plan && (
        <p className="claim" role="note">
          {data.notice}
        </p>
      )}
      <main>
        <section className="map" aria-label="Map of the change">
          {empty && (
            <div className="notice" role="status">
              {data.watch?.live ? "No source file has changed yet. This page draws the change as soon as one does." : data.notice}
            </div>
          )}
          <div className="map-area">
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
                  near={near}
                  nextStep={nextStep}
                  claims={claims}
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
              {canParts && (
                <div className="seg lens" role="group" aria-label="How the change is drawn">
                  <button aria-pressed={lens.parts} onClick={() => pickLens("parts")} title="One box for each group of changed functions that belong together">
                    <LayoutGrid size={14} aria-hidden="true" /> By part
                  </button>
                  <button aria-pressed={!lens.parts} onClick={() => pickLens("folders")} title="Packages, then modules, then functions, as they are in the code">
                    <FolderTree size={14} aria-hidden="true" /> By folder
                  </button>
                </div>
              )}
              {hasAgent && (
                <button
                  className={`pill${agentOn ? " on" : ""}`}
                  aria-pressed={agentOn}
                  onClick={() => {
                    setAgentOn(!agentOn);
                    go({ mode: loc.mode, view: { kind: "overview" }, panel: true });
                  }}
                  title={
                    planParts
                      ? "The parts are the plan's. Hide them to see the parts the script works out from the code."
                      : "The agent's flows are its own account of the change. They are not checked. Hide them to see only what the script worked out."
                  }
                >
                  <Bot size={14} aria-hidden="true" /> {planParts ? "Plan's parts" : "Agent's flows"} {agentOn ? "shown" : "hidden"}
                </button>
              )}
              {!side && (
                <button className="pill" onClick={() => go({ mode: loc.mode, view: { kind: "overview" }, panel: true })}>
                  <PanelRightOpen size={14} aria-hidden="true" /> Summary
                </button>
              )}
              {(v.kind !== "overview" || !sameSet(pinned, defaultPins(data))) && (
                <button className="pill" onClick={whole}>
                  <Maximize2 size={14} aria-hidden="true" /> Whole picture
                </button>
              )}
              {lay && !(lay.of === data && sameSet(lay.open, open)) && (
                <span className="picking" role="status">
                  Drawing the map…
                </span>
              )}
              {lay && lay.plain.size > 0 && (
                <span className="map-note" title="The other arrows of a box are drawn when you point at it or click it">
                  {lay.plain.size.toLocaleString()} more {lay.plain.size === 1 ? "arrow" : "arrows"}: point at a box or click it
                </span>
              )}
            </div>
          </div>
          <Legend
            plan={plan}
            mode={loc.mode}
            live={!!source.watch?.live}
            refs={hasRefs}
            vars={vars}
            byPart={lens.parts && (partsOf(data, lens.agent)?.list.length ?? 0) > 1}
            round={answers && Object.keys(answers.round.fresh).length ? answers.round.n : 0}
            asking={asking}
          />
        </section>
        {side && <Grip width={panelW} set={(w, keep) => (keep ? (drag(null), keepWidth(w)) : drag(w))} />}
        {side && (
          <aside
            aria-label="Details"
            className={v.kind === "fn" || v.kind === "flow" || v.kind === "loose" ? (plan && !data.built ? "wide planned" : "wide") : ""}
            style={panelW ? { width: panelW, maxWidth: "80vw" } : undefined}
          >
            <div className="panel-bar">
              <button className="icon close" onClick={() => go({ mode: loc.mode, view: { kind: "overview" } })} aria-label="Close this panel" title="Close (Esc)">
                <X size={17} aria-hidden="true" />
              </button>
            </div>
            <Panel data={data} view={v} mode={loc.mode} seen={seen} arrow={arrow} flags={flags} plan={answers} marks={fresh} lens={lens} go={(view) => go({ mode: loc.mode, view, panel: true })} />
          </aside>
        )}
      </main>
      {help && <KeyHelp onClose={() => setHelp(false)} answering={asking} />}
    </div>
  );
}
