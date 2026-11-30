/**
 * A small tokenizer for colouring code in the diff. It reads one whole text once (state such as an open
 * triple-quoted string or block comment carries from line to line) and keeps the coloured ranges of each line.
 * It only colours; it never decides anything about the code.
 */

export type Cls = "kw" | "str" | "num" | "com" | "fn";
/** start, end (exclusive) and kind of one coloured range inside a line */
export type Span = readonly [number, number, Cls];

export interface Highlight {
  /** the ranges of line `i` (0-based); undefined when `text` is not the line the tokenizer read there */
  at(i: number, text: string): readonly Span[] | undefined;
}

/** A longer text is shown plain: colouring it would only make the page slow to open. */
export const MAX_CHARS = 400_000;

interface Lang {
  py?: boolean;
  kw: Set<string>;
  defs: Set<string>;
  /** the mark that starts a comment to the end of the line */
  line: string;
  block: boolean;
  /** quote characters that start a string */
  quotes: string;
  /** a quote written three times starts a string that may run over lines */
  tri: boolean;
  backtick?: boolean;
  /** a single quote is a one-character literal when it closes at once (Rust lifetimes, C chars) */
  charLit?: boolean;
  /** quote characters whose strings may run over lines */
  multi: string;
  /** a slash after an operator starts a regular expression */
  regex?: boolean;
  /** `#include` and friends */
  prep?: boolean;
}

const words = (s: string) => new Set(s.split(/\s+/).filter(Boolean));

const PY = words(
  "False None True and as assert async await break class continue def del elif else except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield",
);
const JS = words(
  "abstract as async await break case catch class const continue debugger declare default delete do else enum export extends false finally for function if implements import in instanceof interface keyof let namespace new null of private protected public readonly return satisfies static super switch this throw true try typeof undefined var void while with yield",
);
const JAVA = words(
  "abstract assert boolean break byte case catch char class const continue default do double else enum extends false final finally float for goto if implements import instanceof int interface long native new null package private protected public return short static strictfp super switch synchronized this throw throws transient true try var void volatile while",
);
const RUST = words(
  "as async await break const continue crate dyn else enum extern false fn for if impl in let loop match mod move mut pub ref return self Self static struct super trait true type unsafe use where while",
);
const C = words(
  "NULL auto bool break case catch char class const constexpr continue default delete do double else enum extern false float for goto if inline int long namespace new nullptr operator private protected public register return short signed sizeof static struct switch template this throw true try typedef typename union unsigned using virtual void volatile while",
);
const ALL = new Set([...JS, ...JAVA, ...RUST, ...C]);

const base = { line: "//", block: true, tri: false, multi: "" };
const PYTHON: Lang = { py: true, kw: PY, defs: words("def class"), line: "#", block: false, quotes: "\"'", tri: true, multi: "" };
const JSLANG: Lang = { ...base, kw: JS, defs: words("function class interface enum"), quotes: "\"'", backtick: true, multi: "`", regex: true };
const JAVALANG: Lang = { ...base, kw: JAVA, defs: words("class interface enum"), quotes: "\"'", tri: true, charLit: true };
const RUSTLANG: Lang = { ...base, kw: RUST, defs: words("fn struct enum trait"), quotes: "\"'", charLit: true, multi: '"' };
const CLANG: Lang = { ...base, kw: C, defs: words("class struct enum union"), quotes: "\"'", charLit: true, prep: true };
const GENERIC: Lang = { ...base, kw: ALL, defs: words("function class interface enum fn struct trait"), quotes: "\"'", backtick: true, multi: "`" };

const BY_EXT: Record<string, Lang> = {
  py: PYTHON,
  pyi: PYTHON,
  ts: JSLANG,
  tsx: JSLANG,
  js: JSLANG,
  jsx: JSLANG,
  mjs: JSLANG,
  cjs: JSLANG,
  mts: JSLANG,
  cts: JSLANG,
  java: JAVALANG,
  rs: RUSTLANG,
  c: CLANG,
  cc: CLANG,
  cpp: CLANG,
  cxx: CLANG,
  h: CLANG,
  hpp: CLANG,
  hh: CLANG,
  hxx: CLANG,
};

