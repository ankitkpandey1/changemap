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
  /** lines added and removed in this function, from the diff */
  lines?: [number, number];
  /** plan only: the planned signature, such as "main(args)"; `name` alone when absent */
  sig?: string;
  /** plan against built: planned and found in the code ("yes"), planned and not found ("no") */
  built?: Built;
  /** plan against built: in the real change but not in the plan */
  unplanned?: boolean;
  /** plan only: what the function does, in one line, as the plan says */
  does?: string;
  /** plan only: what it does, step by step, in plain words; a step can be a call to another function */
  steps?: PlanStep[];
  /** plan only: the functions the plan says it calls */
  calls?: PlanCall[];
  /** plan against built: new calls in the built function that the plan did not name, as "module · function" */
  extra?: string[];
  /** plan only: the name answers are kept under, and a digest of what the plan says here */
  key?: string;
  dig?: string;
  /**
   * a variable outside any function: a value of the module, or a field of a class. `before` and `now` are the
   * first line it is written on. It is listed like a function, so everything that can be done with one works.
   */
  var?: boolean;
  /** plan only, a variable: the line the plan says sets it, as written in the plan file */
  value?: string;
  /** a variable: the functions (and variables) that use it on each side, as "module · function"; a long list is cut */
  used_before?: string[];
  used_now?: string[];
  /** beside `used_before` and `used_now`, in the same order: the file, the line and the text of the first use */
  at_before?: [string, number, string][];
  at_now?: [string, number, string][];
  /** a variable: how many use it before and now, counted before the lists were cut */
  users?: [number, number];
  /** the changed variables this function (or variable) uses, on either side, as "module · variable"; also in `ch`/`cb` */
  uses?: string[];
}

/** One line of a planned function: plain words, a call, or both. */
export interface PlanStep {
  key: string;
  dig: string;
  text?: string;
  /** "path:function" as the plan wrote it, with the box it is drawn in */
  call?: string;
  m?: string;
  fn?: string;
}

/** A call the plan says a function makes. `when` is "both" when today's code already makes it. */
export interface PlanCall {
  to: string;
  m: string;
  fn: string;
  when: "now" | "both";
  key: string;
  dig: string;
  built?: Built;
}

export interface Mod {
  name: string;
  /** the full module name that ids of the form "module:Function" use; absent on boxes of untouched code */
  module?: string;
  leaf: string;
  group: string | null;
  file: string | null;
  status: Status;
  fns: Fn[];
  /** new named values, from a reader that does not list variables yet */
  consts?: [string, string][];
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
  key?: string;
  dig?: string;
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
  /** pairs, on either side, where a function uses a changed variable: the second name is the variable */
  uses?: [string, string][];
  /** plan only: "now" is a link to add, "before" one to remove, "both" one that exists today */
  planned?: boolean;
  built?: Built;
  unplanned?: boolean;
  /** plan against built: the calls the plan named for this link, and the ones of them not found in the code */
  said?: [string, string][];
  missing?: [string, string][];
  /** only when the plan names the link itself, so it can be answered */
  key?: string;
  dig?: string;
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
  key?: string;
  dig?: string;
}

/** The developer's answer to one thing of a plan. */
export type Verdict = "accept" | "reject" | "ask" | "more";
export interface Answer {
  verdict: Verdict;
  note?: string;
  /** with "reject" on a call: the function to call instead, as "path:function" */
  instead?: string;
}

/** Where the plan and its answers stand: which round, and what changed since the answers were last sent. */
export interface Round {
  n: number;
  state: "draft" | "sent" | "approved";
  /** the answers that still hold, by key */
  answers: Record<string, Answer>;
  /** answers to things the plan has changed or dropped since; they no longer count */
  earlier: Record<string, Answer & { name: string }>;
  /** new or changed since the answers were last sent, by key */
  fresh: Record<string, "new" | "changed">;
  /** what the plan dropped since then */
  gone: { key: string; what: string; name: string }[];
}

export interface Plan {
  title: string;
  note: string;
  base_sha: string;
  steps: number[];
  entries: PlanEntry[];
  round?: Round;
  /** a digest of everything the plan says */
  dig?: string;
  /** every function of the drawn files, planned or there today, as "path:function": what "call this instead" offers */
  names?: string[];
}

