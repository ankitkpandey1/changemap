"""The developer's answers to a plan, kept in a file beside the plan.

The page of `changemap --plan FILE --watch` sends them; nothing else writes the file. An answer is kept
under the `key` of the thing it is about, which is made of names (a file path, a function name), with the
`dig` that thing had when it was answered. So an answer stays on the same thing when the plan is revised,
and stops counting when the plan changes what it says there. `seen` is what the plan said when the answers
were last sent; the next drawing marks what is new or changed since then.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from changemap.plan import dig

Data = dict[str, Any]
VERDICTS = ("accept", "reject", "ask", "more")
STATES = ("draft", "sent", "approved")
MAX_NOTE = 2000
MAX_BODY = 1_000_000  # bytes the page may send
SAY = {"reject": "not needed", "ask": "question", "more": "more detail"}


def file_for(plan_path: Path) -> Path:
    """`plan.json` keeps its answers in `plan.answers.json`, in the same folder."""
    return plan_path.with_name(plan_path.stem + ".answers.json")


def items(data: Data) -> dict[str, Data]:
    """Everything of a drawn plan that can be answered, by key: its digest, what it is and its name."""
    out: dict[str, Data] = {}

    def put(thing: Data, what: str, name: str) -> None:
        if "key" in thing:
            out[thing["key"]] = {"dig": thing["dig"], "what": what, "name": name}

    for flow in data.get("flows", ()):
        put(flow, "part", flow["label"])
    for mod in data["mods"].values():
        put(mod, "file", mod["file"] or mod["name"])
        for fn in mod["fns"]:
            name = f"{mod['file']}:{fn['name']}"
            put(fn, "variable" if fn.get("var") else "function", name)
            for call in fn.get("calls", ()):
                put(call, "call", f"{name} -> {call['to']}")
            for n, step in enumerate(fn.get("steps", ()), 1):
                if "call" not in step:  # a step that is a call is answered as that call
                    put(step, "step", f"{name} step {n}: {step['text']}")
    for edge in data["edges"].values():
        put(edge, "link", f"{data['mods'][edge['a']]['file']} -> {data['mods'][edge['b']]['file']}")
    for entry in data["plan"]["entries"]:
        put(entry, entry.get("kind") or "entry", entry["label"])
    return out


def plan_dig(now: dict[str, Data]) -> str:
    return dig(sorted((key, item["dig"]) for key, item in now.items()))


def read(path: Path) -> Data | None:
    """The answers file, or None when there is none or it is not one this command wrote."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    good = (
        isinstance(raw, dict)
        and isinstance(raw.get("answers"), dict)
        and isinstance(raw.get("seen", {}), dict)
        and isinstance(raw.get("round"), int)
        and raw.get("state") in STATES
        and all(isinstance(a, dict) and a.get("verdict") in VERDICTS for a in raw["answers"].values())
        and all(isinstance(s, dict) for s in raw.get("seen", {}).values())
    )
    return raw if good else None


def attach(data: Data, saved: Data | None) -> None:
    """Put the round on a drawn plan: which round it is, the answers that still hold, what is new since the
    answers were last sent, and what the plan dropped since then."""
    now = items(data)
    whole = plan_dig(now)
    rnd: Data = {"n": 1, "state": "draft", "answers": {}, "earlier": {}, "fresh": {}, "gone": []}
    if saved:
        sent = saved["state"] != "draft"
        same = saved.get("plan_dig") == whole
        rnd["n"] = saved["round"] + (1 if sent and not same else 0)
        rnd["state"] = saved["state"] if sent and same else "draft"
        seen: Data = saved.get("seen") or {}
        if seen:
            for key, item in now.items():
                if key not in seen:
                    rnd["fresh"][key] = "new"
                elif seen[key].get("dig") != item["dig"]:
                    rnd["fresh"][key] = "changed"
            rnd["gone"] = [
                {"key": key, "what": str(was.get("what", "")), "name": str(was.get("name", key))}
                for key, was in sorted(seen.items())
                if key not in now
            ]
        for key, answer in saved["answers"].items():
            kept = {k: answer[k] for k in ("verdict", "note", "instead") if answer.get(k)}
            if key in now and answer.get("dig") == now[key]["dig"]:
                rnd["answers"][key] = kept
            elif answer["verdict"] != "accept":
                rnd["earlier"][key] = {**kept, "name": str(answer.get("name", key))}
    data["plan"]["round"] = rnd
    data["plan"]["dig"] = whole


