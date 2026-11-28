import { useEffect, useMemo, useRef, useState } from "react";

type Kind = "same" | "add" | "del";
/** a and b are real line numbers in the old and the new text; `mark` is the part of the line that differs from its partner */
type Line = { kind: Kind; text: string; a: number | null; b: number | null; mark?: [number, number] };

/** Above this many table cells the middle of a diff is shown as removed, then added, instead of matched. */
const TABLE_LIMIT = 25_000_000;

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
  if ((n + 1) * (m + 1) > TABLE_LIMIT) {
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
  markWords(out);
  return out;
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
      o.mark = [s, o.text.length - t];
      w.mark = [s, w.text.length - t];
    }
    i = e;
  }
}

const KEEP = 3;

type Item = Line | { fold: Line[] };

/** Unchanged runs longer than a few lines fold into one row that opens on click. */
function fold(lines: Line[]): Item[] {
  const near = new Array<boolean>(lines.length).fill(false);
  lines.forEach((l, i) => {
    if (l.kind === "same") return;
    for (let k = Math.max(0, i - KEEP); k <= Math.min(lines.length - 1, i + KEEP); k++) near[k] = true;
  });
  const out: Item[] = [];
  for (let i = 0; i < lines.length; i++) {
    if (near[i]) {
      out.push(lines[i]);
      continue;
    }
    const run: Line[] = [];
    while (i < lines.length && !near[i]) run.push(lines[i++]);
    i--;
    if (run.length > 2) out.push({ fold: run });
    else out.push(...run);
  }
  return out;
}

function Text({ l }: { l: Line }) {
  if (!l.mark || l.mark[0] === l.mark[1]) return <span className="ln-text">{l.text || " "}</span>;
  const [s, e] = l.mark;
  return (
    <span className="ln-text">
      {l.text.slice(0, s)}
      <mark>{l.text.slice(s, e)}</mark>
      {l.text.slice(e)}
    </span>
  );
}

function Rows({ lines, first }: { lines: Line[]; first?: Line | null }) {
  return (
    <>
      {lines.map((l, i) => (
        <div key={i} className={`dl dl-${l.kind}`} data-first={l === first || undefined}>
          <span className="ln-no">{l.a ?? ""}</span>
          <span className="ln-no">{l.b ?? ""}</span>
          <span className="ln-sign">{l.kind === "add" ? "+" : l.kind === "del" ? "−" : " "}</span>
          <Text l={l} />
        </div>
      ))}
    </>
  );
}

function Folded({ lines }: { lines: Line[] }) {
  const [open, setOpen] = useState(false);
  if (open) return <Rows lines={lines} />;
  return (
    <button className="dl dl-fold" onClick={() => setOpen(true)}>
      Show {lines.length} lines that did not change
    </button>
  );
}

interface DiffProps {
  before: string;
  now: string;
  /** the real line number of the first line of each text */
  startBefore?: number;
  startNow?: number;
  /** scroll to the first changed line at or after these line numbers (old side, new side) */
  scrollA?: number | null;
  scrollB?: number | null;
}

export function Diff({ before, now, startBefore = 1, startNow = 1, scrollA = null, scrollB = null }: DiffProps) {
  const lines = useMemo(() => diffLines(before, now, startBefore, startNow), [before, now, startBefore, startNow]);
  const items = useMemo(() => fold(lines), [lines]);
  const first = useMemo(() => {
    if (scrollA === null && scrollB === null) return null;
    return lines.find((l) => l.kind !== "same" && (l.b !== null ? scrollB !== null && l.b >= scrollB : scrollA !== null && l.a! >= scrollA)) ?? null;
  }, [lines, scrollA, scrollB]);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    box.current?.querySelector("[data-first]")?.scrollIntoView({ block: "center" });
  }, [first]);
  const added = lines.filter((l) => l.kind === "add").length;
  const removed = lines.filter((l) => l.kind === "del").length;
  return (
    <>
      <p className="mut diff-count">
        <span className="c-add">+{added}</span> <span className="c-del">−{removed}</span> lines
      </p>
      <div className="diff" role="group" aria-label="Code before and now" ref={box}>
        {items.map((x, i) => ("fold" in x ? <Folded key={i} lines={x.fold} /> : <Rows key={i} lines={[x]} first={first} />))}
      </div>
    </>
  );
}

export function Code({ text, kind, start = 1 }: { text: string; kind: Kind; start?: number }) {
  return (
    <div className="diff">
      {text.split("\n").map((t, i) => (
        <div key={i} className={`dl dl-${kind}`}>
          <span className="ln-no">{start + i}</span>
          <span className="ln-text">{t || " "}</span>
        </div>
      ))}
    </div>
  );
}

/** The real first line of a function's text: the text may start with decorators above the `def` line. */
export function startLine(file: string | null | undefined, src: string | null | undefined, defLine: number | null): number {
  if (!src) return defLine ?? 1;
  const lines = src.split("\n");
  const guess =
    defLine === null
      ? null
      : defLine -
        Math.max(
          lines.findIndex((l) => !l.trimStart().startsWith("@")),
          0,
        );
  if (!file) return guess ?? 1;
  const own = file.split("\n");
  if (guess !== null && own[guess - 1] === lines[0]) return guess;
  const at = file.indexOf(src);
  return at >= 0 ? file.slice(0, at).split("\n").length : (guess ?? 1);
}
