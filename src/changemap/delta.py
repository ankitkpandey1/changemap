"""Compare two indexed commits and produce the data the page draws.

The shape of the result is the page's own data shape; see web/src/types.ts.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from changemap import flows, naming, readers
from changemap.reader import Index, Tally
from changemap.readers.base import Func
from changemap.snapshot import Snapshot

MAX_STEPS = 16  # a flow lists at most this many steps ...
MAX_DEPTH = 4  # ... and goes at most this deep into the calls
MAX_WALK = 5000  # calls followed while looking for the changed ones
FLOW_ORDER = ["moved", "added", "removed", "touched"]
LISTED_KINDS = ("route", "main", "command")  # entry points a person starts: listed when they reach changed code
MAX_USERS = 200  # the map names at most this many functions that use one changed variable; the count is exact
MAX_SHOWN = 80  # letters of a variable's first line that the map shows as what it was and is

READER_SCOPE = "Counted over the calls inside the functions this map draws: those it lists and the steps of its flows."

Data = dict[str, Any]
Pairs = dict[tuple[str, str], set[tuple[str, str]]]


def module_of(qual: str) -> str:
    return qual.split(":")[0]


def func_of(qual: str) -> str:
    return qual.split(":")[1]


def changed_modules(base: Snapshot, head: Snapshot) -> dict[str, str]:
    """Modules whose file differs between the commits, as {module: new | gone | changed}."""
    paths = set(base.source_paths()) | set(head.source_paths())
    status = {}
    for path in sorted(paths):
        if base.files.get(path) == head.files.get(path):
            continue
        before, now = base.index.names.get(path), head.index.names.get(path)
        if before and before == now:
            status[before] = "changed"
        else:  # a file that is new, deleted, or named differently now (it shares its name with another file)
            if before:
                status[before] = "gone"
            if now:
                status[now] = "new"
    return status


class Delta:
    """What changed between two commits, drawn as boxes (modules) and arrows (calls)."""

    def __init__(self, base: Snapshot, head: Snapshot):
        self.base, self.head = base, head
        self.b, self.h = base.index, head.index
        self.status = changed_modules(base, head)
        self.labels = naming.group_labels(self._display(m) for m in self.status)
        self.behind: dict[str, set[str]] = {}  # the untouched modules a package box stands for
        files = [p for m in self.status for p in self._paths(m)]
        for snap in (base, head):
            snap.load_text(files)
        # the variables that are new, deleted or set to something else: only these are drawn, with who uses them
        self.var_changed = {
            q
            for one, other in ((self.b, self.h), (self.h, self.b))
            for q, f in one.defs.items()
            if f.var and (q not in other.defs or other.defs[q].digest != f.digest)
        }
        self.uses_before: Pairs = defaultdict(set)  # the pairs behind an arrow that are uses of a variable
        self.uses_now: Pairs = defaultdict(set)
        (self.edges_before, self.guessed_before, self.refs_before) = self._function_edges(self.b, self.uses_before)
        (self.edges_now, self.guessed_now, self.refs_now) = self._function_edges(self.h, self.uses_now)
        every = set(self.edges_before) | set(self.edges_now)
        used = set(self.uses_before) | set(self.uses_now)  # kept: a use of a changed variable is what the map is for
        self.keys = sorted(
            (
                k
                for k in every
                if (k in self.edges_before) != (k in self.edges_now)
                or (k[0] in self.status and k[1] in self.status)
                or k in used
            ),
            key=lambda k: (self._order(k[0]), self._order(k[1])),
        )
        self.hidden = len(every) - len(self.keys)
        self.nodes = sorted({n for k in self.keys for n in k} | set(self.status), key=self._order)
        self.nid = {n: f"n{i}" for i, n in enumerate(self.nodes)}
        self.edge_id = {k: f"e{i}" for i, k in enumerate(self.keys)}
        self.flow_functions: set[str] = set()  # functions that appear as steps of a flow
        self.listed: set[tuple[bool, str]] = set()  # (exists now, qual) of each function the map lists

    def _paths(self, mod: str) -> list[str]:
        return [i.paths[mod] for i in (self.b, self.h) if mod in i.paths]

    def _order(self, node: str) -> str:
        """Boxes are numbered in the order of the names they show."""
        return self._display(node) if node in self.status else node

    def _display(self, mod: str) -> str:
        """The module's name on its box: a package's `__init__.py` shows as `pkg.__init__`."""
        return mod + ".__init__" if readers.is_package(self._paths(mod)[-1]) else mod

    def _package(self, mod: str) -> str:
        """The package a module sits in. A package's own `__init__.py` sits in that package."""
        return self._display(mod).rsplit(".", 1)[0]

    def node(self, mod: str) -> str:
        """The box a module is drawn in: itself if it changed, else its top-level package."""
        if mod in self.status:
            return mod
        box = "pkg:" + naming.top(mod)
        self.behind.setdefault(box, set()).add(mod)
        return box

    def _folder_of(self, box: str) -> str | None:
        """An untouched file that sits straight in a folder the map draws (`web/src/lens.ts`, beside
        changed files of `web`) goes inside that folder's box, not loose beside it."""
        labels = {naming.folder_label(mod) for mod in self.behind.get(box, ())}
        label = labels.pop() if len(labels) == 1 else None
        return label if label and label in set(self.labels.values()) else None

    def users(self, index: Index, variable: str) -> list[str]:
        """The functions and variables that use a changed variable on this side, at most MAX_USERS of them."""
        return sorted(index.used_by.get(variable, ()))[:MAX_USERS]

    def uses(self, index: Index, qual: str) -> list[tuple[int, str]]:
        """The changed variables a function uses on this side, each with the line of its first use."""
        return [(line, v) for line, v in index.read_order.get(qual, ()) if v in self.var_changed]

    def below(self, index: Index, qual: str) -> list[tuple[int, str]]:
        """What a function runs and which changed variables it uses, in the order they are written."""
        return sorted({*index.ordered.get(qual, ()), *self.uses(index, qual)})

    def _function_edges(
        self, index: Index, uses: Pairs
    ) -> tuple[dict[tuple[str, str], list[tuple[str, str]]], Pairs, Pairs]:
        """Calls between boxes, with the (caller, callee) function pairs behind each arrow, and which of those
        pairs were linked by method name only, and which only name the callee. A use of a changed variable is an
        arrow too, from the function to the variable; `uses` gets those pairs."""
        edges: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
        for variable in sorted(self.var_changed):
            mb = module_of(variable)
            for user in self.users(index, variable) if variable in index.defs else ():
                ma = module_of(user)
                if ma != mb and (na := self.node(ma)) != (nb := self.node(mb)):
                    pair = (func_of(user), func_of(variable))
                    edges[(na, nb)].append(pair)
                    uses[(na, nb)].add(pair)
        by_name: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
        named: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
        for caller, callees in index.calls.items():
            ma = module_of(caller)
            for callee in callees:
                mb = module_of(callee)
                if ma == mb or (ma not in self.status and mb not in self.status):
                    continue
                na, nb = self.node(ma), self.node(mb)
                if na != nb:
                    pair = (func_of(caller), func_of(callee))
                    edges[(na, nb)].append(pair)
                    if (caller, callee) in index.guessed:
                        by_name[(na, nb)].add(pair)
                    if (caller, callee) in index.refs:
                        named[(na, nb)].add(pair)
        return edges, by_name, named

    def _label(self, qual: str) -> str:
        return f"{naming.short(self._display(module_of(qual)))} · {func_of(qual)}"

    def _calls_of(self, index: Index, qual: str) -> list[str]:
        """What a function calls and the changed variables it uses; for a variable, the calls its value makes."""
        found = {*index.calls.get(qual, ()), *(v for _, v in self.uses(index, qual))}
        if (func := index.defs[qual]).var:
            found.update(self._value_calls(index, qual, func))
        return sorted(self._label(c) for c in found)

    def _value_calls(self, index: Index, qual: str, func: Func) -> set[str]:
        """The calls made on a variable's lines. They belong to the function that runs at load, which keeps them
        for linking; here they are also said of the variable, so that a changed call in a value is seen."""
        mod = module_of(qual)
        return {
            callee
            for q in index.by_module.get(mod, ())
            if not index.defs[q].var
            for line, callee in index.ordered.get(q, ())
            if func.start <= line <= func.end
        }

    def _first_line(self, snap: Snapshot, func: Func, path: str) -> str:
        """A variable as its file writes it: the first line that sets it, shortened."""
        text = (self._source(snap, func, path) or "").strip().split("\n")[0].strip()
        if not text:
            return func.display()
        return text if len(text) <= MAX_SHOWN else text[: MAX_SHOWN - 1] + "…"

    def _source(self, snap: Snapshot, func: Func, path: str) -> str | None:
        text = snap.text(path)
        if text is None:
            return None
        return "\n".join(text.split("\n")[func.start - 1 : func.end])

    def _module(self, mod: str, status: str, called_from_outside: set[str]) -> Data:
        b_paths, h_paths = self.b.paths.get(mod), self.h.paths.get(mod)
        before = {func_of(q): q for q in self.b.by_module.get(mod, ())}
        now = {func_of(q): q for q in self.h.by_module.get(mod, ())}
        fns = []
        for name in sorted(set(before) | set(now)):
            bq, hq = before.get(name), now.get(name)
            bf, hf = self.b.defs.get(bq or ""), self.h.defs.get(hq or "")
            # "" is the digest of the code run at load when every line of it is a variable's: those are listed
            bf, hf = (bf if bf and bf.digest else None), (hf if hf and hf.digest else None)
            if (bf and hf and bf.digest == hf.digest) or not (bf or hf):
                continue
            bq, hq = (bq if bf else None), (hq if hf else None)
            kind = "new" if not bf else "gone" if not hf else "sig" if bf.sig != hf.sig else "body"
            route = (self.h.entries.get(hq or "") or self.b.entries.get(bq or "") or (None, None))[1]
            side, qual = (self.h, hq) if hq else (self.b, bq or "")
            self.listed.add((bool(hq), qual))
            src_before = self._source(self.base, bf, b_paths or "") if bf else None
            src_now = self._source(self.head, hf, h_paths or "") if hf else None
            var = (hf or bf).var  # type: ignore[union-attr]
            fns.append(
                {
                    "name": name,
                    "kind": kind,
                    "route": route,
                    "main": bool(route)
                    or bq in called_from_outside
                    or hq in called_from_outside
                    or not name.split(".")[-1].startswith("_"),
                    "before": (self._first_line(self.base, bf, b_paths or "") if var else bf.display()) if bf else None,
                    "now": (self._first_line(self.head, hf, h_paths or "") if var else hf.display()) if hf else None,
                    "bline": bf.line if bf else None,
                    "hline": hf.line if hf else None,
                    "cb": self._calls_of(self.b, bq) if bq else [],
                    "ch": self._calls_of(self.h, hq) if hq else [],
                    "missed": sorted(set(side.missed.get(qual, []))),
                    "guessed": sorted(self._label(t) for t in side.calls.get(qual, ()) if (qual, t) in side.guessed),
                    "refs": sorted(self._label(t) for t in side.calls.get(qual, ()) if (qual, t) in side.refs),
                    "bstart": bf.start if bf and self.base.text(b_paths or "") is not None else None,
                    "bend": bf.end if bf and self.base.text(b_paths or "") is not None else None,
                    "hstart": hf.start if hf and self.head.text(h_paths or "") is not None else None,
                    "hend": hf.end if hf and self.head.text(h_paths or "") is not None else None,
                    "docs_only": readers.same_but_docs(h_paths or b_paths or "", src_before, src_now),
                    "lines": flows.count_lines(bf, hf, src_before, src_now),
                    **self._variables(bq, hq, var),
                }
            )
        # a reader that lists variables has none here: its values are in `fns`
        consts_before, consts_now = self.b.consts.get(mod, {}), self.h.consts.get(mod, {})
        return {
            "name": naming.short(self._display(mod)),
            "module": mod,
            "leaf": naming.leaf(self._display(mod)),
            "group": self.labels[self._display(mod)],
            "file": h_paths or b_paths,
            "status": status,
            "fns": fns,
            "file_before": self.base.text(b_paths) if b_paths else None,
            "file_now": self.head.text(h_paths) if h_paths else None,
            "consts": [[k, consts_now[k]] for k in sorted(set(consts_now) - set(consts_before))]
            if consts_before
            else [],
        }

    def _at(self, snap: Snapshot, variable: str) -> list[list[Any]]:
        """Where each user of a variable first uses it: the file, the line and what the line says."""
        users = self.users(snap.index, variable)
        paths = [snap.index.paths.get(module_of(u), "") for u in users]
        snap.load_text(sorted({p for p in paths if p}))
        out: list[list[Any]] = []
        for user, path in zip(users, paths, strict=True):
            line = next((n for n, v in snap.index.read_order.get(user, ()) if v == variable), 0)
            rows = (snap.text(path) or "").split("\n") if path and line else []
            text = rows[line - 1].strip() if 0 < line <= len(rows) else ""
            out.append([path, line, text if len(text) <= MAX_SHOWN else text[: MAX_SHOWN - 1] + "…"])
        return out

    def _variables(self, bq: str | None, hq: str | None, var: bool) -> Data:
        """What a listed function says about variables: the changed ones it uses, and for a variable, who uses it."""
        out: Data = {}
        if uses := sorted(
            {self._label(v) for index, q in ((self.b, bq), (self.h, hq)) if q for _, v in self.uses(index, q)}
        ):
            out["uses"] = uses
        if var:
            out["var"] = True
            out["used_before"] = [self._label(u) for u in self.users(self.b, bq)] if bq else []
            out["used_now"] = [self._label(u) for u in self.users(self.h, hq)] if hq else []
            out["at_before"] = self._at(self.base, bq) if bq else []
            out["at_now"] = self._at(self.head, hq) if hq else []
            out["users"] = [len(self.b.used_by.get(bq or "", ())), len(self.h.used_by.get(hq or "", ()))]
        return out

    def modules(self) -> Data:
        called_from_outside = {
            callee
            for index in (self.b, self.h)
            for caller, callees in index.calls.items()
            for callee in callees
            if module_of(caller) != module_of(callee)
        }
        mods: Data = {}
        for node in self.nodes:
            if node.startswith("pkg:"):
                name = node[4:]
                mods[self.nid[node]] = {
                    "name": name,
                    "leaf": name,
                    "group": self._folder_of(node),
                    "file": None,
                    "status": "other",
                    "fns": [],
                    "consts": [],
                }
            else:
                mods[self.nid[node]] = self._module(node, self.status[node], called_from_outside)
        return mods

    def links(self) -> Data:
        first = self._first_time_pairs()
        edges: Data = {}
        for key in self.keys:
            before, now = key in self.edges_before, key in self.edges_now
            edges[self.edge_id[key]] = {
                "a": self.nid[key[0]],
                "b": self.nid[key[1]],
                "when": "both" if before and now else "before" if before else "now",
                "first": key in first,
                "before": sorted(set(self.edges_before.get(key, []))),
                "now": sorted(set(self.edges_now.get(key, []))),
                "guessed": sorted(self.guessed_before.get(key, set()) | self.guessed_now.get(key, set())),
                "refs": sorted(self.refs_before.get(key, set()) | self.refs_now.get(key, set())),
                **(
                    {"uses": sorted(used)}
                    if (used := self.uses_before.get(key, set()) | self.uses_now.get(key, set()))
                    else {}
                ),
            }
        return edges

    def _first_time_pairs(self) -> set[tuple[str, str]]:
        """Arrows between packages that had no call between them before the change."""

        before = {
            (self._package(module_of(a)), self._package(module_of(b))) for a, bs in self.b.calls.items() for b in bs
        }
        return {
            (self.node(module_of(a)), self.node(module_of(b)))
            for a, bs in self.h.calls.items()
            for b in bs
            if module_of(a) in self.status
            and self._package(module_of(a)) != self._package(module_of(b))
            and (self._package(module_of(a)), self._package(module_of(b))) not in before
        }

    def _reach(self, index: Index, start: str) -> Data:
        """Boxes and arrows on the map that an entry point reaches, through the changed modules."""
        if start not in index.defs:
            return {"nodes": [], "edges": []}
        seen, stack = {start}, [start]
        nodes: set[str] = set()
        edges: set[str] = set()
        while stack:
            caller = stack.pop()
            na = self.node(module_of(caller))
            if na in self.nid:
                nodes.add(self.nid[na])
            if module_of(caller) not in self.status and caller != start:
                continue
            for callee in index.calls.get(caller, ()):
                nb = self.node(module_of(callee))
                if nb in self.nid:
                    nodes.add(self.nid[nb])
                    if (na, nb) in self.edge_id:
                        edges.add(self.edge_id[(na, nb)])
                if callee not in seen:
                    seen.add(callee)
                    stack.append(callee)
        return {"nodes": sorted(nodes), "edges": sorted(edges)}

    def routes(self) -> tuple[list[Any], list[Any], list[Any]]:
        """Entry points removed, added, and routes that now reach changed code."""

        def route(index: Index, qual: str) -> list[Any]:
            return [
                index.entries[qual][1],
                func_of(qual),
                self.nid.get(module_of(qual)),
                {"before": self._reach(self.b, qual), "now": self._reach(self.h, qual)},
            ]

        def order(rows: list[list[Any]]) -> list[list[Any]]:
            return sorted(rows, key=lambda r: r[:2])

        changed = {q for q in self.h.defs if q not in self.b.defs or self.h.defs[q].digest != self.b.defs[q].digest}
        gone = order([route(self.b, q) for q in self.b.entries if q not in self.h.entries])
        new = order([route(self.h, q) for q in self.h.entries if q not in self.b.entries])
        touched = order(
            [
                route(self.h, q)
                for q in self.h.entries
                if self.h.entries[q][0] in LISTED_KINDS
                and q in self.b.entries
                and (q in changed or self.h.calls.get(q, set()) & changed or self.h.reads.get(q, set()) & changed)
            ]
        )
        return gone, new, touched

    def _step(
        self, index: Index, other: Index, qual: str, depth: int, guessed: bool = False, named: bool = False
    ) -> Data:
        """One step of a flow: the function `qual` as `index` has it, compared with `other`."""
        mod = module_of(qual)
        box = self.node(mod)
        if qual not in other.defs:
            state = "only"
        else:
            state = "same" if other.defs[qual].digest == index.defs[qual].digest else "changed"
        step = {
            "id": qual,
            "m": self.nid.get(box),
            # a function of a file that was not edited says its file, not the package box it is drawn in
            "mod": naming.short(self._display(mod)),
            "fn": func_of(qual),
            "d": depth,
            "st": state,
        }
        if guessed:
            step["g"] = True
        if named:
            step["r"] = True
        if index.defs[qual].var:
            step["v"] = True
        return step

    def _steps(self, index: Index, other: Index, start: str) -> list[Data]:
        """What an entry point runs, in the order its calls are written. Depth first, each once.

        Past MAX_STEPS, the steps that are changed (and the calls that lead to them) are kept first,
        then the rest in written order: a command's first branches do not use up the room.
        """
        seen: dict[str, tuple[int, bool, bool, str]] = {}  # in walk order: depth, guessed, named, caller

        def walk(qual: str, depth: int, caller: str, guessed: bool = False, named: bool = False) -> None:
            if qual in seen or len(seen) >= MAX_WALK or depth > MAX_DEPTH:
                return
            seen[qual] = (depth, guessed, named, caller)
            for _, callee in self.below(index, qual):
                walk(callee, depth + 1, qual, (qual, callee) in index.guessed, (qual, callee) in index.refs)

        walk(start, 0, "")
        keep = list(seen)
        if len(keep) > MAX_STEPS:
            mine = {q for q in seen if q not in other.defs or other.defs[q].digest != index.defs[q].digest}
            for q in sorted(mine):  # the calls that lead to a changed step
                while q := seen[q][3]:
                    mine.add(q)
            wanted = [q for q in seen if q in mine][: 3 * MAX_STEPS]
            for q in seen:
                if len(wanted) >= MAX_STEPS:
                    break
                if q not in wanted and (not seen[q][3] or seen[q][3] in wanted):
                    wanted.append(q)
            keep = [q for q in seen if q in set(wanted)]
        out = []
        for qual in keep:
            depth, guessed, named, _ = seen[qual]
            self.flow_functions.add(qual)
            out.append(self._step(index, other, qual, depth, guessed, named))
        return out

    def _flow_keys(self, index: Index) -> dict[str, str]:
        """The entry points of a commit by label. Two entry points that share a label (`main` of two programs,
        a route that two servers each handle) get the module: "main · app.cli"."""
        count = Counter(label for _, label in index.entries.values())
        return {
            label if count[label] == 1 else f"{label} · {naming.short(self._display(module_of(q)))}": q
            for q, (_, label) in index.entries.items()
        }

    def flows(self) -> list[Data]:
        """Entry points the change adds, removes, moves or reaches into, with steps before and now."""
        before, now = self._flow_keys(self.b), self._flow_keys(self.h)
        out = []
        for label in sorted(set(before) | set(now)):
            b, h = before.get(label), now.get(label)
            steps_before = self._steps(self.b, self.h, b) if b else []
            steps_now = self._steps(self.h, self.b, h) if h else []
            state = "added" if not b else "removed" if not h else "moved" if b != h else "touched"
            if state == "touched" and all(s["st"] == "same" for s in steps_before + steps_now):
                continue
            kind = (self.h.entries.get(h or "") or self.b.entries[b or ""])[0]
            out.append({"label": label, "kind": kind, "state": state, "before": steps_before, "now": steps_now})
        return sorted(out, key=lambda f: (FLOW_ORDER.index(f["state"]), -len(f["before"]) - len(f["now"]), f["label"]))

    def reader_totals(self) -> Tally:
        """How the calls were linked, counting only calls made by the functions the map draws.

        Those are the functions it lists (new, changed or deleted ones of the changed modules) and the
        steps of its flows; call `modules()` and `flows()` first. A function that exists now is counted
        as it is now; a deleted one as it was before. Unchanged functions that the map does not draw are
        not counted, so followed + guessed + missed is the number of counted calls inside the drawn ones.
        """
        total = Tally()
        drawn = self.listed | {(qual in self.h.defs, qual) for qual in self.flow_functions}
        for now, qual in drawn:
            total = total.plus((self.h if now else self.b).tally.get(qual, Tally()))
        return total


