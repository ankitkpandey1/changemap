import { Linked } from "./links";
import { createContext, Fragment, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Maximize2, WrapText, X } from "lucide-react";
import { useStored } from "./flags";
import { highlight, type Highlight, type Span } from "./syntax";

/**
 * `from` is a run of removed lines that reappears elsewhere, `to` is where it reappears. `dent` is a line that
 * stands where it stood and only starts further in or out (a block put under a new `try:` or `if`): it is shown
 * once, as it is now, where a removed and an added copy would hide the lines that are really new.
 */
type Kind = "same" | "add" | "del" | "from" | "to" | "dent";
/** a and b are real line numbers in the old and the new text; `mark` is the part of the line that differs from its partner */
type Line = {
  kind: Kind;
  text: string;
  a: number | null;
  b: number | null;
  mark?: [number, number];
  move?: { n: number; at: number };
  /** on a `dent` line: the line as it was */
  was?: string;
  /** on the first `dent` line of a block: how many lines the block has */
  dent?: number;
};

/** Above this many table cells the middle of a diff is shown as removed, then added, instead of matched. */
const TABLE_LIMIT = 25_000_000;
/** A removed run this long, found again elsewhere, is a move. */
const MOVE_AT = 3;

/** Line diff. The common start and end are trimmed first, so only the part that differs needs the table. */
export function diffLines(before: string, now: string, startA = 1, startB = 1): Line[] {
  const a = before.split("\n");
  const b = now.split("\n");
  let head = 0;
  while (head < a.length && head < b.length && a[head] === b[head]) head++;
  let tail = 0;
  while (tail < a.length - head && tail < b.length - head && a[a.length - 1 - tail] === b[b.length - 1 - tail]) tail++;
  const out: Line[] = [];
  for (let i = 0; i < head; i++) out.push({ kind: "same", text: a[i], a: startA + i, b: startB + i });
  const x = a.slice(head, a.length - tail);
  const y = b.slice(head, b.length - tail);
  const del = (i: number) => out.push({ kind: "del", text: x[i], a: startA + head + i, b: null });
  const add = (j: number) => out.push({ kind: "add", text: y[j], a: null, b: startB + head + j });
  const n = x.length;
  const m = y.length;
  const matched = (n + 1) * (m + 1) <= TABLE_LIMIT;
  if (!matched) {
    for (let i = 0; i < n; i++) del(i);
    for (let j = 0; j < m; j++) add(j);
  } else {
    const t: Uint32Array[] = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
    for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) t[i][j] = x[i] === y[j] ? t[i + 1][j + 1] + 1 : Math.max(t[i + 1][j], t[i][j + 1]);
    let i = 0;
    let j = 0;
    while (i < n || j < m) {
      if (i < n && j < m && x[i] === y[j]) {
        out.push({ kind: "same", text: x[i], a: startA + head + i, b: startB + head + j });
        i++;
        j++;
      } else if (i < n && (j >= m || t[i + 1][j] >= t[i][j + 1])) del(i++);
      else add(j++);
    }
  }
  for (let k = 0; k < tail; k++) out.push({ kind: "same", text: a[a.length - tail + k], a: startA + a.length - tail + k, b: startB + b.length - tail + k });
  // when the table was too big, every line of the middle is removed and added: a "move" would be every line
  if (matched) markDents(out);
  if (matched) markMoves(out);
  markWords(out);
  return out;
}

/** Above this many cells a removed and an added run are not searched for lines that only moved in or out. */
const DENT_LIMIT = 4_000_000;

/**
 * Removed lines followed at once by added lines: the lines that are in both, in the same order, and differ only in
 * how far in they start become one `dent` line each. What is left removed or added is what really changed.
 */
