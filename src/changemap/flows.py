"""Flows: named, ordered paths through the map. One flow is one part of the change.

Three kinds sit in one list. Entry flows start at a route, command, event or `main` (`Delta.flows`).
Group flows are computed here: changed functions that no entry flow reaches, joined when they call each
other. Agent flows come from a file an agent wrote (`--flows`); this module checks them against the map
and says what it could not find. Nothing here reads source text or calls a model.
"""

from __future__ import annotations

import difflib
import itertools
import json
from collections import Counter, defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

from changemap.errors import ChangemapError
from changemap.readers.base import MODULE

if TYPE_CHECKING:
    from changemap.delta import Delta
    from changemap.reader import Index
    from changemap.readers.base import Func

Data = dict[str, Any]
MARKS = {"new": "+", "gone": "-", "sig": "~", "body": "~"}  # how a function changed, as the outline writes it
BIG_DIFF = 250_000  # lines before x lines after; past this a function's lines are counted without matching them
SHAPE = 'Expected {"flows": [{"title": "...", "steps": ["module:Function", ...]}]}.'


class Agent(NamedTuple):
    """What the flows file holds: the flows as written, and what was wrong with the file itself."""

    flows: list[Data]
    notes: list[str]


class Change(NamedTuple):
    mark: str  # "+" new, "~" changed, "-" deleted
    added: int
    removed: int
    module: str  # the box's name, as the page shows it


def count_lines(before: Func | None, now: Func | None, src_before: str | None, src_now: str | None) -> list[int]:
    """[lines added, lines removed] in one function. Common first and last lines go, then the rest is matched."""
    if before is None or now is None:
        only = now or before
        size = only.end - only.start + 1 if only else 0
        return [size, 0] if now else [0, size]
    if src_before is None or src_now is None:
        gain = (now.end - now.start) - (before.end - before.start)
        return [max(gain, 0), max(-gain, 0)]
    a, b = src_before.split("\n"), src_now.split("\n")
    head = 0
    while head < min(len(a), len(b)) and a[head] == b[head]:
        head += 1
    tail = 0
    while tail < min(len(a), len(b)) - head and a[-1 - tail] == b[-1 - tail]:
        tail += 1
    a, b = a[head : len(a) - tail], b[head : len(b) - tail]
    if not a or not b or len(a) * len(b) > BIG_DIFF:
        return [len(b), len(a)]
    same = sum(m.size for m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks())
    return [len(b) - same, len(a) - same]


# the flows file -------------------------------------------------------------------------------


def read(path: Path | None, watching: bool = False) -> Agent | None:
    """The agent's flows file, checked for shape; None when no file was asked for.

    A file that is wrong stops the run, except while watching: there the page still builds and the
    problem goes into the notes, since an agent may be writing the file right now.
    """
    if path is None:
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        problem = _shape(raw)
    except FileNotFoundError:
        if watching:
            return Agent([], [])
        problem = f"Could not find the flows file {path}. Check the path."
    except OSError:
        problem = f"Could not read the flows file {path}."
    except json.JSONDecodeError as bad:
        problem = f"The flows file {path} is not valid JSON (line {bad.lineno}). {SHAPE}"
    except UnicodeDecodeError:
        problem = f"The flows file {path} is not text in UTF-8."
    if problem:
        if watching:
            return Agent([], [problem])
        raise ChangemapError(problem)
    flows: list[Data] = raw["flows"]
    return Agent(flows, [])


def _shape(raw: Any) -> str | None:
    """The first thing wrong with the file's shape, in plain words; None when it is fine."""
    if not isinstance(raw, dict) or not isinstance(raw.get("flows"), list):
        return f"The flows file needs a `flows` list. {SHAPE}"
    for n, flow in enumerate(raw["flows"], 1):
        if not isinstance(flow, dict):
            return f"Flow {n} in the flows file is not an object. {SHAPE}"
        title, steps = flow.get("title"), flow.get("steps")
        if not isinstance(title, str) or not title.strip():
            return f"Flow {n} in the flows file has no `title` text. {SHAPE}"
        if not isinstance(steps, list) or not all(isinstance(s, str) for s in steps):
            return f"Flow {n} ({title}) in the flows file needs `steps`: a list of function ids. {SHAPE}"
        if not isinstance(flow.get("why", ""), str) or not isinstance(flow.get("skim", False), bool):
            return f"Flow {n} ({title}) in the flows file: `why` is text and `skim` is true or false. {SHAPE}"
    return None


