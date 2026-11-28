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
}

export interface Mod {
  name: string;
  leaf: string;
  group: string | null;
  file: string | null;
  status: Status;
  fns: Fn[];
  consts: [string, string][];
}

export interface Link {
  a: string;
  b: string;
  when: "before" | "now" | "both";
  first: boolean;
  before: [string, string][];
  now: [string, string][];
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
}

export type RouteKey = "gone" | "added" | "touched";

export type View =
  | { kind: "overview" }
  | { kind: "mod"; id: string }
  | { kind: "fn"; id: string; index: number }
  | { kind: "link"; id: string }
  | { kind: "routes"; key: RouteKey }
  | { kind: "flow"; key: RouteKey; index: number }
  | { kind: "first" }
  | { kind: "names" }
  | { kind: "search"; q: string };

export const WORD: Record<Status | FnKind, string> = {
  new: "new",
  gone: "deleted",
  changed: "changed",
  other: "not edited",
  sig: "signature changed",
  body: "code inside changed",
};

export const ROUTE_LIST: Record<RouteKey, { title: string; field: "gone_routes" | "new_routes" | "touched_routes" }> = {
  gone: { title: "API routes removed", field: "gone_routes" },
  added: { title: "API routes added", field: "new_routes" },
  touched: { title: "Routes that call changed code directly", field: "touched_routes" },
};

export function counts(m: Mod) {
  const c = { added: 0, removed: 0, changed: 0 };
  for (const f of m.fns) {
    if (f.kind === "new") c.added++;
    else if (f.kind === "gone") c.removed++;
    else c.changed++;
  }
  return c;
}