function markDents(lines: Line[]) {
  for (let i = 0; i < lines.length; i++) {
    if (lines[i].kind !== "del") continue;
    let d = i;
    while (d < lines.length && lines[d].kind === "del") d++;
    let e = d;
    while (e < lines.length && lines[e].kind === "add") e++;
    const [gone, came] = [lines.slice(i, d), lines.slice(d, e)];
    const [n, m] = [gone.length, came.length];
    if (!m || (n + 1) * (m + 1) > DENT_LIMIT) {
      i = e - 1;
      continue;
    }
    const alike = (p: number, q: number) => key(gone[p]) !== "" && key(gone[p]) === key(came[q]);
    const t: Uint32Array[] = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
    for (let p = n - 1; p >= 0; p--) for (let q = m - 1; q >= 0; q--) t[p][q] = alike(p, q) ? t[p + 1][q + 1] + 1 : Math.max(t[p + 1][q], t[p][q + 1]);
    const pairs: [number, number][] = [];
    for (let p = 0, q = 0; p < n && q < m;) {
      if (alike(p, q)) pairs.push([p++, q++]);
      else if (t[p + 1][q] >= t[p][q + 1]) p++;
      else q++;
    }
    // a lone bracket that matches is no sign of a block that moved in: one real line has to
    if (!pairs.some(([p]) => key(gone[p]).length > 2)) {
      i = e - 1;
      continue;
    }
    const out: Line[] = [];
    let [p0, q0] = [0, 0];
    for (const [p, q] of pairs) {
      out.push(...gone.slice(p0, p), ...came.slice(q0, q), { kind: "dent", text: came[q].text, was: gone[p].text, a: gone[p].a, b: came[q].b });
      [p0, q0] = [p + 1, q + 1];
    }
    out.push(...gone.slice(p0), ...came.slice(q0));
    for (let k = 0; k < out.length; k++) {
      if (out[k].kind !== "dent" || out[k - 1]?.kind === "dent") continue;
      let end = k;
      while (out[end]?.kind === "dent") end++;
      out[k].dent = end - k;
    }
    lines.splice(i, e - i, ...out);
    i += out.length - 1;
  }
}

const key = (l: Line) => l.text.trim();

/**
 * A removed run of three or more lines that is added again somewhere else, with something unchanged
 * between the two places, is a move. A run that is added right where it was removed is only re-indented
 * or edited, so it stays removed and added.
 */
function markMoves(lines: Line[]) {
  const added = new Map<string, number[]>();
  const sames = [0];
  lines.forEach((l, i) => {
    sames.push(sames[i] + (l.kind === "same" ? 1 : 0));
    if (l.kind === "add") added.set(key(l), [...(added.get(key(l)) ?? []), i]);
  });
  const apart = (p: number, q: number) => sames[Math.max(p, q)] - sames[Math.min(p, q) + 1] > 0;
  for (let i = 0; i < lines.length; i++) {
    if (lines[i].kind !== "del") continue;
    let end = i;
    while (end < lines.length && lines[end].kind === "del") end++;
    for (let p = i; p < end;) {
      let best = { len: 0, at: -1 };
      for (const q of added.get(key(lines[p])) ?? []) {
        let len = 0;
        while (p + len < end && lines[q + len]?.kind === "add" && key(lines[p + len]) === key(lines[q + len])) len++;
        if (len > best.len && apart(p + len - 1, q)) best = { len, at: q };
      }
      const real = lines.slice(p, p + best.len).filter((l) => key(l).length > 2).length;
      if (best.len >= MOVE_AT && real >= 2) {
        for (let k = 0; k < best.len; k++) {
          const [from, to] = [lines[p + k], lines[best.at + k]];
          from.kind = "from";
          to.kind = "to";
          // only the first line of a block says where it went
          if (k === 0)
            [from.move, to.move] = [
              { n: best.len, at: to.b! },
              { n: best.len, at: from.a! },
            ];
        }
        p += best.len;
      } else p++;
    }
    i = end - 1;
  }
}

const WORD_CHAR = /\w/;
/** A mark never cuts a word in two: it grows to the start and the end of the words it touches. */
function wholeWords(text: string, s: number, e: number): [number, number] {
  const inWord = (k: number) => k > 0 && k < text.length && WORD_CHAR.test(text[k - 1]) && WORD_CHAR.test(text[k]);
  while (inWord(s)) s--;
  while (e > s && inWord(e)) e++;
  return [s, e];
}