/** `changemap --watch`: what the server says about the build this data came from */
export interface Watch {
  version: number;
  live: boolean;
  fresh?: { mods: string[]; fns: [string, string][]; at: string; files: string[] };
  /** `changemap --plan FILE --watch`: the page can send the developer's answers, with this token */
  plan?: boolean;
  token?: string;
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
  /** changed functions on no flow, as "module:Function" */
  loose?: string[];
  /** with an agent's flows: changed functions that none of them names, as "module:Function" */
  unclaimed?: string[];
  /** problems with the agent's flows file, one sentence each */
  flow_notes?: string[];
  /** the author's own commit subjects, oldest first */
  commits?: Commit[];
  /** the description of the pull request, when known: the author's words */
  about?: string;
  /** changed files the map does not draw: tests, docs, configuration, dependencies, migrations, CI */
  other?: Other[];
  /** changed files not listed in `other` (older data: how many were cut) */
  other_more?: number;
  /** how many changed files there are in all, and per kind */
  other_total?: { files: number; kinds?: Record<string, number> };
  /** ids ("module:Function") a name search in the test files cannot answer for */
  tests_unknown?: string[];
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

export interface Commit {
  id: string;
  subject: string;
}

/** A changed file that is not code on the map. `names` are the functions of the map the file mentions. */
export interface Other {
  path: string;
  kind: string;
  lines?: [number, number];
  state?: string;
  names?: string[];
  /** older data: names left out of `names` for this file */
  names_more?: number;
}

export interface Step {
  /** "module:Function"; the same text `loose` and `unclaimed` use */
  id?: string;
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
  /** the agent says the step above calls this one; the script did not find the call */
  claimed?: true;
  /** a changed variable, which the step above uses; it is not called */
  v?: true;
}

/** What a flow that is a part of a plan also carries. */
export interface PlanPart {
  key?: string;
  dig?: string;
  /** made from the plan's build order because the plan names no parts */
  derived?: boolean;
  /** plan against built: this flow is a part of the plan */
  planned?: boolean;
}

export interface Flow extends PlanPart {
  label: string;
  /** a computed part's full name, "place: start and N more"; `label` is the short form */
  title?: string;
  /** a part of changed functions in one file or class that call no other changed function */
  together?: "module" | "class" | "variables";
  /** "route", "task", "event", "command", "main", ... */
  kind: string;
  state: "added" | "removed" | "moved" | "touched";
  before: Step[];
  now: Step[];
  /** written by an agent, not computed */
  by?: "agent";
  /** the agent's reason, one line */
  why?: string;
  /** the agent says it is mechanical and safe to skim */
  skim?: true;
  /** a computed flow that an agent's flow already covers */
  covered?: true;
  /** how many changed functions are on it */
  changed?: number;
  /** lines added and removed in them */
  lines?: [number, number];
  /** the modules it passes through, the most changed first */
  spans?: string[];
  /** how many unchanged callers reach into it */
  reached?: number;
  /** names the agent used that are not in the code */
  unknown?: string[];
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
  | { kind: "flow"; index: number; stop?: Stop }
  | { kind: "loose" }
  | { kind: "search"; q: string };

/** A step of a flow that is being walked: the side it is on and its number there, as the map shows it. */
export interface Stop {
  side: "before" | "now";
  n: number;
}

export const WORD: Record<Status | FnKind, string> = {
  new: "new",
  gone: "deleted",
  changed: "changed",
  other: "not edited",
  sig: "signature changed",
  body: "code inside changed",
};
/** The same for a variable, which has a value and no code inside. */
export const VAR_WORD: Record<FnKind, string> = { new: "new", gone: "deleted", sig: "value changed", body: "value changed" };
/** What a changed function or variable is called in a tag. */
export const changeWord = (f: { kind: FnKind; var?: boolean; docs_only?: boolean }, docs = "only comments changed") => (f.docs_only ? docs : f.var ? VAR_WORD[f.kind] : WORD[f.kind]);
