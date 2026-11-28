import type { Fn, Mod } from "./types";

export type Side = "before" | "now";

const text = (m: Mod, side: Side) => (side === "before" ? m.file_before : m.file_now);

/** Last file split into lines: a module with many functions asks for the same file again and again. */
let last: { file: string; lines: string[] } | null = null;
function linesOf(file: string): string[] {
  if (last?.file !== file) last = { file, lines: file.split("\n") };
  return last.lines;
}

/** First and last line of a function in the whole file of one side, 1 based; null when the data does not say. */
export function span(f: Fn, side: Side): [number, number] | null {
  if (side === "before" ? f.kind === "new" : f.kind === "gone") return null;
  const [start, end] = side === "before" ? [f.bstart ?? f.bline, f.bend] : [f.hstart ?? f.hline, f.hend];
  return start && end && end >= start ? [start, end] : null;
}

/**
 * A function's code on one side. Data made by older versions carries it in the function; newer data
 * leaves it out and it is cut from the module's whole file by the line numbers.
 */
export function fnSource(m: Mod, f: Fn, side: Side): string | null {
  const own = side === "before" ? f.src_before : f.src_now;
  if (own != null) return own;
  const file = text(m, side);
  const at = span(f, side);
  return file != null && at
    ? linesOf(file)
        .slice(at[0] - 1, at[1])
        .join("\n")
    : null;
}

/** The real first line of a function's text. The text may start with decorators or annotations above the signature line. */
export function startLine(m: Mod, f: Fn, side: Side): number {
  const own = side === "before" ? f.src_before : f.src_now;
  const at = span(f, side);
  if (own == null) return at?.[0] ?? 1;
  const def = side === "before" ? f.bline : f.hline;
  if (f.bstart != null && side === "before") return f.bstart;
  if (f.hstart != null && side === "now") return f.hstart;
  const lines = own.split("\n");
  const guess =
    def === null
      ? null
      : def -
        Math.max(
          lines.findIndex((l) => !l.trimStart().startsWith("@")),
          0,
        );
  const file = text(m, side);
  if (!file) return guess ?? 1;
  if (guess !== null && linesOf(file)[guess - 1] === lines[0]) return guess;
  const found = file.indexOf(own);
  return found >= 0 ? file.slice(0, found).split("\n").length : (guess ?? 1);
}