const PY_LINE = /^\s*(def |class \w+|elif |import \w+|from [\w.]+ import|try:|except\b|(if|for|while|with) .*:\s*(#.*)?$)/;
const C_LINE = /[;{}]\s*$|=>/;

/** The language of a file by its extension. With no file name at all, a guess from the text: Python-like or C-like, or none. */
function langFor(file: string | undefined, text: string): Lang | null {
  if (file) return BY_EXT[/\.([A-Za-z0-9]+)$/.exec(file)?.[1].toLowerCase() ?? ""] ?? null;
  let py = 0;
  let c = 0;
  for (const l of text.slice(0, 20_000).split("\n")) {
    if (PY_LINE.test(l)) py++;
    else if (C_LINE.test(l)) c++;
  }
  return py === 0 && c === 0 ? null : py > c ? PYTHON : GENERIC;
}

type State = null | { k: "block" } | { k: "str"; q: string; tri: boolean; f: boolean };

const PREFIX = /[rRbBuUfF]{1,2}(?=["'])/y;
const WORD = /[A-Za-z_$][\w$]*/y;
const NUM = /0[xX][\da-fA-F_]+[uUlL]*|0[bB][01_]+[uUlL]*|(?:\d[\d_]*)?\.?\d[\d_]*(?:[eE][+-]?\d+)?[A-Za-z]*/y;
const CHAR = /'(?:\\(?:[0-7]{1,3}|x[\da-fA-F]{2}|u\{[\da-fA-F]+\}|u[\da-fA-F]{4}|.)|[^'\\])'/y;
const PREP = /^\s*(#\s*[a-z]+)/;
const INCLUDE = /\s*(<[^>]*>)/y;
const REGEX_AFTER = "(,=:[!&|?{};+-*%<>~^";

function scanLine(line: string, box: { st: State }, L: Lang): Span[] {
  const out: Span[] = [];
  const n = line.length;
  let i = 0;
  const push = (s: number, e: number, c: Cls) => {
    if (e > s) out.push([s, Math.min(e, n), c]);
  };
  // from `from` on, the rest of a string that began at `start`; text inside the {braces} of an f-string is left plain
  const str = (start: number, from: number, q: string, tri: boolean, f: boolean): number => {
    let k = from;
    let seg = start;
    while (k < n) {
      const c = line[k];
      if (c === "\\") {
        k += 2;
        continue;
      }
      if (f && c === "{") {
        if (line[k + 1] === "{") {
          k += 2;
          continue;
        }
        push(seg, k, "str");
        let d = 1;
        let j = k + 1;
        while (j < n && d > 0) {
          if (line[j] === "{") d++;
          else if (line[j] === "}") d--;
          j++;
        }
        k = seg = j;
        continue;
      }
      if (tri ? line.startsWith(q + q + q, k) : c === q) {
        k += tri ? 3 : 1;
        push(seg, k, "str");
        box.st = null;
        return k;
      }
      k++;
    }
    push(seg, n, "str");
    box.st = tri || L.multi.includes(q) ? { k: "str", q, tri, f } : null;
    return n;
  };

  const was = box.st;
  if (was?.k === "block") {
    const e = line.indexOf("*/");
    if (e < 0) {
      push(0, n, "com");
      return out;
    }
    push(0, e + 2, "com");
    i = e + 2;
    box.st = null;
  } else if (was?.k === "str") {
    box.st = null;
    i = str(0, 0, was.q, was.tri, was.f);
  } else if (L.prep) {
    const m = PREP.exec(line);
    if (m) {
      const s = line.indexOf("#");
      i = s + m[1].length;
      push(s, i, "kw");
      if (/include/.test(m[1])) {
        INCLUDE.lastIndex = i;
        const inc = INCLUDE.exec(line);
        if (inc) {
          push(i + inc[0].length - inc[1].length, i + inc[0].length, "str");
          i += inc[0].length;
        }
      }
    }
  }

  let prev = "";
  let prevWord = "";
  let expectName = false;
  while (i < n) {
    const c = line[i];
    if (c === " " || c === "\t") {
      i++;
      continue;
    }
    const named = expectName;
    expectName = false;
    if (line.startsWith(L.line, i)) {
      push(i, n, "com");
      return out;
    }
    if (L.block && c === "/" && line[i + 1] === "*") {
      const e = line.indexOf("*/", i + 2);
      if (e < 0) {
        push(i, n, "com");
        box.st = { k: "block" };
        return out;
      }
      push(i, e + 2, "com");
      i = e + 2;
      continue;
    }
    // a string, with its prefix in Python
    let j = i;
    let f = false;
    if (L.py && /[rRbBuUfF]/.test(c)) {
      PREFIX.lastIndex = i;
      const m = PREFIX.exec(line);
      if (m) {
        f = /[fF]/.test(m[0]);
        j = i + m[0].length;
      }
    }
    const q = line[j];
    if ((L.quotes.includes(q) && q) || (L.backtick && q === "`")) {
      if (q === "'" && L.charLit) {
        CHAR.lastIndex = j;
        const m = CHAR.exec(line);
        if (m) {
          push(i, j + m[0].length, "str");
          i = j + m[0].length;
        } else i++;
        prev = "'";
        continue;
      }
      const tri = L.tri && line.startsWith(q + q + q, j);
      i = str(i, j + (tri ? 3 : 1), q, tri, f);
      prev = q;
      continue;
    }
    if (L.regex && c === "/" && (prev === "" || REGEX_AFTER.includes(prev) || prevWord === "return" || prevWord === "typeof")) {
      let k = i + 1;
      let cls = false;
      let closed = false;
      while (k < n) {
        const d = line[k];
        if (d === "\\") k++;
        else if (d === "[") cls = true;
        else if (d === "]") cls = false;
        else if (d === "/" && !cls) {
          closed = true;
          break;
        }
        k++;
      }
      if (closed) {
        k++;
        while (k < n && /[a-z]/.test(line[k])) k++;
        push(i, k, "str");
        i = k;
        prev = ")";
        prevWord = "";
        continue;
      }
    }
    if ((c >= "0" && c <= "9") || (c === "." && line[i + 1] >= "0" && line[i + 1] <= "9")) {
      NUM.lastIndex = i;
      const m = NUM.exec(line);
      if (m) {
        push(i, i + m[0].length, "num");
        i += m[0].length;
        prev = "0";
        prevWord = "";
        continue;
      }
    }
    WORD.lastIndex = i;
    const m = WORD.exec(line);
    if (m) {
      const w = m[0];
      const e = i + w.length;
      const member = line[i - 1] === ".";
      if (L.kw.has(w) && !member) {
        push(i, e, "kw");
        if (L.defs.has(w)) expectName = true;
      } else if (named) push(i, e, "fn");
      prev = "a";
      prevWord = w;
      i = e;
      continue;
    }
    prev = c;
    prevWord = "";
    i++;
  }
  return out;
}

/** The colour ranges of every line of `text`, or null when the file type is not one we colour or the text is too long. */
export function highlight(text: string, file?: string): Highlight | null {
  if (text.length > MAX_CHARS) return null;
  const L = langFor(file, text);
  if (!L) return null;
  const lines = text.split("\n");
  const box: { st: State } = { st: null };
  const spans = lines.map((l) => scanLine(l, box, L));
  return { at: (i, t) => (lines[i] === t ? spans[i] : undefined) };
}
