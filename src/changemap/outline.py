"""A short plain-text outline of the flows, for an agent that cannot read the whole data file.

Names and counts only, no source text. It is a function of the data alone, so the same data gives the
same bytes. `skills/changemap/references/flows-file.md` says how an agent reads it and answers.
"""

from __future__ import annotations

import re
import sys
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

Data = dict[str, Any]
CAP = 60_000  # bytes; past this the flows and functions with the fewest changed lines are left out
MAX_CALLS = 8  # calls not followed listed for one function
MAX_NOTES = 20
MAX_COMMITS = 40  # commit subjects listed
ABOUT_CHARS = 500
MAX_PATHS = 6  # files named for one kind of other change

LEGEND = """\
changemap outline
An id is MODULE:NAME, written in full wherever it appears.
Marks: + new  - deleted  ~ changed  = not changed. Fields are separated by two spaces.
`commits` are the author's own subjects. `other` lines are changed files the map does not draw (`names N`: how many
changed functions a test file uses by name).
A part is named `place: start` (`report, budget: run`). `N separate edits` is changed functions of one file that
do not call each other. A part with `shared by N parts` is code several parts call;
`uses` names the shared parts it calls;
`parts` names the parts a big part was cut into, and `of` is the part a part was cut from (its steps appear in both).
A step is indented one space per level of calls. A changed function has its line `:N` in its module's file
(the `files` lines say which), its changed lines, and `?name ...`: calls inside it the reader could not follow;
a hop to or from such a call may be missing. `(not found)` on a step: the flow says the step before calls it,
and the map has no such call.
A step with `var` is a changed variable, not a function: the step above it reads or writes it, and `was` and `now`
are the line that sets it. The `Variables` part lists each remaining changed variable under the functions that use it.
To name your own flows, write {"flows": [{"title": "...", "why": "...", "skim": false, "functions": ["MODULE:NAME"]}]}:
`functions` groups changed functions (any order; the tool orders them by the real calls). Use `steps` instead only
for a chain you know runs in that order; a hop the map has no call for is shown as claimed.
and run again with --flows FILE."""


class Fn(NamedTuple):
    id: str
    module: str
    mark: str
    file: str
    line: int
    added: int
    removed: int
    calls: list[str]
    var: str = ""  # for a variable: its line before and now


class Seen(NamedTuple):
    """What the text so far has described: function ids, and the file of each module named."""

    ids: set[str]
    files: dict[str, str]


class Block(NamedTuple):
    """A piece of the outline that can be left out: a flow, or the functions of one module."""

    weight: int  # changed lines
    funcs: int  # functions it holds, or 1 for a flow
    text: Callable[[Seen], list[str]]


def write(data: Data, out: Path) -> None:
    """Write the outline to `out`; `-` is standard output."""
    text = render(data)
    if str(out) == "-":
        sys.stdout.write(text)
    else:
        out.write_bytes(text.encode("utf-8"))


def render(data: Data) -> str:
    """The outline of `data`: about CAP bytes at most; the flows and functions with most changed lines come first."""
    if data.get("plan") and not data.get("built"):
        return _plan(data)
    info = _functions(data)
    flows: list[Data] = data.get("flows", [])
    sections: list[tuple[str, list[Block]]] = [
        ("", [_flow_block(n, flow, info) for n, flow in enumerate(flows, 1)]),
        (
            "in no flow (changed functions with no changed neighbour and none in their file, off every entry flow)",
            _module_blocks([info[i] for i in data.get("loose", ()) if i in info], True),
        ),
    ]
    if "unclaimed" in data:
        title = "on no flow of the agent (changed functions its flows file has not named)"
        sections.append((title, _module_blocks([info[i] for i in data["unclaimed"] if i in info], False)))
    head = "\n".join([_head(data, info, flows), *_about(data), *_other(data)])
    tail = [f"note: {n}" for n in data.get("flow_notes", ())[:MAX_NOTES]]
    room = CAP - sum(_size(line) for line in [head, *tail]) - 300
    keep = _choose([b for _, blocks in sections for b in blocks], room)
    seen = Seen(set(), {})
    body: list[str] = []
    left = [0, 0]  # flows, then functions in no flow
    index = 0
    for n, (title, blocks) in enumerate(sections):
        text: list[str] = []
        for block in blocks:
            if index in keep:
                text += _fit(block.text(seen), keep[index])
            else:
                left[n > 0] += block.funcs
            index += 1
        if text:
            body += ([title] if title else []) + text
    out = [head, *(f"files  {m}  {f}" for m, f in sorted(seen.files.items())), *body, *tail]
    if any(left):
        out.append(
            f"Left out to stay under {CAP / 1000:g} KB, those with the fewest changed lines: "
            f"{left[0]} flow(s) and {left[1]} function(s) in no flow. The page and --json have everything."
        )
    return "\n".join(out) + "\n"