def build(
    base: Snapshot,
    head: Snapshot,
    title: str,
    repo_url: str,
    skipped: list[dict[str, str]] | None = None,
    agent: flows.Agent | None = None,
) -> Data:
    """The data the page draws for the change from `base` to `head`.

    `skipped` lists the source files that were not read, each as {path, why}; it is only added when there are some.
    `agent` is the flows an agent wrote (see flows.py); they are checked and put before the computed ones.
    """
    delta = Delta(base, head)
    mods = delta.modules()  # first: it lists the functions the totals count
    edges = delta.links()
    gone, new, touched = delta.routes()
    entry = delta.flows()
    totals = delta.reader_totals()
    data: Data = {
        "mods": mods,
        "edges": edges,
        "gone_routes": gone,
        "new_routes": new,
        "touched_routes": touched,
        "repo": repo_url,
        "bsha": base.sha,
        "hsha": head.sha,
        "hidden": delta.hidden,
        "reader": {
            "scope": READER_SCOPE,
            "followed": totals.followed,
            "guessed": totals.guessed,
            "missed": totals.missed,
            "refs": totals.refs,
            "languages": [
                r.language for r in readers.READERS if r.language in {*base.index.languages, *head.index.languages}
            ],
        },
        "counts": {k: sum(1 for v in delta.status.values() if v == k) for k in ("new", "gone", "changed")},
        "title": title,
        **flows.arrange(delta, mods, entry, agent),
    }
    if skipped:
        data["skipped"] = skipped
    if not delta.status:
        same = bool(data["bsha"]) and data["bsha"] == data["hsha"]
        data["notice"] = (
            "Both names are the same commit, so there is nothing to compare. Give two different commits."
            if same
            else "No source files changed between these two commits."
            if base.source_paths() or head.source_paths()
            else f"No source files were found. changemap reads {readers.languages()} so far."
        )
    return data
