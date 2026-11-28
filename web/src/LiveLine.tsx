import { useEffect, useState } from "react";
import { CircleAlert, Radio, WifiOff } from "lucide-react";
import type { Link } from "./watch";
import type { Data } from "./types";

function ago(s: number) {
  if (s < 60) return `${Math.max(s, 0)} s ago`;
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  return `${Math.floor(s / 3600)} h ago`;
}

/** "Live · updated 12 s ago · 3 files": the state of the connection to `changemap --watch`. */
export function LiveLine({ data, link }: { data: Data; link: Link }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  const f = data.watch?.fresh;
  const files = f?.files.length ?? 0;
  const at = f ? Date.parse(f.at) : NaN;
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
