export type Status = "new" | "gone" | "changed" | "other";
export type FnKind = "new" | "gone" | "sig" | "body";
export type Mode = "before" | "now" | "change";

export interface Fn {
  name: string;
  kind: FnKind;
  route: string | null;
  main: boolean;
  before: string | null;
  now: string | null;
  bline: number | null;
  hline: number | null;
  cb: string[];
  ch: string[];
  /** the function's code on each side; absent in data made by older versions */
  src_before?: string | null;
  src_now?: string | null;
  /** only docstrings or comments differ */
  docs_only?: boolean;
  /** calls in this function the script could not follow, as written in the code */
  missed?: string[];
  /** callees linked by method name only, in the same "module · function" form as `ch` */
  guessed?: string[];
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
}

export interface Reach {
  nodes: string[];
  edges: string[];
}

/** label, handler, module id, what it reaches on each side */
export type Route = [string, string, string | null, { before: Reach; now: Reach }];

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
  reader?: { followed: number; guessed: number; missed: number };
}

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
}

export interface Flow {
  label: string;
  kind: "route" | "task" | "event";
  state: "added" | "removed" | "moved" | "touched";
  before: Step[];
  now: Step[];
}

export type View =
  | { kind: "overview" }
  | { kind: "pkg"; group: string }
  | { kind: "mod"; id: string }
  | { kind: "cls"; id: string; name: string }
  | { kind: "fn"; id: string; index: number }
  | { kind: "link"; id: string }
  | { kind: "flows" }
  | { kind: "flags" }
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
