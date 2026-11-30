import { useEffect, useRef, useState, type ReactNode } from "react";
import { BookOpen } from "lucide-react";
import { Large } from "./Diff";
import { FnCode, callLinks } from "./FnPanel";
import { n as count, type Props } from "./common";
import { CallLinks } from "./links";
import { stopsOf } from "./nav";
import { changeWord, type Data, type Stop, type View } from "./types";

/** Draws its children only once it is near the screen, so a part of 50 functions opens at once. */
function Lazy({ height, children }: { height: number; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    const el = box.current;
    if (!el || seen) return;
    const watch = new IntersectionObserver(
      (hits) => {
        if (hits.some((h) => h.isIntersecting)) {
          setSeen(true);
          watch.disconnect();
        }
      },
      { rootMargin: "900px 0px" },
    );
    watch.observe(el);
    return () => watch.disconnect();
  }, [seen]);
  return (
    <div ref={box} style={seen ? undefined : { minHeight: height }}>
      {seen ? children : <p className="mut small">Drawn when you scroll to it.</p>}
    </div>
  );
}

type Entry = { n: number; side: "before" | "now" } | { fold: { n: number; fn: string; mod: string }[] };

/** Every function of a flow or part, in run order, one under the other: its code, with the calls linked to the function below. */
export function ReadAll({ data, flow, mode, go, onClose }: { data: Data; flow: number; mode: Props["mode"]; go: Props["go"]; onClose: (at: Stop | null) => void }) {
  const f = data.flows![flow];
  const side: "before" | "now" = f.now.length && mode !== "before" ? "now" : "before";
  const steps = f[side];
  const box = useRef<HTMLDivElement>(null);
  const stops = stopsOf(data, flow, mode);
  const edited = new Set(stops.filter((w) => w.stop.side === side).map((w) => w.stop.n));
  const list: Entry[] = [];
  steps.forEach((s, i) => {
    if (!s.m) return;
    if (edited.has(i + 1)) return void list.push({ n: i + 1, side });
    const last = list[list.length - 1];
    if (last && "fold" in last) last.fold.push({ n: i + 1, fn: s.fn, mod: data.mods[s.m].name });
    else list.push({ fold: [{ n: i + 1, fn: s.fn, mod: data.mods[s.m].name }] });
  });
  const place = (n: number) => document.getElementById(`read-${n}`);
  // the step being read: the first one whose end is below the top of the view
  const current = (): Stop | null => {
    const top = box.current?.getBoundingClientRect().top ?? 0;
    for (const e of list) {
      if ("fold" in e) continue;
      const el = place(e.n);
      if (el && el.getBoundingClientRect().bottom > top + 60) return { side, n: e.n };
    }
    return null;
  };
  return (
    <Large onClose={() => onClose(current())}>
      <h2 className="read-title">Reading in run order · {count(edited.size, "step")} with edits</h2>
      <p className="mut small">Each function is under the one that calls it. A call that is underlined goes to the function below it. Esc closes and the map goes to the step you were reading.</p>
      <div className="read-all" ref={box}>
        {list.map((e, k) => {
          if ("fold" in e)
            return (
              <details key={k} className="read-fold">
                <summary>{count(e.fold.length, "step")} not edited</summary>
                <ul className="missed">
                  {e.fold.map((x) => (
                    <li key={x.n}>
                      <span className="mut small">Step {x.n}</span> <code>{x.fn}</code> <span className="mut small">{x.mod}</span>
                    </li>
                  ))}
                </ul>
              </details>
            );
          const s = steps[e.n - 1];
          const mod = data.mods[s.m!];
          const index = mod.fns.findIndex((x) => x.name === s.fn);
          const fn = mod.fns[index];
          const links = callLinks(data, s.m!, s.fn, { index: flow, stop: { side, n: e.n } }, mode, (v: View, m: string, name: string) => {
            const to = steps.findIndex((x, i) => x.m === m && x.fn === name && edited.has(i + 1));
            const el = to >= 0 ? place(to + 1) : null;
            if (el) el.scrollIntoView({ block: "start", behavior: "smooth" });
            else {
              onClose(null);
              go(v);
            }
          });
          return (
            <section key={k} id={`read-${e.n}`} className="read-step">
              <h3>
                <span className="read-no">{e.n}</span> <code>{s.fn}</code> <span className="mut small">in {mod.name}</span>{" "}
                <span className={`tag t-${fn.docs_only ? "other" : fn.kind}`}>{changeWord(fn)}</span>
              </h3>
              <Lazy height={fn.lines ? Math.min(700, 120 + (fn.lines[0] + fn.lines[1]) * 20) : 240}>
                <CallLinks.Provider value={links}>
                  <FnCode m={mod} f={fn} mode={mode} />
                </CallLinks.Provider>
              </Lazy>
            </section>
          );
        })}
      </div>
    </Large>
  );
}

/** The button that opens the reading view, and takes the map to the step that was being read when it closes. */
export function ReadButton({ data, flow, mode, go, what = "part" }: { data: Data; flow: number; mode: Props["mode"]; go: Props["go"]; what?: "part" | "flow" }) {
  const [open, setOpen] = useState(false);
  if (!stopsOf(data, flow, mode).length) return null;
  return (
    <>
      <button className="btn" onClick={() => setOpen(true)} title={`All the code of this ${what}, one function under the other, in run order`}>
        <BookOpen size={14} aria-hidden="true" /> Read this {what} top to bottom
      </button>
      {open && (
        <ReadAll
          data={data}
          flow={flow}
          mode={mode}
          go={go}
          onClose={(at) => {
            setOpen(false);
            if (at) go({ kind: "flow", index: flow, stop: at });
          }}
        />
      )}
    </>
  );
}
