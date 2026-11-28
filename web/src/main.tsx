/// <reference types="vite/client" />
import { createRoot } from "react-dom/client";
import "@xyflow/react/dist/style.css";
import "./styles.css";
import { App } from "./App";
import type { Data } from "./types";

/** The command writes the data into the page. In `npm run dev` the public sample is used. */
async function load(): Promise<Data> {
  const raw = document.getElementById("changemap-data")?.textContent?.trim() ?? "";
  if (raw.startsWith("{")) return JSON.parse(raw);
  if (import.meta.env.DEV) return (await import("../sample/data.json")).default as unknown as Data;
  throw new Error("This page has no data in it. Make it with the changemap command.");
}

const root = createRoot(document.getElementById("root")!);
load().then(
  (data) => {
    document.title = `changemap · ${data.title ?? data.repo.replace("https://github.com/", "")}`;
    root.render(<App data={data} />);
  },
  (err) => root.render(<p style={{ padding: 24 }}>{String(err.message ?? err)}</p>),
);
