export type Status = "new" | "gone" | "changed" | "other";
export type FnKind = "new" | "gone" | "sig" | "body";
export type Mode = "before" | "now" | "change" | "built";
/** Plan against built: whether a planned item was found in the real code */
export type Built = "yes" | "no";

export interface Fn {
  name: string;
  kind: FnKind;
  route: string | null;
  main: boolean;
  /** the signature as the language writes it, such as "f(a: A): R" or "bool f(int a) const"; shown as given */
  before: string | null;
  now: string | null;
  bline: number | null;
  hline: number | null;
  cb: string[];
  ch: string[];
  /**
   * the function's code on each side. Data made by older versions has it here; newer data leaves it out
   * and the page cuts it from the module's whole file by the line numbers below.
   */
  src_before?: string | null;
  src_now?: string | null;
  /** first and last line of the function in the whole file of each side, 1 based; `bline` and `hline` are the fallback for the first */
  bstart?: number | null;
  bend?: number | null;
  hstart?: number | null;
  hend?: number | null;
  /** only docstrings or comments differ */
  docs_only?: boolean;
  /** calls in this function the script could not follow, as written in the code */
  missed?: string[];
  /** callees linked by method name only, in the same "module · function" form as `ch` */
  guessed?: string[];
  /** callees this function only names (stored in a table, passed as a callback), in the same "module · function" form; also in `ch`/`cb` */
  refs?: string[];
  /** plan only: the planned signature, such as "main(args)"; `name` alone when absent */
  sig?: string;
  /** plan against built: planned and found in the code ("yes"), planned and not found ("no") */
  built?: Built;
  /** plan against built: in the real change but not in the plan */
  unplanned?: boolean;
}

export interface Mod {
  name: string;
  leaf: string;
  group: string | null;
  file: string | null;
  status: Status;
  fns: Fn[];
  consts: [string, string][];
  /** the whole file on each side; null when the file is absent there */
  file_before?: string | null;
  file_now?: string | null;
  /** plan only: the plan makes a claim about this module */
  planned?: boolean;
  why?: string;
  /** plan only: build order, 1 first */
  step?: number;
  built?: Built;
  unplanned?: boolean;
}

export interface Link {
  a: string;
  b: string;
  when: "before" | "now" | "both";
  first: boolean;
  before: [string, string][];
  now: [string, string][];
  /** pairs, on either side, that were linked by method name only */
  guessed?: [string, string][];
  /** pairs, on either side, where the caller only names the callee and does not call it */
  refs?: [string, string][];
  /** plan only: "now" is a link to add, "before" one to remove, "both" one that exists today */
  planned?: boolean;
  built?: Built;
  unplanned?: boolean;
}

export interface Reach {
  nodes: string[];
  edges: string[];
}

/** label, handler, module id, what it reaches on each side */
export type Route = [string, string, string | null, { before: Reach; now: Reach }];

export interface PlanEntry {
  label: string;
  /** "route", "job", "command", ... */
  kind: string;
  status: "added" | "removed" | "changed";
  module_id: string | null;
  step: number | null;
  why: string;
  /** plan against built: found in the real code ("yes") or not ("no") */
  built?: Built;
  /** plan against built: a real entry point the plan never listed; `status` is "added" and `step` null */
  unplanned?: boolean;
}

export interface Plan {
  title: string;
  note: string;
  base_sha: string;
  steps: number[];
  entries: PlanEntry[];
}

/** `changemap --watch`: what the server says about the build this data came from */
export interface Watch {
  version: number;
  live: boolean;
  fresh?: { mods: string[]; fns: [string, string][]; at: string; files: string[] };
}

export interface Data {
  title?: string;
  mods: Record<string, Mod>;
  edges: Record<string, Link>;
  gone_routes: Route[];
  new_routes: Route[];
  touched_routes: Route[];
  repo: string;
  bsha: string;
  hsha: string;
  hidden: number;
  counts: { new: number; gone: number; changed: number };
  flows?: Flow[];
  /** how many calls were linked for certain, by method name only, or not at all */
  plan?: Plan;
  /** plan against built: the data also carries the real change */
  built?: boolean;
  /** shown instead of an empty map */
  notice?: string;
  /** source files the script could not read: a count, or each file with the reason */
  skipped?: Skipped;
  watch?: Watch;
  /** `languages` lists every language that was read, such as ["Python", "TypeScript"]; `language` is the older single name */
  reader?: {
    followed: number;
    guessed: number;
    missed: number;
    /** names that are only referred to, never called there */
    refs?: number;
    /** one plain sentence: which call sites the totals count */
    scope?: string;
    /** only when a very large repository was read in part: one sentence saying so */
    partial?: string;
    /** [source files read, source files in the repository], with `partial` */
    read?: [number, number];
    languages?: string[];
    language?: string;
  };
}

/** A source file that was not read, and why. Older data says `why`. */
export interface SkippedFile {
  path: string;
  reason?: string;
  why?: string;
}
export type Skipped = number | SkippedFile[] | { count: number; files?: SkippedFile[] };

export interface Step {
  /** module id on the map, or null when the module is not drawn */
  m: string | null;
  mod: string;
  fn: string;
  /** depth in the call tree: 0 is the entry point */
  d: number;
  /** same on both sides, changed, or only on this side */
  st: "same" | "changed" | "only";
  /** reached through a call linked by method name only */
  g?: boolean;
  /** reached through a reference: the step above only names it, and it runs later */
  r?: true;
}

export interface Flow {
  label: string;
  /** "route", "task", "event", "command", "main", ... */
  kind: string;
  state: "added" | "removed" | "moved" | "touched";
  before: Step[];
  now: Step[];
}

export type BuiltGroup = "built" | "missing" | "unplanned";

export type View =
  | { kind: "overview" }
  | { kind: "pkg"; group: string }
  | { kind: "mod"; id: string }
  | { kind: "cls"; id: string; name: string }
  | { kind: "fn"; id: string; index: number }
  | { kind: "link"; id: string }
  | { kind: "flows" }
  | { kind: "flags" }
  | { kind: "answers" }
  | { kind: "step"; n: number }
  | { kind: "entry"; label: string }
  | { kind: "group"; of: BuiltGroup }
  | { kind: "flow"; index: number }
  | { kind: "part"; index: number }
  | { kind: "search"; q: string };

export const WORD: Record<Status | FnKind, string> = {
  new: "new",
  gone: "deleted",
  changed: "changed",
  other: "not edited",
  sig: "signature changed",
  body: "code inside changed",
};