def take(posted: Any, data: Data, saved: Data | None) -> Data:
    """What the page sent, checked, in the form the answers file has. ValueError when it is not what the page sends."""
    if not isinstance(posted, dict) or posted.get("state") not in STATES or not isinstance(posted.get("answers"), dict):
        raise ValueError("not answers")
    now = items(data)
    answers: Data = {}
    for key, answer in posted["answers"].items():
        if key not in now or not isinstance(answer, dict) or answer.get("verdict") not in VERDICTS:
            continue
        note, instead = answer.get("note", ""), answer.get("instead", "")
        if not isinstance(note, str) or not isinstance(instead, str):
            continue
        kept: Data = {
            "verdict": answer["verdict"],
            "dig": now[key]["dig"],
            **{k: now[key][k] for k in ("what", "name")},
        }
        if note.strip():
            kept["note"] = note.strip()[:MAX_NOTE]
        if instead.strip():
            kept["instead"] = " ".join(instead.split())[:500]
        answers[key] = kept
    state = posted["state"]
    seen = now if state != "draft" else (saved or {}).get("seen", {})
    return {
        "plan": data["plan"]["title"],
        "round": data["plan"].get("round", {}).get("n", 1),
        "state": state,
        "plan_dig": plan_dig(now),
        "on": str(data.get("bsha", "")),  # the commit the plan was drawn on
        "total": len(now),
        "answers": dict(sorted(answers.items())),
        "seen": dict(sorted(seen.items())),
    }


def write(path: Path, content: Data) -> None:
    """Write the answers file whole or not at all."""
    text = json.dumps(content, indent=1, ensure_ascii=False) + "\n"
    part = path.with_name(path.name + ".part")
    part.write_text(text, encoding="utf-8")
    os.replace(part, path)


def say(content: Data | None, plan_path: Path) -> str:
    """The answers as the agent reads them: the verdict first, then one line for each thing to change or answer."""
    if content is None:
        return f"no answers yet  {plan_path}"
    answers: Data = content["answers"]
    asked = [a for a in answers.values() if a["verdict"] != "accept"]
    accepted = len(answers) - len(asked)
    state = content["state"]
    first = {
        "draft": "not sent yet",
        "sent": "changes asked" if asked else "sent with nothing to change",
        "approved": "approved with changes" if asked else "approved",
    }[state]
    lines = [f"{first}  round {content['round']}  {plan_path}"]
    order = {"reject": 0, "ask": 1, "more": 2}
    for a in sorted(asked, key=lambda a: (order[a["verdict"]], a.get("what", ""), a.get("name", ""))):
        said = "call instead" if a["verdict"] == "reject" and a.get("instead") else SAY[a["verdict"]]
        line = f"{said}  {a.get('what', '')}  {a.get('name', '')}"
        if a.get("instead"):
            line += f"  use {a['instead']}"
        if a.get("note"):
            line += f"  note: {' '.join(a['note'].split())}"
        lines.append(line)
    silent = content.get("total", len(answers)) - len(answers)
    lines.append(f"accepted {accepted}  no answer {silent} (no objection)")
    if state == "sent":
        lines.append("Change the plan file to answer each line, then run the same command again.")
    elif state == "approved":
        how = "Make the changes above while you write the code; no new round is needed. " if asked else ""
        base = str(content.get("on") or "")[:7] or "BASE"
        lines.append(f"{how}Write the code from the plan, commit, then: changemap --plan {plan_path} {base} HEAD")
    else:
        lines.append("The developer has not pressed Send or Approve yet. Run the --watch command again to wait.")
    return "\n".join(lines)
