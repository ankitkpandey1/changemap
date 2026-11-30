import { allCalls } from "./model";
import { span } from "./source";
import { changeWord, type Data } from "./types";

/** Where in a flow the function was reached from, for the words of the prompt. */
export interface Reached {
  title: string;
  step: number;
  of: number;
}

const names = (list: string[], max = 40) => {
  const u = [...new Set(list)];
  return u.length ? u.slice(0, max).join(", ") + (u.length > max ? `, and ${u.length - max} more` : "") : "none found";
};

/**
 * Plain text to give an AI agent so it can explain one function. Nothing is sent anywhere: the reader copies it.
 * A name that is only referred to, and not called, is listed apart, so it is not read as a call.
 */
export function agentPrompt(data: Data, id: string, index: number, reached?: Reached): string {
  const m = data.mods[id];
  const f = m.fns[index];
  const calls = allCalls(data);
  const label = (mod: string, fn: string) => `${data.mods[mod].name} · ${fn}`;
  const lines = (side: "now" | "before") => {
    const s = span(f, side);
    return s ? `${s[0]}-${s[1]}` : null;
  };
  const status = changeWord(f);
  const users = calls.filter((c) => c.use && c.b === id && c.fb === f.name).map((c) => label(c.a, c.fa));
  const uses = calls.filter((c) => c.use && c.a === id && c.fa === f.name).map((c) => label(c.b, c.fb));
  if (f.var)
    return [
      "Explain what this variable is for, what changed in it, and what the change means for the functions that use it.",
      "",
      `Repository: ${data.title ? `${data.title} (${data.repo || "local"})` : data.repo || "local repository"}`,
      `Change: from ${data.bsha} to ${data.hsha}`,
      `File: ${m.file ?? m.name}`,
      ...(lines("now") ? [`Lines now: ${lines("now")}`] : []),
      ...(lines("before") ? [`Lines before: ${lines("before")}`] : []),
      `Variable: ${f.name}`,
      `Module: ${m.name}`,
      `Status: ${status}`,
      ...(f.before ? [`Before: ${f.before}`] : []),
      ...(f.now ? [`Now: ${f.now}`] : []),
      ...(reached ? [`Reached from the flow "${reached.title}", step ${reached.step} of ${reached.of}.`] : []),
      `Used by: ${names(users)}`,
      "",
    ].join("\n");
  return [
    "Explain what this function does and what changed in it.",
    "",
    `Repository: ${data.title ? `${data.title} (${data.repo || "local"})` : data.repo || "local repository"}`,
    `Change: from ${data.bsha} to ${data.hsha}`,
    `File: ${m.file ?? m.name}`,
    ...(lines("now") ? [`Lines now: ${lines("now")}`] : []),
    ...(lines("before") ? [`Lines before: ${lines("before")}`] : []),
    `Function: ${f.name}`,
    `Module: ${m.name}`,
    `Status: ${status}`,
    ...(reached ? [`Reached from the flow "${reached.title}", step ${reached.step} of ${reached.of}.`] : []),
    `Called by: ${names(calls.filter((c) => !c.ref && c.b === id && c.fb === f.name).map((c) => label(c.a, c.fa)))}`,
    `Calls: ${names(calls.filter((c) => !c.ref && !c.use && c.a === id && c.fa === f.name).map((c) => label(c.b, c.fb)))}`,
    ...(uses.length ? [`Uses these changed variables: ${names(uses)}`] : []),
    ...(calls.some((c) => c.ref && (c.a === id ? c.fa : c.fb) === f.name && (c.a === id || c.b === id))
      ? [
          `Named but not called here (a table or a callback): ${names(
            calls.filter((c) => c.ref && ((c.a === id && c.fa === f.name) || (c.b === id && c.fb === f.name))).map((c) => (c.a === id && c.fa === f.name ? label(c.b, c.fb) : label(c.a, c.fa))),
          )}`,
        ]
      : []),
    "",
  ].join("\n");
}
