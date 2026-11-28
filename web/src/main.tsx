/// <reference types="vite/client" />
import { useEffect } from "react";
import { createRoot } from "react-dom/client";
import "@xyflow/react/dist/style.css";
import "./styles.css";
import { App } from "./App";
import { useLive } from "./watch";
import type { Data } from "./types";

/** The command writes the data into the page. In `npm run dev` the public sample is used. */
async function load(): Promise<Data> {
  const raw = document.getElementById("changemap-data")?.textContent?.trim() ?? "";
  if (raw.startsWith("{")) return JSON.parse(raw);
  if (import.meta.env.DEV) return (await import("../sample/data.json")).default as unknown as Data;
  throw new Error("This page has no data in it. Make it with the changemap command.");
}

/** A page made by `changemap --watch` gets new data as the server rebuilds; any other page keeps what it was made with. */
function Live({ first }: { first: Data }) {
  const { data, link } = useLive(first);
  useEffect(() => {
    document.title = `changemap · ${data.plan?.title ?? data.title ?? data.repo.replace("https://github.com/", "")}`;
  }, [data]);
  return <App source={data} link={link} />;
}

const root = createRoot(document.getElementById("root")!);
load().then(
  (first) => root.render(<Live first={first} />),
  (err) => root.render(<p style={{ padding: 24 }}>{String(err.message ?? err)}</p>),
);
