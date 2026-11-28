import { useState } from "react";

type Line = { kind: "same" | "add" | "del"; text: string; a: number | null; b: number | null };

/** Line diff by longest common subsequence. Functions are short, so the simple table is fine. */
export function diffLines(before: string, now: string): Line[] {
  const a = before.split("\n");
  const b = now.split("\n");
  const n = a.length;
  const m = b.length;
  const t: Uint32Array[] = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
  for (let i = n - 1; i >= 0; i--)
    for (let j = m - 1; j >= 0; j--) t[i][j] = a[i] === b[j] ? t[i + 1][j + 1] + 1 : Math.max(t[i + 1][j], t[i][j + 1]);
  const out: Line[] = [];
  let i = 0;
  let j = 0;
  while (i < n || j < m) {
    if (i < n && j < m && a[i] === b[j]) out.push({ kind: "same", text: a[i], a: ++i, b: ++j });
    else if (i < n && (j >= m || t[i + 1][j] >= t[i][j + 1])) out.push({ kind: "del", text: a[i], a: ++i, b: null });
    else out.push({ kind: "add", text: b[j], a: null, b: ++j });
  }
  return out;
}

const KEEP = 3;

/** Unchanged runs longer than a few lines fold into one row that opens on click. */
function fold(lines: Line[]): (Line | { fold: Line[] })[] {
  const near = lines.map((_, i) => lines.slice(Math.max(0, i - KEEP), i + KEEP + 1).some((l) => l.kind !== "same"));
  const out: (Line | { fold: Line[] })[] = [];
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

function Rows({ lines, first }: { lines: Line[]; first: number }) {
  return (
    <>
      {lines.map((l, i) => (
        <div key={i} className={`dl dl-${l.kind}`}>
          <span className="ln-no">{l.a !== null ? l.a + first - 1 : ""}</span>
          <span className="ln-no">{l.b !== null ? l.b + first - 1 : ""}</span>
          <span className="ln-sign">{l.kind === "add" ? "+" : l.kind === "del" ? "−" : " "}</span>
          <span className="ln-text">{l.text || " "}</span>
        </div>
      ))}
    </>
  );
}

function Folded({ lines }: { lines: Line[] }) {
  const [open, setOpen] = useState(false);
  if (open) return <Rows lines={lines} first={1} />;
  return (
    <button className="dl dl-fold" onClick={() => setOpen(true)}>
      Show {lines.length} lines that did not change
    </button>
  );
}

export function Diff({ before, now }: { before: string; now: string }) {
  const lines = diffLines(before, now);
  const added = lines.filter((l) => l.kind === "add").length;
  const removed = lines.filter((l) => l.kind === "del").length;
  return (
    <>
      <p className="mut diff-count">
        <span className="c-add">+{added}</span> <span className="c-del">−{removed}</span> lines
      </p>
      <div className="diff" role="group" aria-label="Code before and now">
        {fold(lines).map((x, i) => ("fold" in x ? <Folded key={i} lines={x.fold} /> : <Rows key={i} lines={[x]} first={1} />))}
      </div>
    </>
  );
}

export function Code({ text, kind }: { text: string; kind: "same" | "add" | "del" }) {
  return (
    <div className="diff">
      {text.split("\n").map((t, i) => (
        <div key={i} className={`dl dl-${kind}`}>
          <span className="ln-no">{i + 1}</span>
          <span className="ln-text">{t || " "}</span>
        </div>
      ))}
    </div>
  );
}
