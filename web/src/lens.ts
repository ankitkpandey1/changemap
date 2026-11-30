/**
 * The map can show the change by part or by folder. The choice is kept in the set of open boxes,
 * under these two names, so everything that draws from that set gets it without another argument.
 */
export const BY_PART = "lens:parts";
/** Present when the agent's flows are left out of the parts. */
export const NO_AGENT = "lens:no-agent";
/**
 * Present while a part is open and the page shows one side only. The outline of the part is then made of that
 * side's steps alone, so Before has no holes where the new steps stand in What changed.
 */
export const ONLY_BEFORE = "lens:before";
export const ONLY_NOW = "lens:now";
export const sideOf = (open: Set<string>): "before" | "now" | "change" => (open.has(ONLY_BEFORE) ? "before" : open.has(ONLY_NOW) ? "now" : "change");
/** The box of the changed functions that are in no part. */
export const LOOSE = "part:loose";
/** What a function that no box stands for is called by the lookups that draw boxes. */
export const NONE = "~";

export const partBox = (flow: number) => `part:${flow}`;
export const isPartBox = (id: string) => id.startsWith("part:");

/** How the page is told to draw: by part or by folder, with or without the agent's flows. */
export interface Lens {
  parts: boolean;
  agent: boolean;
}
export const lensIds = (l: Lens) => [...(l.parts ? [BY_PART] : []), ...(l.agent ? [] : [NO_AGENT])];
