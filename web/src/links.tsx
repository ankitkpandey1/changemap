import { createContext, Fragment, useContext, type ReactNode } from "react";

/** A call in the code that can be followed: where it goes, and its place in the flow being walked. */
export interface CallLink {
  title: string;
  /** step number in the flow, when the called function is a step of it */
  step?: number;
  /** the call that leads to the next step */
  next?: boolean;
  run: () => void;
}

/** The calls of the function on show, by the name they are written with in the code. */
export const CallLinks = createContext<Map<string, CallLink> | null>(null);

const WORD = /[A-Za-z_][A-Za-z0-9_]*(?=\s*\()/g;

/** The text of one line of code, with each call to a function of the map as a link. Only names the data lists are linked. */
export function Linked({ text }: { text: string }): ReactNode {
  const links = useContext(CallLinks);
  if (!links || !links.size) return text;
  const out: ReactNode[] = [];
  let at = 0;
  for (const m of text.matchAll(WORD)) {
    const link = links.get(m[0]);
    if (!link) continue;
    const i = m.index!;
    out.push(text.slice(at, i));
    out.push(
      <Fragment key={i}>
        <button type="button" className={`call-link${link.next ? " call-next" : ""}`} title={link.title} onClick={link.run}>
          {m[0]}
        </button>
        {link.step !== undefined && (
          // the name is the button a keyboard reaches; the tag beside it looks pressable, so a click on it goes to the same step
          <span className={`call-step${link.next ? " call-next" : ""}`} onClick={link.run}>
            {link.next ? `→ step ${link.step}` : `step ${link.step}`}
          </span>
        )}
      </Fragment>,
    );
    at = i + m[0].length;
  }
  if (!out.length) return text;
  out.push(text.slice(at));
  return <>{out}</>;
}

/** The last part of a callee's name, as the code writes the call: `Delta.links` is called as `links(`. */
export const written = (name: string) => name.split(/::|\./).pop()!;

const kept = new Map<string, number[]>();

/** Before following a call: where the panel and the code were scrolled to, so Back comes to the same line. */
export function rememberPlace() {
  kept.set(location.hash, [document.querySelector("aside")?.scrollTop ?? 0, document.querySelector("aside .diff")?.scrollTop ?? 0]);
}

/** On arriving back at a view that was left by a call, scroll to where it was. */
export function restorePlace() {
  const at = kept.get(location.hash);
  if (!at) return;
  // the code scrolls itself to its first change when it is drawn; this goes after it
  setTimeout(() => {
    const aside = document.querySelector("aside");
    if (aside) aside.scrollTop = at[0];
    const diff = document.querySelector("aside .diff");
    if (diff) diff.scrollTop = at[1];
  }, 120);
}
