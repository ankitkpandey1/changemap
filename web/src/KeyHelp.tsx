import { useEffect, useRef } from "react";
import { X } from "lucide-react";

const KEYS: [string, string][] = [
  ["/", "Find a module or function; Enter opens the first one found"],
  ["Tab, then Enter or Space", "Move between the boxes and arrows of the map, and open one"],
  ["Arrow keys", "From a box, move to the nearest box on that side"],
  ["j and k", "Next and previous changed function, while a function is open"],
  ["n and p", "Next and previous step of a flow, while a flow is open"],
  ["Esc", "Leave a box you are typing in; then back to the whole picture, then close the panel"],
  ["Alt + left or right arrow", "Back and Forward"],
  ["?", "Show this list"],
];

const ANSWER_KEYS: [string, string][] = [
  ["a", "OK: answer what is open"],
  ["x", "Not needed"],
  ["q", "Ask a question about it"],
  ["m", "More detail, on a part or a function"],
];

/** The keys the page answers to. Esc or the button closes it and puts the focus back where it was. */
export function KeyHelp({ onClose, answering = false }: { onClose: () => void; answering?: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const was = document.activeElement;
    box.current?.focus();
    return () => {
      if (was instanceof HTMLElement) was.focus();
    };
  }, []);
  return (
    <div className="scrim" onClick={onClose}>
      <div
        ref={box}
        className="keys"
        role="dialog"
        aria-modal="true"
        aria-labelledby="keys-title"
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
        onKeyDown={(e) => {
          if (e.key === "Escape" || e.key === "?") {
            e.stopPropagation();
            onClose();
          } else if (e.key === "Tab") {
            // the only thing to reach is the close button, so the focus stays in the box
            e.preventDefault();
            box.current?.querySelector("button")?.focus();
          }
        }}
      >
        <h2 id="keys-title">Keys</h2>
        <dl>
          {[...KEYS.slice(0, 3), ...(answering ? ANSWER_KEYS : []), ...KEYS.slice(3)].map(([k, what]) => (
            <div key={k}>
              <dt>
                <kbd>{k}</kbd>
              </dt>
              <dd>{what}</dd>
            </div>
          ))}
        </dl>
        <button className="icon keys-close" onClick={onClose} aria-label="Close the list of keys">
          <X size={17} aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}
