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
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

from changemap import naming
from changemap.errors import ChangemapError
from changemap.readers.base import MODULE

if TYPE_CHECKING:
    from changemap.delta import Delta
    from changemap.reader import Index
    from changemap.readers.base import Func

Data = dict[str, Any]
MARKS = {"new": "+", "gone": "-", "sig": "~", "body": "~"}  # how a function changed, as the outline writes it
BIG_PART = 60  # a part with more functions than this is cut again below its root
USERS_DRAWN = 6  # a part draws at most this many functions that were not edited for each changed variable they use
BIG_DIFF = 250_000  # lines before x lines after; past this a function's lines are counted without matching them
SHAPE = 'Expected {"flows": [{"title": "...", "functions": ["module:Function", ...]}]} (or "steps" for a chain).'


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
        title = flow.get("title")
        if not isinstance(title, str) or not title.strip():
            return f"Flow {n} in the flows file has no `title` text. {SHAPE}"
        kinds = [k for k in ("steps", "functions") if k in flow]
        if len(kinds) != 1:
            return f"Flow {n} ({title}) needs `functions` (a group) or `steps` (a chain), not both. {SHAPE}"
        if not isinstance(flow[kinds[0]], list) or not all(isinstance(s, str) for s in flow[kinds[0]]):
            return f"Flow {n} ({title}) in the flows file needs `{kinds[0]}`: a list of function ids. {SHAPE}"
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
    # The parts are cut by the calls between changed functions, as they were before variables were read. A
    # changed variable then joins the one part whose functions use it; the rest are one part of their own.
    variables = sorted(q for q in changed if q in delta.var_changed)
    funcs = {q: c for q, c in changed.items() if q not in delta.var_changed}
    on_entry = {i for _, ids in parts for i in ids} - set(variables)

    def cut(attach: dict[str, list[str]]) -> list[tuple[Data, list[str]]]:
        found = _parts(delta, funcs, on_entry, changed, attach)
        return found + _together(delta, funcs, on_entry | {i for _, ids in found for i in ids}, found, changed, attach)

    groups = cut({})
    if variables:
        home = {i: n for n, (_, ids) in enumerate(groups) for i in ids}
        attach: dict[str, list[str]] = defaultdict(list)
        for v in variables:
            users = {u for index in (delta.b, delta.h) for u in index.used_by.get(v, ()) if u in home}
            if len({home[u] for u in users}) == 1:
                for u in users:
                    attach[u].append(v)
        if attach:
            groups = cut(attach)
    parts.sort(key=lambda p: (-p[0]["changed"], p[0]["label"]))
    groups.sort(key=lambda p: (-p[0]["changed"], p[0]["label"]))
    placed = {i for _, ids in groups for i in ids}
    if rest := [v for v in variables if v not in placed]:
        groups.append(_variables(delta, rest, changed, placed | on_entry))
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


def _parts(
    delta: Delta, changed: dict[str, Change], on_entry: set[str], every: dict[str, Change], attach: dict[str, list[str]]
) -> list[tuple[Data, list[str]]]:
    """The parts of the change no entry flow reaches: a starting function and the changed code below it.
    `changed` is the changed functions; `every` has the changed variables too, and `attach` names, for a
    function, the changed variables that are drawn in its part.

    A root is a changed function that no changed function calls (in a cycle with no root, its lowest id).
    A changed function below several roots is shared: it joins none of their parts, and the same rule is
    applied among the shared functions. Each part records the shared parts it uses. A changed function with
    no changed neighbour is on no part.
    """
    edge: dict[str, set[str]] = defaultdict(set)
    for q in sorted(set(changed) - on_entry):
        for index in (delta.b, delta.h):
            for c in index.calls.get(q, ()):
                if c != q and c in changed and c not in on_entry:
                    edge[q].add(c)
    cuts: list[tuple[str, list[str], int]] = []  # root, members, index of the part it was cut from (-1: none)
    _cut(edge, sorted(set(edge) | {c for cs in edge.values() for c in cs}), -1, cuts)
    members = [group for _, group, _ in cuts]
    owner = {n: i for i, group in enumerate(members) for n in group}
    tree: list[set[int]] = [{i} for i in range(len(cuts))]  # the part and the parts cut from it, all the way down
    above: list[set[int]] = [set() for _ in cuts]  # the parts it was cut from
    for i in reversed(range(len(cuts))):
        if (up := cuts[i][2]) >= 0:
            tree[up] |= tree[i]
    for i in range(len(cuts)):
        for k in tree[i] - {i}:
            above[k].add(i)
    whole = [sorted(n for k in tree[i] for n in members[k]) for i in range(len(cuts))]
    parts = [_group(delta, _with(group, attach), every) for group in whole]
    _name(parts)
    callers: dict[str, set[str]] = defaultdict(set)
    for n, cs in edge.items():
        for c in cs:
            callers[c].add(n)
    for i, (flow, _) in enumerate(parts):
        users = {owner[n] for m in whole[i] for n in callers[m]} - tree[i] - above[i]
        uses = {owner[c] for n in whole[i] for c in edge[n]} - tree[i]
        if users:
            flow["shared"] = len(users)
        if uses:
            flow["uses"] = sorted({parts[u][0]["label"] for u in uses})
        if (up := cuts[i][2]) >= 0:
            flow["of"] = parts[up][0]["label"]
        if kids := [parts[k][0]["label"] for k, (_, _, from_) in enumerate(cuts) if from_ == i]:
            flow["parts"] = kids
    return parts