# arranging ------------------------------------------------------------------------------------


def arrange(delta: Delta, mods: Data, entry: list[Data], agent: Agent | None) -> Data:
    """The flow list and what goes with it: `flows`, `loose`, and with a flows file `unclaimed`, `flow_notes`."""
    changed = _changed(mods)
    notes = list(agent.notes) if agent else []
    parts: list[tuple[Data, list[str]]] = []  # each computed flow with the changed functions on it
    for flow in entry:
        parts.append((flow, _stamp(flow, [s["id"] for s in flow["before"] + flow["now"]], changed)))
    on_entry = {i for _, ids in parts for i in ids}
    groups = [_group(delta, members, changed) for members in _groups(delta, changed, on_entry)]
    _name_apart(groups)
    parts.sort(key=lambda p: (-p[0]["changed"], p[0]["label"]))
    groups.sort(key=lambda p: (-p[0]["changed"], p[0]["label"]))
    parts += groups
    flows: list[Data] = []
    on_agent: set[str] = set()
    if agent:
        printed = sorted(set(changed) | {i for flow, _ in parts for i in _ids(flow)})
        for n, raw in enumerate(agent.flows, 1):
            if made := _agent_flow(delta, n, raw, changed, printed, notes):
                flows.append(made)
                on_agent.update(i for i in _ids(made) if i in changed)
        for flow, ids in parts:
            if ids and on_agent.issuperset(ids):
                flow["covered"] = True
    flows += [flow for flow, _ in parts]
    on_flow = {i for flow in flows for i in _ids(flow)}
    out: Data = {"flows": flows, "loose": sorted(set(changed) - on_flow)}
    if agent:
        out["unclaimed"] = sorted(set(changed) - on_agent)
    if notes:
        out["flow_notes"] = notes
    return out


def _changed(mods: Data) -> dict[str, Change]:
    """The functions the map lists as changed, by id (`module:Class.method`). Comment-only changes are left out."""
    return {
        f"{mod['module']}:{fn['name']}": Change(MARKS[fn["kind"]], fn["lines"][0], fn["lines"][1], mod["name"])
        for mod in mods.values()
        if "module" in mod
        for fn in mod["fns"]
        if not fn["docs_only"]
    }


def _ids(flow: Data) -> list[str]:
    return [s["id"] for s in flow["before"] + flow["now"]]


def _stamp(flow: Data, ids: Iterable[str], changed: dict[str, Change]) -> list[str]:
    """Add `changed`, `lines` and `spans` to a flow. Returns the changed functions on it, sorted."""
    mine = sorted({i for i in ids if i in changed})
    lines = Counter[str]()
    funcs = Counter[str]()
    for i in mine:
        lines[changed[i].module] += changed[i].added + changed[i].removed
        funcs[changed[i].module] += 1
    flow["changed"] = len(mine)
    flow["lines"] = [sum(changed[i].added for i in mine), sum(changed[i].removed for i in mine)]
    flow["spans"] = sorted(lines, key=lambda m: (-lines[m], -funcs[m], m))
    return mine


def _groups(delta: Delta, changed: dict[str, Change], on_entry: set[str]) -> list[list[str]]:
    """Sets of two or more changed functions, on no entry flow, joined by calls in either direction, before or now."""
    free = sorted(set(changed) - on_entry)
    near: dict[str, set[str]] = defaultdict(set)
    for q in free:
        for index in (delta.b, delta.h):
            for c in index.calls.get(q, ()):
                if c != q and c in changed and c not in on_entry:
                    near[q].add(c)
                    near[c].add(q)
    out: list[list[str]] = []
    seen: set[str] = set()
    for q in free:
        if q in seen or q not in near:
            continue
        seen.add(q)
        members, stack = [q], [q]
        while stack:
            for c in sorted(near[stack.pop()]):
                if c not in seen:
                    seen.add(c)
                    members.append(c)
                    stack.append(c)
        out.append(sorted(members))
    return out