PLAN_LEGEND = """\
changemap outline of a plan
This is the plan as changemap read it, on today's code. Nothing here is built yet.
An id is PATH:NAME, as the plan file writes it.
Marks: + to add  - to delete  ~ to change  = in today's code, not changed by the plan.
A part lists its functions in the order they run, indented one space per level of planned calls.
A planned function has what the plan says it does after its id, the first time it appears."""
PLAN_VARIABLES = "A line with `var` is a planned variable, not a function: `now` is the line that sets it."
PLAN_WORDS = {"+": "to add", "~": "to change", "-": "to delete"}


def _plan(data: Data) -> str:
    """The outline of a plan drawn on today's code: its parts and functions, by the ids the plan file uses."""
    marks = {"new": "+", "gone": "-"}
    files: dict[str, str] = {}
    fns: dict[str, tuple[str, str, str]] = {}  # the page's id: the plan's id, mark, what it does
    variables: set[str] = set()  # the page's ids that are planned variables
    for mod in data.get("mods", {}).values():
        if "module" not in mod:
            continue
        path = mod["file"] or mod["module"]
        if mod.get("planned"):
            files[path] = {"new": "+", "gone": "-", "deleted": "-"}.get(mod.get("status", ""), "~")
        for fn in mod["fns"]:
            does = " ".join(str(fn.get("does") or "").split())
            if fn.get("var"):
                variables.add(f"{mod['module']}:{fn['name']}")
                does = " ".join([f"now `{fn['now']}`"] * bool(fn.get("now")) + [does] * bool(does))
            fns[f"{mod['module']}:{fn['name']}"] = (f"{path}:{fn['name']}", marks.get(fn["kind"], "~"), does)
    plan = data["plan"]
    flows: list[Data] = data.get("flows", [])
    count = {mark: sum(1 for i, f in fns.items() if f[1] == mark and i not in variables) for mark in "+~-"}
    kinds = {mark: sum(1 for m in files.values() if m == mark) for mark in "+~-"}
    title = " ".join(str(data.get("title", "")).split())
    out = [
        PLAN_LEGEND,
        f"plan: {title}  (drawn on {str(data.get('bsha', ''))[:7]}, round {(plan.get('round') or {}).get('n', 1)})",
        "files: " + ", ".join(f"{kinds[m]} {PLAN_WORDS[m]}" for m in "+~-"),
        "functions: "
        + ", ".join(f"{count[m]} {PLAN_WORDS[m]}" for m in "+~-")
        + f", {len(data.get('loose', ()))} in no part",
        f"parts: {len(flows)}, numbered as the page shows them",
    ]
    if variables:
        mine = {mark: sum(1 for i in variables if fns[i][1] == mark) for mark in "+~-"}
        out.insert(1, PLAN_VARIABLES)
        out.insert(5, "variables: " + ", ".join(f"{mine[m]} {PLAN_WORDS[m]}" for m in "+~-"))
    seen: set[str] = set()

    def line(ident: str, depth: int) -> str:
        if ident not in fns:
            mod, _, name = ident.partition(":")
            path = next((m["file"] for m in data["mods"].values() if m.get("module") == mod and m.get("file")), mod)
            return " " * (depth + 1) + f"={path}:{name}"
        written, mark, does = fns[ident]
        first = ident not in seen
        seen.add(ident)
        tag = "  var" if ident in variables else ""
        return " " * (depth + 1) + f"{mark}{written}{tag}" + (f"  {does}" if first and does else "")

    for n, flow in enumerate(flows, 1):
        tags = "  [skim]" if flow.get("skim") else ""
        derived = "  (made by changemap from the build steps; the plan names no parts)" if flow.get("derived") else ""
        out.append(f"{n}  {flow['label']}{tags}{derived}")
        steps: list[Data] = list(flow["now"])
        now = {s["id"] for s in steps}
        steps += [s for s in flow["before"] if s["id"] not in now]
        out += [line(s["id"], s["d"]) for s in steps]
    loose = [i for i in data.get("loose", ()) if i in fns]
    if loose:
        out.append("in no part (planned functions that no part names)")
        out += [line(i, 0) for i in loose]
    empty = sorted(path for path, mark in files.items() if not any(f[0].startswith(f"{path}:") for f in fns.values()))
    if empty:
        out.append("files with no planned function")
        out += [f" {files[path]}{path}" for path in empty]
    for entry in plan.get("entries", ()):
        out.append(f"entry  {entry.get('status', '')}  {entry.get('kind', '')}  {entry.get('label', '')}")
    return "\n".join(_fit(out, CAP)) + "\n"


