import { useEffect, useRef } from "react";
import { X } from "lucide-react";

const KEYS: [string, string][] = [
  ["/", "Find a module or function"],
  ["Tab, then Enter or Space", "Move between the boxes and arrows of the map, and open one"],
  ["j and k", "Next and previous changed function, while a function is open"],
  ["n and p", "Next and previous step of a flow, while a flow is open"],
  ["Esc", "Close this list, then the panel, then go back to the whole picture"],
  ["Alt + left or right arrow", "Back and Forward"],
  ["Ctrl + Z, Ctrl + Shift + Z", "Undo and redo an edit, on a plan"],
  ["?", "Show this list"],
];

/** The keys the page answers to. Esc or the button closes it and puts the focus back where it was. */
export function KeyHelp({ onClose }: { onClose: () => void }) {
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
          {KEYS.map(([k, what]) => (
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
