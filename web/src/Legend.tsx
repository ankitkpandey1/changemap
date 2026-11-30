import { useState } from "react";
import { ChevronDown, ChevronUp } from "lucide-react";
import type { Mode } from "./types";

/** What the colours and lines mean, on one line that can be folded away. */
export function Legend({ plan, mode, live, refs, round = 0, asking = false }: { plan: boolean; mode: Mode; live: boolean; refs: boolean; round?: number; asking?: boolean }) {
  const [shut, setShut] = useState(() => {
    try {
      const saved = localStorage.getItem("changemap:legend");
      if (saved) return saved === "shut";
    } catch {
      /* no saved choice */
    }
    // on a narrow screen the key would cover the map: it starts folded and the reader opens it
    return typeof matchMedia === "function" && matchMedia("(max-width: 800px)").matches;
  });
  const flip = () => {
    setShut(!shut);
    try {
      localStorage.setItem("changemap:legend", shut ? "open" : "shut");
    } catch {
      /* the choice lasts for this visit only */
    }
  };
  const Chev = shut ? ChevronUp : ChevronDown;
  return (
    <div className="legend" role="group" aria-label="Key" tabIndex={0}>
      <button className="linkish" onClick={flip} aria-expanded={!shut} title={shut ? "Show the key" : "Hide the key"}>
        <Chev size={14} aria-hidden="true" /> Key
      </button>
      {!shut && mode === "built" && (
        <>
          <span>
            <i className="d-built" />
            built
          </span>
          <span>
            <i className="d-missing" />
            planned, not found
          </span>
          <span>
            <i className="d-extra" />
            built, never planned
          </span>
        </>
      )}
      {!shut && plan && mode !== "built" && (
        <>
          <span>
            <i className="d-new dashed-key" />
            to add
          </span>
          <span>
            <i className="d-gone dashed-key" />
            to delete
          </span>
          <span>
            <i className="d-changed dashed-key" />
            to change
          </span>
          <span>
            <i className="d-solid" />
            exists today
          </span>
          <span>
            <i className="ln l-now dashed-key" />
            call to add
          </span>
          <span>
            <i className="ln l-before dashed-key" />
            call to remove
          </span>
          <span className="mut" title="Dashed means planned by the agent. It is a claim, not computed from code.">
            {asking ? "dashed: planned, not code yet" : "dashed: what the plan said"}
          </span>
          {asking && <span className="mut">{"your answers: ✓ OK  ✕ not needed  ? question  + more detail"}</span>}
          {round > 0 && (
            <span>
              <i className="fresh-dot new" />
              new or changed in round {round}
            </span>
          )}
        </>
      )}
      {!shut && !plan && (
        <>
          <span>
            <i className="d-new" />
            new
          </span>
          <span>
            <i className="d-gone" />
            deleted
          </span>
          <span>
            <i className="d-changed" />
            changed
          </span>
          <span>
            <i className="d-other" />
            not edited
          </span>
          <span title="On a box: functions added (+), deleted (−) or changed (~)">
            <b>+ − ~</b>
            functions added, deleted, changed
          </span>
          <span>
            <i className="ln l-now" />
            new call
          </span>
          <span>
            <i className="ln l-before" />
            call removed
          </span>
          <span>
            <i className="ln l-guess" />
            matched by name only
          </span>
          {refs && (
            <span>
              <i className="ln l-ref" />
              refers to, does not call
            </span>
          )}
        </>
      )}
      {!shut && live && (
        <>
          <span>
            <i className="fresh-dot fresh" />
            just changed
          </span>
          <span>
            <i className="fresh-dot earlier" />
            changed earlier
          </span>
        </>
      )}
      {!shut && <span className="mut hint">Click a box to open it. Drag a box to move it. An arrow means calls.</span>}
      <a href="https://github.com/ankitkpandey1/changemap/issues/new?template=feedback.yml" target="_blank" rel="noreferrer">
        Feedback
      </a>
    </div>
  );
}
