"""Draw a plan file on today's code (`changemap --plan plan.json`).

A plan is a model's claim about work not yet done, so nothing here is computed from the plan
except where it meets the real code at HEAD: which planned files and functions exist today,
and which planned calls are already there. `plancheck` reads the file first and gives it one fixed
form. The result has the page's data shape, the same as a finished change: the plan's parts are
its flows and a planned call is a call, so the page draws a plan with the boxes, arrows and steps
it already has. Each thing the plan says carries a `key` made of names and a `dig`, a digest of
what the plan says about it; the answers a developer gives are kept under those.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from changemap import delta, flows, naming, plancheck, readers
from changemap.readers import is_package, module_name
from changemap.snapshot import Snapshot

Data = dict[str, Any]
KIND = {"new": "new", "deleted": "gone", "changed": "body"}  # a planned function, in the page's words
MOD = {"new": "new", "deleted": "gone", "changed": "changed"}


def load(path: Path, today: Snapshot) -> tuple[Data, list[str]]:
    """Read and check a plan file against the code at `today`. Returns the plan and the warnings."""
    return plancheck.load(path, today)


def dig(*said: object) -> str:
    """A short digest of what the plan says about one thing. It changes when the plan's words do."""
    text = json.dumps(said, sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(text.encode(), usedforsecurity=False).hexdigest()[:10]


def build(plan: Data, today: Snapshot, title: str, repo_url: str) -> Data:
    """The data for a checked plan, drawn on the code at `today`."""
    planned = {m["path"]: m for m in plan["modules"]}
    called = [plancheck.split_id(c)[0] for m in plan["modules"] for f in m["functions"] for c in f["calls"]]
    stepped = [plancheck.split_id(s)[0] for part in plan["parts"] for s in part["steps"]]
    # Files the plan does not list are drawn only when something planned touches them.
    others = {p for link in plan["links"] for p in (link["from"], link["to"])}
    others |= {e["module"] for e in plan["entries"] if e["module"]} | set(called) | set(stepped)
    paths = sorted(set(planned) | {p for p in others if p in today.files})
    today.load_text(paths)
    names = today.index.names
    computed = naming.group_labels(_display(p) for p in paths)
    wanted = {p: planned.get(p, {}).get("group") or computed[_display(p)] for p in paths}
    size = Counter(label for label in wanted.values() if label)
    nid = {p: f"n{i}" for i, p in enumerate(paths)}

    def has_call(a: str, fa: str, b: str, fb: str) -> bool:
        return f"{names.get(b, '')}:{fb}" in today.index.calls.get(f"{names.get(a, '')}:{fa}", ())

    mods: Data = {}
    for path in paths:
        mod = _display(path)
        item = planned.get(path)
        label = wanted[path]
        mods[nid[path]] = {
            "name": naming.short(mod),
            "module": names.get(path, module_name(path)),
            "leaf": naming.leaf(mod),
            "group": label if label and (size[label] > 1 or (item and item.get("group"))) else None,
            "file": path,
            "status": MOD[item["status"]] if item else "other",
            "fns": [],
            "consts": [],
            "file_before": today.text(path),
            "file_now": None,
            "planned": item is not None,
        }
        if item:
            said = (item["status"], item["why"], item["step"], [f["name"] for f in item["functions"]])
            mods[nid[path]].update(why=item["why"], step=item["step"], key=f"m:{path}", dig=dig(*said))

    pairs: dict[tuple[str, str], list[tuple[str, str, bool]]] = {}  # (file, file) -> (function, function, today)
    for path, item in planned.items():
        for fn in item["functions"]:
            calls: list[Data] = []
            for to in fn["calls"]:
                b, fb = plancheck.split_id(to)
                there = has_call(path, fn["name"], b, fb)
                calls.append(
                    {
                        "to": to,
                        "m": nid[b],
                        "fn": fb,
                        "when": "both" if there else "now",
                        "key": f"c:{path}:{fn['name']}>{to}",
                        "dig": dig(to),
                    }
                )
                if b != path:
                    pairs.setdefault((path, b), []).append((fn["name"], fb, there))
            steps = _plan_steps(fn["steps"], f"{path}:{fn['name']}", nid)
            was = fn["today"]
            label_of = [f"{mods[c['m']]['name']} · {c['fn']}" for c in calls]
            made: Data = {
                "name": fn["name"],
                "sig": fn["sig"],
                "kind": KIND[fn["status"]],
                "route": None,
                "main": True,
                "before": was.display() if was else None,
                "now": None,
                "bline": was.line if was else None,
                "hline": None,
                "cb": sorted(lab for lab, c in zip(label_of, calls, strict=True) if c["when"] == "both"),
                "ch": sorted(label_of),
                "src_before": None,
                "src_now": None,
                "bstart": was.start if was else None,
                "bend": was.end if was else None,
                "key": f"f:{path}:{fn['name']}",
                "dig": dig(fn["sig"], fn["status"], fn["does"], fn["steps"], fn["calls"]),
            }
            if fn["does"]:
                made["does"] = fn["does"]
            if steps:
                made["steps"] = steps
            if calls:
                made["calls"] = calls
            mods[nid[path]]["fns"].append(made)

    gone = {p for p, item in planned.items() if item["status"] == "deleted"}
    said_links = {(link["from"], link["to"]): link for link in plan["links"]}
    edges: Data = {}
    for a, b in sorted(set(said_links) | set(pairs)):
        if a not in nid or b not in nid:
            continue
        link = said_links.get((a, b))
        between = pairs.get((a, b), [])
        now = sorted({(fa, fb) for fa, fb, _ in between})
        before = sorted({(fa, fb) for fa, fb, there in between if there})
        if (link and link["removed"]) or a in gone or b in gone:
            when = "before"
        elif (link and link["today"]) or before or (names.get(a), names.get(b)) in _existing_links(today):
            when = "both"
        else:
            when = "now"
        edge: Data = {
            "a": nid[a],
            "b": nid[b],
            "when": when,
            "first": False,
            "before": [list(p) for p in before],
            "now": [list(p) for p in now],
            "planned": True,
        }
        if link:  # the plan names this link itself, so it can be answered; the rest are answered call by call
            edge.update(key=f"l:{a}>{b}", dig=dig(when))
        edges[f"e{len(edges)}"] = edge

    kinds = [MOD[m["status"]] for m in planned.values()]
    steps_said = sorted({x["step"] for x in [*planned.values(), *plan["entries"]]})
    made_flows, loose = _parts(plan, planned, nid, mods)
    data: Data = {
        "mods": mods,
        "edges": edges,
        "gone_routes": [],
        "new_routes": [],
        "touched_routes": [],
        "repo": repo_url,
        "bsha": today.sha,
        "hsha": "plan",
        "hidden": 0,
        "flows": made_flows,
        "counts": {k: kinds.count(k) for k in ("new", "gone", "changed")},
        "title": title or plan["title"],
        "plan": {
            "title": plan["title"],
            "note": plan["note"],
            "base_sha": plan["base_sha"],
            "steps": steps_said,
            "entries": [
                {
                    "label": e["label"],
                    "kind": e["kind"],
                    "status": e["status"],
                    "module_id": nid.get(e["module"] or ""),
                    "step": e["step"],
                    "why": e["why"],
                    "key": f"e:{e['label']}",
                    "dig": dig(e["kind"], e["status"], e["module"], e["why"]),
                }
                for e in plan["entries"]
            ],
        },
    }
    if made_flows:
        data["loose"] = loose
    data["plan"]["names"] = _names(today, paths, planned)
    return data


MAX_NAMES = 5000


def _names(today: Snapshot, paths: list[str], planned: dict[str, Data]) -> list[str]:
    """Every function the drawn files have after the plan, as `path:function`: what "call this instead" offers."""
    out: set[str] = set()
    for path in paths:
        said = planned.get(path, {})
        if said.get("status") == "deleted":
            continue
        reader = readers.for_path(path)
        text = today.text(path) if reader and path in today.files else None
        record = reader.parse(text.encode()) if reader and text is not None else None
        dropped = {f["name"] for f in said.get("functions", ()) if f["status"] == "deleted"}
        out.update(f"{path}:{f.qual}" for f in (record.funcs if record else ()) if f.qual not in dropped)
        out.update(f"{path}:{f['name']}" for f in said.get("functions", ()) if f["status"] != "deleted")
    return sorted(out)[:MAX_NAMES]


def _plan_steps(steps: list[Data], of: str, nid: dict[str, str]) -> list[Data]:
    """The lines of a planned function's steps: plain words, or a call with the box it goes to.

    A step is known by its words, not its place, so an answer stays on it when the plan adds or drops a
    step above it. A step that is a call is answered as that call.
    """
    made: list[Data] = []
    seen: Counter[str] = Counter()
    for step in steps:
        said = dig(step)
        seen[said] += 1
        out: Data = {"key": f"s:{of}:{said}" + (f"#{seen[said]}" if seen[said] > 1 else ""), "dig": said}
        if step.get("text"):
            out["text"] = step["text"]
        if "call" in step:
            path, name = plancheck.split_id(step["call"])
            out.update(call=step["call"], m=nid[path], fn=name)
        made.append(out)
    return made


def _parts(plan: Data, planned: dict[str, Data], nid: dict[str, str], mods: Data) -> tuple[list[Data], list[str]]:
    """The plan's parts as flows, and the planned functions that are in none.

    A plan that names no parts gets one for each step of its build order, when it has more than one step.
    """
    parts = plan["parts"]
    derived = False
    if not parts:
        by_step: dict[int, list[Data]] = {}
        for item in plan["modules"]:
            if item["functions"]:
                by_step.setdefault(item["step"], []).append(item)
        if len(by_step) > 1:
            derived = True
            parts = []
            for n in sorted(by_step):
                files = by_step[n]
                named = [mods[nid[m["path"]]]["leaf"] for m in files]
                more = f" and {len(named) - 3} more" if len(named) > 3 else ""
                parts.append(
                    {
                        "title": f"Step {n}: {', '.join(named[:3])}{more}",
                        "why": files[0]["why"] if len(files) == 1 else "",
                        "skim": False,
                        "steps": [f"{m['path']}:{f['name']}" for m in files for f in m["functions"]],
                    }
                )
    fn_of = {(p, f["name"]): f for p, item in planned.items() for f in item["functions"]}
    out: list[Data] = []
    used: set[tuple[str, str]] = set()
    for part in parts:
        depth: dict[tuple[str, str], int] = {}
        before: list[Data] = []
        now: list[Data] = []
        for written in part["steps"]:
            at = plancheck.split_id(written)
            if at[0] not in nid:
                continue
            fn = fn_of.get(at)
            callers = [depth[c] for c in depth if c != at and written in (fn_of.get(c) or {}).get("calls", ())]
            depth[at] = min(callers) + 1 if callers else 0
            used.add(at)
            box = mods[nid[at[0]]]
            step = {"id": f"{box['module']}:{at[1]}", "m": nid[at[0]], "mod": box["name"], "fn": at[1], "d": depth[at]}
            status = fn["status"] if fn else "same"
            if status != "new":
                before.append({**step, "st": {"deleted": "only", "changed": "changed"}.get(status, "same")})
            if status != "deleted":
                now.append({**step, "st": {"new": "only", "changed": "changed"}.get(status, "same")})
        changed = [at for at in depth if at in fn_of]
        said = {fn_of[at]["status"] for at in changed} or {"changed"}
        flow: Data = {
            "label": part["title"],
            "kind": "group",
            "state": "added" if said <= {"new"} else "removed" if said <= {"deleted"} else "touched",
            "before": before,
            "now": now,
            "by": "agent",
            "changed": len(changed),
            "spans": list(dict.fromkeys(mods[nid[p]]["name"] for p, _ in changed)),
            "key": f"part:{part['title']}",
            "dig": dig(part["why"], part["skim"], part["steps"]),
        }
        if part["why"]:
            flow["why"] = part["why"]
        if part["skim"]:
            flow["skim"] = True
        if derived:
            flow["derived"] = True
        out.append(flow)
    loose = sorted(f"{mods[nid[p]]['module']}:{name}" for p, name in fn_of if (p, name) not in used)
    return out, loose if out else []


def against_built(
    plan: Data, base: Snapshot, head: Snapshot, title: str, repo_url: str, agent: flows.Agent | None = None
) -> Data:
    """The plan drawn on `base`, judged against what really changed from `base` to `head`.

    With no flows file, the plan's parts are the flows of the finished change, so it is read by the same parts
    the plan was read by."""
    data = build(plan, base, title, repo_url)
    own = agent is None and bool(plan["parts"])
    if own:
        agent = _parts_as_flows(plan, base, head)
    real = delta.build(base, head, title, repo_url, agent=agent)
    carried = ("loose", "unclaimed") if own else ("loose", "unclaimed", "flow_notes")
    data.pop("loose", None)
    data.update(built=True, hsha=head.sha, **{k: real[k] for k in carried if k in real})
    data["counts"] = real["counts"]  # of the code that was built, not of the plan
    where = _merge_modules(data["mods"], real["mods"], head)
    edge_where = _merge_links(data, real["edges"], where, _existing_links(head), head)
    _judge_entries(data, base, head, where)
    _carry_routes(data, real, where, edge_where, own)
    return data


def _parts_as_flows(plan: Data, base: Snapshot, head: Snapshot) -> flows.Agent:
    """The plan's parts written as a flows file: each function by the module name the code has for its file."""
    out: list[Data] = []
    for part in plan["parts"]:
        ids: list[str] = []
        for written in part["steps"]:
            path, name = plancheck.split_id(written)
            module = head.index.names.get(path) or base.index.names.get(path)
            if module and (f"{module}:{name}" in head.index.defs or f"{module}:{name}" in base.index.defs):
                ids.append(f"{module}:{name}")
        if ids:
            out.append({"title": part["title"], "why": part["why"], "skim": part["skim"], "functions": ids})
    return flows.Agent(out, [])


def _normal(label: str) -> str:
    """An entry's label with path parameters written one way: `/a/{id}`, `/a/<id>` and `/a/:id` match."""
    return re.sub(r"\{[^}/]*\}|<[^>/]*>|(?<=/):[\w]+", "{}", " ".join(label.split())).lower()


def _judge_entries(data: Data, base: Snapshot, head: Snapshot, where: dict[str, str]) -> None:
    """A planned entry is built when HEAD has an entry with its label (gone, if the plan removes it).

    Entries that are new at HEAD and not in the plan are added with `unplanned: true`.
    """
    entries = data["plan"]["entries"]
    now = {_normal(label) for _, label in head.index.entries.values()}
    for entry in entries:
        entry["built"] = "yes" if (_normal(entry["label"]) in now) != (entry["status"] == "removed") else "no"
    named = {_normal(e["label"]) for e in entries}
    before = {_normal(label) for _, label in base.index.entries.values()}
    by_file = {m["file"]: i for i, m in data["mods"].items()}
    for qual, (kind, label) in sorted(head.index.entries.items(), key=lambda x: x[1][1]):
        if _normal(label) not in named | before:
            named.add(_normal(label))
            file = head.index.paths.get(qual.split(":")[0])
            entries.append(
                {
                    "label": label,
                    "kind": kind,
                    "status": "added",
                    "module_id": by_file.get(file),
                    "step": None,
                    "why": "",
                    "unplanned": True,
                }
            )


def _carry_routes(data: Data, real: Data, where: dict[str, str], edge_where: dict[str, str], own: bool) -> None:
    """The real routes and flows at HEAD, with their box and arrow ids changed to this page's ids."""

    def reach(r: Data) -> Data:
        return {
            "nodes": [where[n] for n in r["nodes"] if n in where],
            "edges": [edge_where[e] for e in r["edges"] if e in edge_where],
        }

    for key in ("gone_routes", "new_routes", "touched_routes"):
        data[key] = [
            [label, fn, where.get(mod or ""), {side: reach(r) for side, r in span.items()}]
            for label, fn, mod, span in real[key]
        ]

    def steps(rows: list[Data]) -> list[Data]:
        return [{**s, "m": where.get(s["m"])} for s in rows]

    # what the plan says about each part, by title; none when the flows are from a file of their own
    said = {f["label"]: f for f in data["flows"]} if own else {}

    def flow(f: Data) -> Data:
        out = {**f, "before": steps(f["before"]), "now": steps(f["now"])}
        if f.get("by") == "agent" and f["label"] in said:
            plan = said[f["label"]]
            out.update(key=plan["key"], dig=plan["dig"], planned=True)
            # a step is drawn in the box the plan has for its file, also when the code there did not change
            box = {s["id"]: s for s in plan["before"] + plan["now"]}
            for side in ("before", "now"):
                out[side] = [
                    {**s, "m": box[s["id"]]["m"], "mod": box[s["id"]]["mod"]} if s["id"] in box else s
                    for s in out[side]
                ]
            # a planned function that the code does not have stays in its part, where it is shown as not found
            have = {(s["m"], s["fn"]) for s in out["before"] + out["now"]}
            for side in ("before", "now"):
                out[side] = out[side] + [s for s in plan[side] if (s["m"], s["fn"]) not in have and s["st"] == "only"]
        return out

    kept = {f["label"] for f in real["flows"]}
    lost = [f for f in said.values() if f["label"] not in kept]  # parts with nothing of theirs in the code

    data["flows"] = [flow(f) for f in real["flows"]] + [{**f, "planned": True} for f in lost]


def _merge_modules(mods: Data, real: Data, head: Snapshot) -> dict[str, str]:
    """Judge every planned module against the real one with the same file; add what the plan never named.

    Returns where each real module sits in `mods`.
    """
    by_file = {m["file"]: i for i, m in mods.items()}
    where: dict[str, str] = {}
    for rid, r in real.items():
        mine = by_file.get(r["file"]) if r["file"] else None
        if mine is None or not mods[mine]["planned"]:
            # real code the plan did not list; a box for untouched code (no file) is only copied
            mine = mine or f"u{len(where)}"
            if r["file"] and r["status"] != "other":
                mods[mine] = {**r, "unplanned": True, "fns": [{**f, "unplanned": True} for f in r["fns"]]}
            else:
                mods[mine] = dict(r)  # code that did not change, drawn because changed code calls it
        else:
            _judge_module(mods[mine], r)
        where[rid] = mine
    for mod in mods.values():
        if mod.get("planned") and "built" not in mod:
            _mark(mod, "no")
    names = head.index.names
    for mod in mods.values():
        if not mod.get("planned"):
            continue
        for fn in mod["fns"]:
            new_calls = set(fn.get("ch", ())) - set(fn.get("cb", ())) if fn.get("built") == "yes" else set()
            for call in fn.get("calls", ()):
                path, name = plancheck.split_id(call["to"])
                caller = f"{names.get(mod['file'], '')}:{fn['name']}"
                there = f"{names.get(path, '')}:{name}" in head.index.calls.get(caller, ())
                call["built"] = "yes" if there and fn.get("built") == "yes" else "no"
                new_calls.discard(f"{naming.short(_display(path))} · {name}")
            if new_calls and fn.get("kind") != "gone":
                fn["extra"] = sorted(new_calls)
    return where


def _judge_module(mod: Data, real: Data) -> None:
    """A planned module is built when its file is deleted if planned so, and not deleted if not."""
    if (real["status"] == "gone") != (mod["status"] == "gone"):
        return
    fns = _judge_functions(mod["fns"], real["fns"])
    keep = {k: mod[k] for k in ("name", "leaf", "group", "planned", "why", "step", "key", "dig")}
    mod.update({**real, **keep, "fns": fns, "built": "yes"})


SAID = ("sig", "does", "steps", "calls", "key", "dig")  # what the plan says about a function, kept beside its code


def _judge_functions(planned: list[Data], real: list[Data]) -> list[Data]:
    """Planned functions found by name in the real change are built; real ones left over were never planned."""
    unused = {f["name"]: f for f in real}
    out: list[Data] = []
    for fn in planned:
        found = unused.get(fn["name"])
        if found and (found["kind"] == "gone") == (fn["kind"] == "gone"):
            del unused[fn["name"]]
            out.append({**found, **{k: fn[k] for k in SAID if k in fn}, "built": "yes"})
        else:
            out.append({**fn, "built": "no"})
    return out + [{**f, "unplanned": True} for f in unused.values()]


def _mark(mod: Data, built: str) -> None:
    mod["built"] = built
    for fn in mod["fns"]:
        fn["built"] = built


def _merge_links(
    data: Data, real: Data, where: dict[str, str], calls: set[tuple[str, str]], head: Snapshot
) -> dict[str, str]:
    """Judge the planned links, and add the real calls between modules that the plan has no link for.

    A planned link is built when the call is there now; a link to remove is built when the call is gone.
    Where the plan names the functions of a link, each pair is judged: `missing` lists the planned pairs the
    code does not have, and the pairs the code has replace the planned ones. Returns where each real link sits
    in `data["edges"]`; calls that did not change are left out.
    """
    names = head.index.names
    mods = data["mods"]
    for edge in data["edges"].values():
        a, b = mods[edge["a"]]["file"], mods[edge["b"]]["file"]
        pair = (names.get(a, module_name(a)), names.get(b, module_name(b)))
        edge["built"] = "yes" if (pair in calls) != (edge["when"] == "before") else "no"
        if edge["now"]:
            edge["said"] = edge["now"]
            edge["missing"] = [
                [fa, fb]
                for fa, fb in edge["now"]
                if f"{pair[1]}:{fb}" not in head.index.calls.get(f"{pair[0]}:{fa}", ())
            ]
            edge["before"], edge["now"] = [], []  # the real pairs come from the real link, when there is one
    planned = {(e["a"], e["b"]): i for i, e in data["edges"].items()}
    placed: dict[str, str] = {}
    for rid, edge in real.items():
        pair = (where[edge["a"]], where[edge["b"]])
        if pair in planned:
            placed[rid] = planned[pair]
            mine = data["edges"][planned[pair]]
            if "said" in mine:
                mine.update({k: edge[k] for k in ("before", "now", "guessed", "refs") if k in edge})
        elif edge["when"] != "both":
            placed[rid] = f"x{len(data['edges'])}"
            ends = mods[pair[0]].get("file") and mods[pair[1]].get("file")  # a package with no file is not a claim
            data["edges"][placed[rid]] = {**edge, "a": pair[0], "b": pair[1], **({"unplanned": True} if ends else {})}
    return placed


def _display(path: str) -> str:
    """A file's module name as the box shows it: `pkg.__init__` for a package's __init__.py."""
    return module_name(path) + (".__init__" if is_package(path) else "")


def _existing_links(today: Snapshot) -> set[tuple[str, str]]:
    """Pairs of modules where today's code already has a call from one into the other."""
    pairs: set[tuple[str, str]] = set()
    for caller, callees in today.index.calls.items():
        a = caller.split(":")[0]
        pairs.update((a, c.split(":")[0]) for c in callees)
    return pairs