/** A removed run followed by an added run: pair the lines in order and mark what sits between the shared start and end. */
function markWords(lines: Line[]) {
  for (let i = 0; i < lines.length;) {
    if (lines[i].kind !== "del") {
      i++;
      continue;
    }
    let d = i;
    while (d < lines.length && lines[d].kind === "del") d++;
    let e = d;
    while (e < lines.length && lines[e].kind === "add") e++;
    for (let k = 0; k < Math.min(d - i, e - d); k++) {
      const o = lines[i + k];
      const w = lines[d + k];
      let s = 0;
      while (s < o.text.length && s < w.text.length && o.text[s] === w.text[s]) s++;
      let t = 0;
      while (t < o.text.length - s && t < w.text.length - s && o.text[o.text.length - 1 - t] === w.text[w.text.length - 1 - t]) t++;
      // two lines that share almost nothing are different lines, not an edit; a mark would only add noise
      if (s + t < Math.min(o.text.length, w.text.length) / 3) continue;
      o.mark = wholeWords(o.text, s, o.text.length - t);
      w.mark = wholeWords(w.text, s, w.text.length - t);
    }
    i = e;
  }
}

/** Lines that bring in names from elsewhere, in the languages the page reads. */
const IMPORT = /^\s*(import\b|from\s+\S+\s+import\b|use\s|#\s*(include|import)\b|using\s|export\s.*\sfrom\b|(const|let|var)\s.*=\s*require\()/;

/** Languages whose meaning does not depend on how far a line is indented. Anything else counts as indentation-significant. */
const FREE_INDENT = /\.(js|jsx|mjs|cjs|ts|tsx|mts|cts|java|rs|c|h|cc|cpp|cxx|hpp|hh|hxx|cs|go|kt|swift|scala|php)$/i;
/** Quotes, comment marks and line joins: a line holding one may have spaces that matter, so it is never folded. */
const LITERAL = /["'`#\\]|\/\/|\/\*|\*\/|<!--|-->|^\s*\*/;
/** A text with a multi-line string or comment may hide quoted spaces on lines that show no quote. */
const BLOCK = /"""|'''|`|\/\*|<!--/;

/** One line with its spacing reduced to what can matter: a single space only between two word characters. */
const squash = (t: string) =>
  t
    .trim()
    .replace(/\s+/g, " ")
    .replace(/(?<!\w) | (?!\w)/g, "");
const indent = (t: string) => /^\s*/.exec(t)![0];

/** True only when the removed and added lines differ in nothing but spacing that cannot change what the code does. */
function onlySpacing(gone: Line[], came: Line[], free: boolean, blocks: boolean): boolean {
  if (blocks) return false;
  const [g, c] = [gone, came].map((ls) => ls.filter((l) => l.text.trim()));
  if (g.length !== c.length) return false;
  return g.every((l, i) => {
    const o = c[i];
    if (LITERAL.test(l.text) || LITERAL.test(o.text)) return false;
    if (!free && indent(l.text) !== indent(o.text)) return false;
    return squash(l.text) === squash(o.text);
  });
}

/** Why a run of changed lines may be folded into one line, or null when it must be read. */
function trivial(run: Line[], free: boolean, blocks: boolean): string | null {
  const [gone, came] = [
    run.filter((l) => l.kind === "del" || l.kind === "dent").map((l) => (l.kind === "dent" ? { ...l, text: l.was ?? l.text } : l)),
    run.filter((l) => l.kind === "add" || l.kind === "dent"),
  ];
  if (onlySpacing(gone, came, free, blocks)) return "in spacing";
  if (run.some((l) => l.text.trim()) && run.every((l) => !l.text.trim() || IMPORT.test(l.text))) return "in imports";
  return null;
}

const KEEP = 3;

type Item = { lines: Line[] } | { fold: Line[] } | { quiet: Line[]; why: string };

/** Unchanged runs fold into one row, and so do changed runs that are only spacing or only imports. Each opens on click. */
function items(lines: Line[], free: boolean, blocks: boolean): Item[] {
  const near = new Array<boolean>(lines.length).fill(false);
  lines.forEach((l, i) => {
    if (l.kind === "same") return;
    for (let k = Math.max(0, i - KEEP); k <= Math.min(lines.length - 1, i + KEEP); k++) near[k] = true;
  });
  const out: Item[] = [];
  // lines that are shown as they are join the one before, so side by side can pair them
  const show = (ls: Line[]) => {
    const prev = out[out.length - 1];
    if (prev && "lines" in prev) prev.lines.push(...ls);
    else out.push({ lines: [...ls] });
  };
  for (let i = 0; i < lines.length; i++) {
    const kind = lines[i].kind;
    const changed = (k: Kind) => k === "add" || k === "del" || k === "dent";
    if (changed(kind)) {
      let j = i;
      while (j < lines.length && changed(lines[j].kind)) j++;
      const run = lines.slice(i, j);
      const why = trivial(run, free, blocks);
      if (why) out.push({ quiet: run, why });
      else show(run);
      i = j - 1;
    } else if (kind !== "same" || near[i]) show([lines[i]]);
    else {
      const run: Line[] = [];
      while (i < lines.length && lines[i].kind === "same" && !near[i]) run.push(lines[i++]);
      i--;
      if (run.length > 2) out.push({ fold: run });
      else show(run);
    }
  }
  return out;
}

const SIGN: Record<Kind, string> = { add: "+", del: "−", same: " ", from: "»", to: "»", dent: "⇥" };

/** The colour of each side's text, and the real number of its first line. */
interface Tokens {
  a: Highlight | null;
  b: Highlight | null;
  startA: number;
  startB: number;
}
const Coloured = createContext<Tokens | null>(null);

/** How far in a line starts, in characters: a tab goes to the next multiple of 8. */
function indentOf(text: string): number {
  let n = 0;
  for (const c of text) {
    if (c === " ") n++;
    else if (c === "\t") n += 8 - (n % 8);
    else break;
  }
  return n;
}

/** One line cut at every edge of a colour range and of the changed-word mark. */
function pieces(text: string, mark: [number, number] | undefined, spans: readonly Span[]) {
  // a function's name is joined with the bracket after it, so the link on a call still finds `name(`
  const ranges = spans.map(([s, e, c]) => [s, c === "fn" && text[e] === "(" ? e + 1 : e, c] as const);
  const cuts = new Set([0, text.length]);
  if (mark) [mark[0], mark[1]].forEach((k) => cuts.add(k));
  for (const [s, e] of ranges) [s, e].forEach((k) => cuts.add(k));
  const at = [...cuts].filter((k) => k >= 0 && k <= text.length).sort((x, y) => x - y);
  const out: { text: string; cls?: string; mark: boolean }[] = [];
  let r = 0;
  for (let k = 0; k + 1 < at.length; k++) {
    const [s, e] = [at[k], at[k + 1]];
    while (r < ranges.length && ranges[r][1] <= s) r++;
    const cls = r < ranges.length && ranges[r][0] <= s ? ranges[r][2] : undefined;
    out.push({ text: text.slice(s, e), cls, mark: !!mark && s >= mark[0] && e <= mark[1] });
  }
  return out;
}

/** The text of one line of code: colour ranges, the changed-word mark and the links on calls, all in one pass. */
function Source({ text, mark, spans }: { text: string; mark?: [number, number]; spans?: readonly Span[] }) {
  const style = { "--ind": indentOf(text) } as React.CSSProperties;
  const m = mark && mark[0] !== mark[1] ? mark : undefined;
  if (!spans?.length && !m)
    return (
      <span className="ln-text" style={style}>
        <Linked text={text || " "} />
      </span>
    );
  const nodes: React.ReactNode[] = [];
  let run: React.ReactNode[] = [];
  const flush = (key: number) => {
    if (run.length) nodes.push(<mark key={key}>{run}</mark>);
    run = [];
  };
  pieces(text, m, spans ?? []).forEach((p, k) => {
    const inner = <Linked text={p.text} />;
    const node = p.cls ? (
      <span key={k} className={`sx sx-${p.cls}`}>
        {inner}
      </span>
    ) : (
      <Fragment key={k}>{inner}</Fragment>
    );
    if (p.mark) run.push(node);
    else {
      flush(-k - 1);
      nodes.push(node);
    }
  });
  flush(-1000000);
  return (
    <span className="ln-text" style={style}>
      {nodes}
    </span>
  );
}

function Text({ l, narrow, side }: { l: Line; narrow?: boolean; side: "a" | "b" }) {
  const tag = l.move ? (
    <span className="mv-tag">{l.kind === "from" ? `moved to line ${l.move.at}` : `moved from line ${l.move.at}`}</span>
  ) : l.dent && !narrow ? (
    <span className="mv-tag dent-tag">{l.dent === 1 ? "same line, only the indent changed" : `${l.dent} lines the same, only the indent changed`}</span>
  ) : null;
  const tokens = useContext(Coloured);
  const n = l[side];
  const spans = tokens && n !== null ? tokens[side]?.at(n - (side === "a" ? tokens.startA : tokens.startB), l.text) : undefined;
  return (
    <>
      <Source text={l.text} mark={l.mark} spans={spans} />
      {tag}
    </>
  );
}

function Row({ l, first }: { l: Line; first: boolean }) {
  return (
    <div className={`dl dl-${l.kind}`} data-first={first || undefined}>
      <span className="ln-no">{l.a ?? ""}</span>
      <span className="ln-no">{l.b ?? ""}</span>
      <span className="ln-sign">{SIGN[l.kind]}</span>
      <Text l={l} side={l.b !== null ? "b" : "a"} />
    </div>
  );
}

/** One side of a side-by-side row. */
function Half({ l, side, first }: { l: Line | null; side: "a" | "b"; first: boolean }) {
  if (!l) return <div className="dl dh dh-empty" />;
  return (
    <div className={`dl dh dl-${l.kind}`} data-first={first || undefined}>
      <span className="ln-no">{l[side] ?? ""}</span>
      <span className="ln-sign">{SIGN[l.kind]}</span>
      {/* half the width: the count above the code says how many lines only moved in or out */}
      <Text l={l} side={side} narrow />
    </div>
  );
}

function Quiet({ run, why, split, first }: { run: Line[]; why: string; split: boolean; first: Line | null }) {
  const [open, setOpen] = useState(false);
  const n = Math.max(run.filter((l) => l.kind !== "add").length, run.filter((l) => l.kind !== "del").length);
  if (!open)
    return (
      <button className="dl dl-fold" onClick={() => setOpen(true)} aria-expanded="false">
        {n} line{n === 1 ? "" : "s"} changed only {why}. Show them.
      </button>
    );
  return split ? <Pairs lines={run} first={first} /> : <Rows lines={run} first={first} />;
}

function Rows({ lines, first }: { lines: Line[]; first: Line | null }) {
  return (
    <>
      {lines.map((l, i) => (
        <Row key={i} l={l} first={l === first} />
      ))}
    </>
  );
}

/** Changed lines side by side: removed on the left, added on the right, in order; unchanged lines on both. */
function Pairs({ lines, first }: { lines: Line[]; first: Line | null }) {
  const rows: [Line | null, Line | null][] = [];
  let left: Line[] = [];
  let right: Line[] = [];
  const flush = () => {
    for (let i = 0; i < Math.max(left.length, right.length); i++) rows.push([left[i] ?? null, right[i] ?? null]);
    [left, right] = [[], []];
  };
  for (const l of lines) {
    if (l.kind === "same") {
      flush();
      rows.push([l, l]);
    } else if (l.kind === "dent") {
      // the line as it was on the left, as it is on the right
      flush();
      rows.push([{ ...l, text: l.was ?? l.text, dent: undefined }, l]);
    } else (l.kind === "del" || l.kind === "from" ? left : right).push(l);
  }
  flush();
  return (
    <>
      {rows.map(([l, r], i) => (
        <div key={i} className="dp">
          <Half l={l} side="a" first={l === first} />
          <Half l={r} side="b" first={r === first} />
        </div>
      ))}
    </>
  );
}

function Folded({ lines, split, first }: { lines: Line[]; split: boolean; first: Line | null }) {
  const [open, setOpen] = useState(false);
  if (open) return split ? <Pairs lines={lines} first={first} /> : <Rows lines={lines} first={first} />;
  return (
    <button className="dl dl-fold" onClick={() => setOpen(true)} aria-expanded="false">
      Show {lines.length} lines that did not change
    </button>
  );
}

type Style = "unified" | "split";
/** Side by side is the default only when each side has room for this many characters of code. */
const SIDE_CHARS = 80;
/** Pixels of one monospace character at the diff's font size, and of the line number and sign beside each side. */
const CHAR = 7.7;
const GUTTER = 72;
const ROOM = 2 * (SIDE_CHARS * CHAR + GUTTER);
/** The longest line the columns are made wide enough for; a longer one is cut short on screen. */
const MAX_COLS = 600;
/** Lines drawn at first; more are drawn on request. */
const DRAWN = 800;

interface DiffProps {
  before: string;
  now: string;
  /** the real line number of the first line of each text */
  startBefore?: number;
  startNow?: number;
  /** scroll to the first changed line at or after these line numbers (old side, new side) */
  scrollA?: number | null;
  scrollB?: number | null;
  /** the file's path, to tell whether indentation can change the meaning; unknown counts as it can */
  path?: string;
  /** the file's name, to colour the code by its language; the path is used when this is missing */
  file?: string;
  /** drawn in the full-width view; it has no button to open itself again */
  large?: boolean;
}

/** The diff drawn full width over the page, for real reading. Esc or the button closes it. */
export function Large({ onClose, children }: { onClose: () => void; children: React.ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const was = document.activeElement;
    box.current?.focus();
    return () => {
      if (was instanceof HTMLElement) was.focus();
    };
  }, []);
  return createPortal(
    <div className="scrim big-scrim" onClick={onClose}>
      <div
        ref={box}
        className="big-diff"
        role="dialog"
        aria-modal="true"
        aria-label="Code, large"
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            e.stopPropagation();
            onClose();
          } else if (e.key === "Tab") {
            // keep the focus inside the view
            const els = [...e.currentTarget.querySelectorAll<HTMLElement>("button, [tabindex='0']")];
            if (!els.length) return;
            const at = els.indexOf(document.activeElement as HTMLElement);
            const next = els[(at + (e.shiftKey ? -1 : 1) + els.length) % els.length];
            e.preventDefault();
            next.focus();
          }
        }}
      >
        <button className="icon big-close" onClick={onClose} aria-label="Close the large view" title="Close (Esc)">
          <X size={17} aria-hidden="true" />
        </button>
        {children}
      </div>
    </div>,
    document.body,
  );
}

export function Diff(props: DiffProps) {
  const { before, now, startBefore = 1, startNow = 1, scrollA = null, scrollB = null, large = false, path = "", file } = props;
  const lines = useMemo(() => diffLines(before, now, startBefore, startNow), [before, now, startBefore, startNow]);
  const free = FREE_INDENT.test(path);
  const tokens = useMemo<Tokens>(
    () => ({ a: highlight(before, file ?? path), b: highlight(now, file ?? path), startA: startBefore, startB: startNow }),
    [before, now, file, path, startBefore, startNow],
  );
  const blocks = BLOCK.test(before) || BLOCK.test(now);
  const list = useMemo(() => items(lines, free, blocks), [lines, free, blocks]);
  const first = useMemo(() => {
    if (scrollA === null && scrollB === null) return null;
    return lines.find((l) => l.kind !== "same" && (l.b !== null ? scrollB !== null && l.b >= scrollB : scrollA !== null && l.a! >= scrollA)) ?? null;
  }, [lines, scrollA, scrollB]);
  const box = useRef<HTMLDivElement>(null);
  const [chosen, choose] = useStored<Style | null>("changemap:diff", null);
  // a long line is wrapped, so the part of it that changed is never off the right edge
  const [wrap, setWrap] = useStored<boolean>("changemap:wrap", true);
  const [width, setWidth] = useState(0);
  const [big, setBig] = useState(false);
  useLayoutEffect(() => {
    const el = box.current?.parentElement;
    if (!el) return;
    const read = () => setWidth(el.clientWidth);
    read();
    const watch = new ResizeObserver(read);
    watch.observe(el);
    return () => watch.disconnect();
  }, []);
  const style: Style = chosen ?? (width >= ROOM ? "split" : "unified");
  const split = style === "split";
  const cols = useMemo(
    () =>
      Math.min(
        MAX_COLS,
        lines.reduce((m, l) => Math.max(m, l.text.length + (l.move ? 24 : 0)), 40),
      ),
    [lines],
  );
  useEffect(() => {
    box.current?.querySelector("[data-first]")?.scrollIntoView({ block: "center" });
  }, [first, style]);
  const count = (k: Kind) => lines.filter((l) => l.kind === k).length;
  const moved = count("from");
  const dented = count("dent");
  // A huge change is drawn a part at a time: thousands of rows make the page slow to open and to scroll.
  const [budget, more] = useState(DRAWN);
  const [shown, left] = useMemo(() => {
    const of = (x: Item) => ("lines" in x ? x.lines : "fold" in x ? x.fold : x.quiet);
    let used = 0;
    let at = 0;
    while (at < list.length && used < budget) used += of(list[at++]).length;
    // the first changed line is what the reader came for: draw up to it
    const target = first ? list.findIndex((x) => of(x).includes(first)) : -1;
    at = Math.max(at, target + 1);
    return [list.slice(0, at), list.slice(at).reduce((n, x) => n + of(x).length, 0)] as const;
  }, [list, budget, first]);
  return (
    <Coloured.Provider value={tokens}>
      <div className="diff-bar">
        <p className="mut diff-count">
          <span className="c-add">+{count("add") + dented}</span> <span className="c-del">−{count("del") + dented}</span> lines{moved > 0 && <span className="c-mv"> · {moved} moved</span>}
          {dented > 0 && <span className="c-mv"> · {dented} only moved in or out</span>}
        </p>
        <div className="seg small-seg" role="group" aria-label="How to show the code">
          {(["unified", "split"] as const).map((s) => (
            <button key={s} aria-pressed={style === s} onClick={() => choose(s)}>
              {s === "unified" ? "One column" : "Side by side"}
            </button>
          ))}
        </div>
        <button className="btn small-btn" aria-pressed={wrap} onClick={() => setWrap(!wrap)} title={wrap ? "Long lines are wrapped. Press to keep each line on one row." : "Wrap long lines"}>
          <WrapText size={13} aria-hidden="true" /> Wrap
        </button>
        {!large && (
          <button className="btn small-btn" onClick={() => setBig(true)}>
            <Maximize2 size={13} aria-hidden="true" /> Open large
          </button>
        )}
      </div>
      <div
        className={`diff${split ? " diff-split" : ""}${wrap ? " diff-wrap" : ""}`}
        role="group"
        aria-label="Code before and now"
        ref={box}
        tabIndex={0}
        style={{ "--cols": cols } as React.CSSProperties}
      >
        {shown.map((x, i) =>
          "fold" in x ? (
            <Folded key={i} lines={x.fold} split={split} first={first} />
          ) : "quiet" in x ? (
            <Quiet key={i} run={x.quiet} why={x.why} split={split} first={first} />
          ) : split ? (
            <Pairs key={i} lines={x.lines} first={first} />
          ) : (
            <Rows key={i} lines={x.lines} first={first} />
          ),
        )}
        {left > 0 && (
          <button className="dl dl-fold" onClick={() => more(budget + DRAWN * 2)}>
            Show more: {left.toLocaleString()} lines are not drawn yet
          </button>
        )}
      </div>
      {big && (
        <Large onClose={() => setBig(false)}>
          <Diff {...props} large />
        </Large>
      )}
    </Coloured.Provider>
  );
}

export function Code({ text, kind, start = 1, file }: { text: string; kind: "same" | "add" | "del"; start?: number; file?: string }) {
  const lines = useMemo(() => text.split("\n"), [text]);
  const colour = useMemo(() => highlight(text, file), [text, file]);
  const [limit, setLimit] = useState(DRAWN);
  const cols = useMemo(
    () =>
      Math.min(
        MAX_COLS,
        lines.reduce((m, l) => Math.max(m, l.length), 40),
      ),
    [lines],
  );
  // the same choice as in a diff: a long line is wrapped, so its end is never off the right edge
  const [wrap, setWrap] = useStored<boolean>("changemap:wrap", true);
  const long = cols > 80;
  return (
    <div className={`diff${wrap ? " diff-wrap" : ""}`} tabIndex={0} role="group" aria-label="Code" style={{ "--cols": cols } as React.CSSProperties}>
      {long && (
        <div className="diff-bar code-bar">
          <button className="btn small-btn" aria-pressed={wrap} onClick={() => setWrap(!wrap)} title={wrap ? "Long lines are wrapped. Press to keep each line on one row." : "Wrap long lines"}>
            <WrapText size={13} aria-hidden="true" /> Wrap
          </button>
        </div>
      )}
      {lines.slice(0, limit).map((t, i) => (
        <div key={i} className={`dl dl-${kind}`}>
          <span className="ln-no">{start + i}</span>
          <Source text={t} spans={colour?.at(i, t)} />
        </div>
      ))}
      {lines.length > limit && (
        <button className="dl dl-fold" onClick={() => setLimit(limit + DRAWN * 2)}>
          Show more: {(lines.length - limit).toLocaleString()} lines are not drawn yet
        </button>
      )}
    </div>
  );
}