def _group(delta: Delta, members: list[str], changed: dict[str, Change]) -> tuple[Data, list[str]]:
    """One group as a flow: every member once, in run order from the members no other member calls."""
    inside = set(members)
    called = {c for q in members for index in (delta.b, delta.h) for c in index.calls.get(q, ()) if c in inside}
    starts = [q for q in members if q not in called] or members[:1]
    before = _walk(delta, delta.b, delta.h, inside, starts)
    now = _walk(delta, delta.h, delta.b, inside, starts)
    state = "added" if not before else "removed" if not now else "touched"
    flow: Data = {"label": starts[0].split(":", 1)[1], "kind": "group", "state": state, "before": before, "now": now}
    reached = {
        caller
        for index in (delta.b, delta.h)
        for caller, callees in index.calls.items()
        if caller not in inside and not inside.isdisjoint(callees)
    }
    if reached:
        flow["reached"] = len(reached)
    return flow, _stamp(flow, members, changed)


def _walk(delta: Delta, index: Index, other: Index, inside: set[str], starts: list[str]) -> list[Data]:
    """The members this side has, depth first in the order the calls are written, each once."""
    out: list[Data] = []
    seen: set[str] = set()
    for root in [*starts, *sorted(inside)]:
        stack = [(root, 0, False, False)]
        while stack:
            qual, depth, guessed, named = stack.pop()
            if qual in seen or qual not in index.defs:
                continue
            seen.add(qual)
            out.append(delta._step(index, other, qual, depth, guessed, named))
            kids = [
                (c, depth + 1, (qual, c) in index.guessed, (qual, c) in index.refs)
                for _, c in sorted(set(index.ordered.get(qual, ())))
                if c in inside and c not in seen
            ]
            stack.extend(reversed(kids))
    return out


def _name_apart(groups: list[tuple[Data, list[str]]]) -> None:
    """Groups that start at functions of one name, or at a file's top level, get the module added, as entry flows do."""
    count = Counter(flow["label"] for flow, _ in groups)
    for flow, _ in groups:
        if count[flow["label"]] > 1 or flow["label"] == MODULE:
            first = (flow["now"] or flow["before"])[0]
            flow["label"] += f" · {first['mod']}"


def _agent_flow(
    delta: Delta, n: int, raw: Data, changed: dict[str, Change], printed: list[str], notes: list[str]
) -> Data | None:
    """One flow the agent wrote, checked against the map. None when no step of it is a function the map knows.

    `printed` is every id the outline shows, which is where a close match to a wrong name is looked for."""
    b, h = delta.b, delta.h
    ids: list[str] = []
    unknown: list[str] = []
    for name in raw["steps"]:
        name = name.strip()
        if name in h.defs or name in b.defs:
            if name in ids:
                notes.append(f"Flow {n} ({raw['title']}) names {name} twice. Kept its first place.")
            else:
                ids.append(name)
        else:
            unknown.append(name)
            close = difflib.get_close_matches(name, printed, n=1)
            hint = f" The closest id is {close[0]}." if close else ""
            notes.append(f"Flow {n} ({raw['title']}) names {name}, which is not in the map. Left it out.{hint}")
    if not ids:
        notes.append(f"Flow {n} ({raw['title']}) has no step the map knows. Left the whole flow out.")
        return None
    claimed = {b_ for a, b_ in itertools.pairwise(ids) if not _hop(delta, a, b_)}
    sides = ((h, b, "now"), (b, h, "before"))
    steps = {
        side: [
            {**delta._step(index, other, q, 0, (p, q) in index.guessed, (p, q) in index.refs), **_claim(q in claimed)}
            for p, q in zip([None, *ids], ids, strict=False)
            if q in index.defs
        ]
        for index, other, side in sides
    }
    state = "added" if not steps["before"] else "removed" if not steps["now"] else "touched"
    flow: Data = {"label": raw["title"].strip(), "kind": "group", "by": "agent", "state": state, **steps}
    if raw.get("why", "").strip():
        flow["why"] = raw["why"].strip()
    if raw.get("skim"):
        flow["skim"] = True
    if unknown:
        flow["unknown"] = unknown
    _stamp(flow, ids, changed)
    return flow


def _claim(claimed: bool) -> Data:
    return {"claimed": True} if claimed else {}


def _hop(delta: Delta, a: str, b: str) -> bool:
    """Is there an arrow from `a` to `b` in the code as it is now, or as it was when either is deleted?"""
    if b in delta.h.calls.get(a, ()):
        return True
    return (a not in delta.h.defs or b not in delta.h.defs) and b in delta.b.calls.get(a, ())
