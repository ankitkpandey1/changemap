import { useEffect, useState } from "react";
import { CircleAlert, Radio, WifiOff } from "lucide-react";
import type { Answers } from "./answers";
import type { Link } from "./watch";
import type { Data } from "./types";

function ago(s: number) {
  if (s < 60) return `${Math.max(s, 0)} s ago`;
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  return `${Math.floor(s / 3600)} h ago`;
}

/** "Live · updated 12 s ago · 3 files": the state of the connection to `changemap --watch`. */
export function LiveLine({ data, link, answers }: { data: Data; link: Link; answers?: Answers | null }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  const f = data.watch?.fresh;
  const files = f?.files.length ?? 0;
  const at = f ? Date.parse(f.at) : NaN;
  // a plan page: the command stops once the answers are sent, and comes back with the next plan
  if (data.watch?.plan && link.kind !== "problem") {
    const waiting = answers && answers.state !== "draft";
    if (link.kind !== "lost")
      return (
        <span className="live" role="status" title="This page is served by changemap. Your answers are saved as you make them.">
          <Radio size={14} aria-hidden="true" /> Answers are saved
        </span>
      );
    return (
      <span className={`live${waiting ? "" : " lost"}`} role="status">
        {waiting ? (
          <>
            <Radio size={14} aria-hidden="true" /> {answers.state === "approved" ? "The agent has the plan" : "Waiting for the agent's next plan"}
          </>
        ) : (
          <>
            <WifiOff size={14} aria-hidden="true" /> Not connected · answers kept here
          </>
        )}
      </span>
    );
  }
  if (link.kind === "lost")
    return (
      <span className="live lost" role="status">
        <WifiOff size={14} aria-hidden="true" /> Not connected, retrying
      </span>
    );
  if (link.kind === "problem")
    return (
      <span className="live problem" role="status" title={link.message}>
        <CircleAlert size={14} aria-hidden="true" /> {link.message}
      </span>
    );
  return (
    <span className="live" role="status">
      <Radio size={14} aria-hidden="true" /> Live{isNaN(at) ? "" : ` · updated ${ago(Math.round((now - at) / 1000))}`}
      {files > 0 && ` · ${files} file${files === 1 ? "" : "s"}`}
    </span>
  );
}