def _size(text: str) -> int:
    return len(text.encode("utf-8")) + 1


def _choose(blocks: list[Block], room: int) -> dict[int, int]:
    """The blocks to keep, most changed lines first, as many as fit; each with the bytes it may use.

    A block too big for what is left is cut short, but only when nothing else was kept yet.
    """
    keep: dict[int, int] = {}
    for i in sorted(range(len(blocks)), key=lambda i: (-blocks[i].weight, i)):
        seen = Seen(set(), {})
        size = sum(_size(line) for line in blocks[i].text(seen))
        size += sum(_size(f"files  {m}  {f}") for m, f in seen.files.items())
        if size <= room:
            keep[i] = room
            room -= size
        elif not keep:
            keep[i] = room
            room = 0
    return keep


def _fit(lines: list[str], room: int) -> list[str]:
    """The lines, cut short with one plain line when they do not fit in `room` bytes."""
    if sum(_size(line) for line in lines) <= room:
        return lines
    out: list[str] = []
    for line in lines:
        room -= _size(line)
        if room < 100:
            break
        out.append(line)
    return [*out, f" ... {len(lines) - len(out)} more lines left out"]


def _functions(data: Data) -> dict[str, Fn]:
    """The changed functions by id. Functions with only comments changed are left out."""
    out: dict[str, Fn] = {}
    marks = {"new": "+", "gone": "-"}
    for mod in data.get("mods", {}).values():
        if "module" not in mod:
            continue
        for fn in mod["fns"]:
            if fn.get("docs_only"):
                continue
            ident = f"{mod['module']}:{fn['name']}"
            added, removed = fn.get("lines", [0, 0])
            line = fn["hline"] or fn["bline"] or 0
            calls = _not_followed(fn.get("missed", []))
            mark = marks.get(fn["kind"], "~")
            var = ""
            if fn.get("var"):
                sides = [f"{word} `{fn[key]}`" for word, key in (("was", "before"), ("now", "now")) if fn.get(key)]
                var = "var  " + "  ".join(sides)
            out[ident] = Fn(ident, mod["module"], mark, mod["file"] or "", line, added, removed, calls, var)
    return out


def _not_followed(missed: list[str]) -> list[str]:
    """Names of the calls that were not followed: `self.db.get()` is `get`."""
    return sorted({re.split(r"\.|->", m.removesuffix("()"))[-1] for m in missed})


def _head(data: Data, info: dict[str, Fn], flows: list[Data]) -> str:
    marks = [f.mark for f in info.values() if not f.var]
    values = [f.mark for f in info.values() if f.var]
    added, removed = sum(f.added for f in info.values()), sum(f.removed for f in info.values())
    mine = sum(1 for f in flows if f.get("by") == "agent")
    kinds = [f"{n} {name}" for n, name in ((len(flows) - mine, "computed"), (mine, "by the agent")) if n]
    counts = data.get("counts", {})
    reader = data.get("reader", {})
    title = " ".join(str(data.get("title", "")).split())
    return "\n".join(
        [
            LEGEND,
            f"change: {title}  ({str(data.get('bsha', ''))[:7]} to {str(data.get('hsha', ''))[:7]})",
            f"modules: {counts.get('changed', 0)} changed, {counts.get('new', 0)} new, {counts.get('gone', 0)} deleted",
            f"functions: {len(marks)} changed ({marks.count('+')} new, {marks.count('~')} changed, "
            f"{marks.count('-')} deleted), +{added} -{removed} lines, {len(data.get('loose', ()))} in no flow",
            *(
                [
                    f"variables: {len(values)} changed ({values.count('+')} new, {values.count('~')} changed, "
                    f"{values.count('-')} deleted), their lines are counted above"
                ]
                if values
                else []
            ),
            f"flows: {len(flows)}" + (f" ({', '.join(kinds)})" if kinds else "") + ", numbered as the page shows them",
            f"calls: {reader.get('followed', 0)} followed, {reader.get('guessed', 0)} by method name only, "
            f"{reader.get('missed', 0)} not followed",
        ]
    )


def _about(data: Data) -> list[str]:
    """What the author wrote: the description when there is one, then each commit subject, oldest first."""
    out: list[str] = []
    if data.get("about"):
        text = " ".join(str(data["about"]).split())
        out.append(f"description: {text[:ABOUT_CHARS]}{' ...' if len(text) > ABOUT_CHARS else ''}")
    commits = data.get("commits", [])
    if commits:
        more = data.get("commits_more", 0)
        out.append(f"commits: {len(commits) + more}, oldest first")
        out += [f"  {c['id']}  {' '.join(c['subject'].split())[:100]}" for c in commits[:MAX_COMMITS]]
        if len(commits) + more > MAX_COMMITS:
            out.append(f"  ... {len(commits) + more - MAX_COMMITS} more")
    return out