def _cut(edge: dict[str, set[str]], level: list[str], up: int, out: list[tuple[str, list[str], int]]) -> None:
    """Cut `level` into parts by the rule above; a part over BIG_PART functions is cut again below its root."""
    while level:
        reach = {n: _reach(edge, n, level) for n in level}
        above: dict[str, set[str]] = defaultdict(set)  # who reaches each function
        for n, down in reach.items():
            for m in down:
                above[m].add(n)
        roots = [n for n in level if above[n] <= reach[n] and n == min(above[n])]
        under = {n: [r for r in roots if n in reach[r]] for n in level}
        for r in roots:
            group = [n for n in level if under[n] == [r]]
            if len(group) > BIG_PART:
                out.append((r, [r], up))
                _cut(edge, [n for n in group if n != r], len(out) - 1, out)
            else:
                out.append((r, group, up))
        level = [n for n in level if len(under[n]) > 1]


def _reach(edge: dict[str, set[str]], start: str, level: list[str]) -> set[str]:
    """`start` and every function in `level` it calls, directly or not."""
    seen, stack = {start}, [start]
    inside = set(level)
    while stack:
        for c in edge.get(stack.pop(), ()):
            if c in inside and c not in seen:
                seen.add(c)
                stack.append(c)
    return seen


def _with(group: list[str], attach: dict[str, list[str]]) -> list[str]:
    """The group with the changed variables that are drawn in it."""
    return group + sorted({v for q in group for v in attach.get(q, ())} - set(group)) if attach else group


def _variables(
    delta: Delta, variables: list[str], changed: dict[str, Change], placed: set[str]
) -> tuple[Data, list[str]]:
    """The changed variables that are in no other part, as one part. With each come the first USERS_DRAWN
    functions that use it and are drawn nowhere else: most were not edited, so a changed value shows the code
    it reaches. The page names every user of a variable; this is what the map draws."""
    users: set[str] = set()
    inside = set(variables)
    for v in variables:
        for index in (delta.b, delta.h):
            users.update([u for u in delta.users(index, v) if u not in placed and u not in inside][:USERS_DRAWN])
    flow, mine = _group(delta, variables, changed, sorted(users))
    one = f"{naming.leaf(changed[variables[0]].module)}: {variables[0].partition(':')[2]}"
    flow["label"] = flow["title"] = one if len(variables) == 1 else "Variables"
    flow["together"] = "variables"
    return flow, mine


def _group(
    delta: Delta, members: list[str], changed: dict[str, Change], users: Sequence[str] = ()
) -> tuple[Data, list[str]]:
    """One group as a flow: every member once, in run order from the members no other member calls. `users`
    are functions that only use a changed variable of the group: steps too, each above its variable."""
    inside = {*members, *users}

    def roots(index: Index, among: list[str]) -> list[str]:  # on each side by itself: a reversed call moves the root
        called = {c for q in among for _, c in delta.below(index, q) if c in inside and c != q}
        return [q for q in among if q not in called and q in index.defs] or among[:1]

    start_before, start_now = roots(delta.b, [*users, *members]), roots(delta.h, [*users, *members])
    # the part is named by what changed, not by a function that only uses it
    starts = roots(delta.h, members) if any(q in delta.h.defs for q in members) else roots(delta.b, members)
    before = _walk(delta, delta.b, delta.h, inside, start_before)
    now = _walk(delta, delta.h, delta.b, inside, start_now)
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
                for _, c in delta.below(index, qual)
                if c in inside and c not in seen
            ]
            stack.extend(reversed(kids))
    return out


def _together(
    delta: Delta,
    changed: dict[str, Change],
    taken: set[str],
    named: list[tuple[Data, list[str]]],
    every: dict[str, Change],
    attach: dict[str, list[str]],
) -> list[tuple[Data, list[str]]]:
    """Changed functions on no part, no call between them, grouped by the module they are in.

    A module with more than BIG_PART of them is grouped by class instead. A function with no neighbour in
    its module stays on no flow (`loose`). The flow says `together`: "module" or "class".
    """
    by_place: dict[str, list[str]] = defaultdict(list)
    for i in sorted(set(changed) - taken):
        by_place[i.partition(":")[0]].append(i)
    out: list[tuple[Data, list[str]]] = []
    for ids in by_place.values():
        kind = "module"
        if len(ids) > BIG_PART:  # a module this big says little: by class, and what is not in a class stays together
            kind = "class"
            classes: dict[str, list[str]] = defaultdict(list)
            for i in ids:
                classes[i.partition(":")[2].rpartition(".")[0]].append(i)
            members = [group for group in classes.values() if len(group) > 1]
        else:
            members = [ids]
        for group in members:
            if len(group) > 1:
                flow, mine = _group(delta, _with(group, attach), every)
                flow["together"] = kind
                out.append((flow, mine))
    _name(out, [flow["label"] for flow, _ in named])
    return out


def _name(items: list[tuple[Data, list[str]]], fixed: Iterable[str] = ()) -> None:
    """Name each part by where it lives, then what starts it: `report, budget: run`. A group of separate edits is
    `report: 14 separate edits`. Two parts never get one name: the place is spelled longer, then names more
    modules, then a number is added. Sets `label` (that name) and `title` (the name and how many more it holds)."""
    fixed = list(fixed)
    state = [
        [flow["label"], flow["spans"], 1 if flow.get("together") else min(2, len(flow["spans"])), 0]
        for flow, _ in items
    ]

    def place(mod: str, level: int) -> str:
        return (naming.leaf(mod), naming.short(mod), mod)[level]

    def build(n: int) -> str:
        flow = items[n][0]
        start, spans, k, level = state[n]
        what = (
            f"{flow['changed']} separate edits" if flow.get("together") else ("top level" if start == MODULE else start)
        )
        return f"{', '.join(place(m, level) for m in spans[:k])}: {what}"

    for _ in range(8):
        labels = [build(n) for n in range(len(items))]
        count = Counter(labels + fixed)
        clash = [n for n, label in enumerate(labels) if count[label] > 1]
        if not clash:
            break
        for n in clash:
            if state[n][3] < 2:
                state[n][3] += 1
            elif state[n][2] < len(state[n][1]):
                state[n][2] += 1
    labels = [build(n) for n in range(len(items))]
    seen = Counter(fixed)
    for (flow, _), label in zip(items, labels, strict=True):
        seen[label] += 1
        flow["label"] = label if seen[label] == 1 else f"{label} #{seen[label]}"
        more = flow["changed"] - 1
        flow["title"] = flow["label"] + (f" and {more} more" if more > 0 and not flow.get("together") else "")


def _agent_flow(
    delta: Delta, n: int, raw: Data, changed: dict[str, Change], printed: list[str], notes: list[str]
) -> Data | None:
    """One flow the agent wrote, checked against the map. None when no step of it is a function the map knows.

    `printed` is every id the outline shows, which is where a close match to a wrong name is looked for."""
    b, h = delta.b, delta.h
    ids: list[str] = []
    unknown: list[str] = []
    for name in raw["functions" if "functions" in raw else "steps"]:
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
    if "functions" in raw:  # a group: the tool orders it by the real calls, as it does its own parts
        group, _ = _group(delta, sorted(ids), changed)
        group.update({"label": raw["title"].strip(), "by": "agent"})
        _describe(group, raw, unknown)
        _stamp(group, ids, changed)
        return group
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
    _describe(flow, raw, unknown)
    _stamp(flow, ids, changed)
    return flow


def _describe(flow: Data, raw: Data, unknown: list[str]) -> None:
    if raw.get("why", "").strip():
        flow["why"] = raw["why"].strip()
    if raw.get("skim"):
        flow["skim"] = True
    if unknown:
        flow["unknown"] = unknown


def _claim(claimed: bool) -> Data:
    return {"claimed": True} if claimed else {}


def _hop(delta: Delta, a: str, b: str) -> bool:
    """Is there an arrow from `a` to `b` in the code as it is now, or as it was when either is deleted?"""
    if b in delta.h.calls.get(a, ()):
        return True
    return (a not in delta.h.defs or b not in delta.h.defs) and b in delta.b.calls.get(a, ())