def _other(data: Data) -> list[str]:
    """Changed files the map does not draw, a line per kind. A test file says how many changed functions it names."""
    by_kind: dict[str, list[Data]] = defaultdict(list)
    for row in data.get("other", []):
        by_kind[row["kind"]].append(row)
    out: list[str] = []
    for kind in sorted(by_kind):
        rows = by_kind[kind]
        shown = [f"{r['path']}{_named(r)}" for r in rows[:MAX_PATHS]]
        more = f" ... {len(rows) - MAX_PATHS} more" if len(rows) > MAX_PATHS else ""
        known = [r["lines"] for r in rows if "lines" in r]
        counted = f"  +{sum(n[0] for n in known)} -{sum(n[1] for n in known)}" if known else ""
        out.append(f"other  {kind}  {len(rows)} files{counted}  {', '.join(shown)}{more}")
    if data.get("other_more"):
        out.append(f"other  {data['other_more']} more files not listed")
    return out


def _named(row: Data) -> str:
    if "names" not in row:
        return ""
    return f" (names {len(row['names'])}{'+' if row.get('names_more') else ''})" if row["names"] else " (names none)"


def _detail(fn: Fn, seen: Seen) -> str:
    """A changed function's line: mark, id, its line in the file, changed lines, calls not followed."""
    seen.files[fn.module] = fn.file
    text = f"{fn.mark}{fn.id}  :{fn.line}  +{fn.added} -{fn.removed}"
    if fn.var:
        text += f"  {fn.var}"
    if fn.calls:
        more = f" +{len(fn.calls) - MAX_CALLS} more" if len(fn.calls) > MAX_CALLS else ""
        text += "  ?" + " ".join(fn.calls[:MAX_CALLS]) + more
    return text


def _flow_block(n: int, flow: Data, info: dict[str, Fn]) -> Block:
    tags = [flow["kind"] if flow.get("by") != "agent" else "agent"]
    tags += [t for t in ("skim", "covered") if flow.get(t)]
    spans = flow.get("spans", [])
    lines = flow.get("lines", [0, 0])
    head = f"{n}  {flow['label']}  [{' '.join(tags)}]  {flow.get('changed', 0)} changed +{lines[0]} -{lines[1]}"
    head += f"  in {', '.join(spans[:4])}{' ...' if len(spans) > 4 else ''}" if spans else ""
    head += f"  reached from {flow['reached']} other places" if flow.get("reached") else ""
    head += f"  not in the map: {', '.join(flow['unknown'])}" if flow.get("unknown") else ""
    head += f"  shared by {flow['shared']} parts" if flow.get("shared") else ""
    head += f"  uses: {_names(flow['uses'])}" if flow.get("uses") else ""
    head += f"  of: {flow['of']}" if flow.get("of") else ""
    head += f"  parts: {_names(flow['parts'])}" if flow.get("parts") else ""
    steps: list[Data] = list(flow["now"])
    now = {s["id"] for s in steps}
    steps += [s for s in flow["before"] if s["id"] not in now]

    def text(seen: Seen) -> list[str]:
        out = [head]
        for s in steps:
            fn = info.get(s["id"])
            if fn is None:
                line = f"={s['id']}"
            elif s["id"] in seen.ids:
                line = f"{fn.mark}{s['id']}" + ("  var" if fn.var else "")
            else:
                seen.ids.add(s["id"])
                line = _detail(fn, seen)
            out.append(" " * (s["d"] + 1) + line + ("  (not found)" if s.get("claimed") else ""))
        return out

    return Block(lines[0] + lines[1], 1, text)


def _names(labels: list[str]) -> str:
    """Part names, the first few; the page and --json have the rest."""
    return ", ".join(labels[:6]) + (f" ... {len(labels)} in all" if len(labels) > 6 else "")


def _module_blocks(fns: list[Fn], with_line: bool) -> list[Block]:
    """One block per module: its functions, with details when `with_line`, else only their marks and ids."""
    by_module: dict[str, list[Fn]] = defaultdict(list)
    for fn in fns:
        by_module[fn.module].append(fn)

    def block(group: list[Fn]) -> Block:
        def text(seen: Seen) -> list[str]:
            if with_line:
                return [_detail(f, seen) for f in group]
            return [f"{f.mark}{f.id}" for f in group]

        return Block(sum(f.added + f.removed for f in group), len(group), text)

    return [block(by_module[module]) for module in sorted(by_module)]
