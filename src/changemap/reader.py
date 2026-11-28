"""Index a project's source files and link each call to the function it runs.

Only names are used; nothing is executed or imported. A call is *followed* when its target is
certain, *guessed* when only the method name points to one class, and *missed* when it may be
project code that could not be linked. Calls into libraries are not counted at all.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from changemap.readers import module_name
from changemap.readers.base import Call, Func, Record

# Method names of the built-in containers. `x.get()` on a receiver of unknown type is far more
# likely a dict than a project class, so these are never linked by name.
BUILTIN_METHODS = {n for t in (dict, list, str, set, bytes, tuple) for n in dir(t)}


@dataclass(frozen=True)
class Tally:
    """How the calls inside some functions were linked."""

    followed: int = 0
    guessed: int = 0
    missed: int = 0

    @property
    def total(self) -> int:
        return self.followed + self.guessed + self.missed

    def plus(self, other: Tally) -> Tally:
        return Tally(self.followed + other.followed, self.guessed + other.guessed, self.missed + other.missed)


class Index:
    """The functions of one commit and the calls between them."""

    def __init__(self, records: dict[str, Record]):
        """`records` maps the path of each readable, non-test Python file to its record."""
        self.paths: dict[str, str] = {}  # module -> path
        self.defs: dict[str, Func] = {}  # "module:Class.method" -> function
        self.by_module: dict[str, list[str]] = defaultdict(list)
        self.entries: dict[str, tuple[str, str]] = {}  # qual -> (kind, label)
        self.consts: dict[str, dict[str, str]] = {}  # module -> its named values
        self.calls: dict[str, set[str]] = defaultdict(set)
        self.ordered: dict[str, list[tuple[int, str]]] = defaultdict(list)  # callees in written order
        self.guessed: set[tuple[str, str]] = set()  # (caller, callee) linked by method name only
        self.missed: dict[str, list[str]] = defaultdict(list)
        self.tally: dict[str, Tally] = {}  # per function: how its calls were linked
        self._imports: dict[str, dict[str, str]] = {}
        self._emits: list[tuple[str, str, int]] = []
        for path in sorted(records):
            self._add(path, records[path])
        self._suffixes: dict[str, list[str]] = defaultdict(list)
        for mod in self.paths:
            parts = mod.split(".")
            for i in range(len(parts)):
                self._suffixes[".".join(parts[i:])].append(mod)
        self._link()

    def _add(self, path: str, record: Record) -> None:
        mod = module_name(path)
        self.paths[mod] = path
        self.consts[mod] = record.consts
        self._imports[mod] = record.imports
        for func in record.funcs:
            qual = f"{mod}:{func.qual}"
            self.defs[qual] = func
            self.by_module[mod].append(qual)
            if func.entry:
                self.entries[qual] = func.entry
        self._emits += [(f"{mod}:{q}", event, line) for q, event, line in record.emits]

    def tally_of(self, quals: set[str]) -> Tally:
        """The sum of the call tallies of these functions."""
        total = Tally()
        for qual in quals:
            total = total.plus(self.tally.get(qual, Tally()))
        return total

    def _modules(self, dotted: str) -> list[str]:
        """The project modules a dotted import name can mean, by matching its end."""
        return self._suffixes.get(dotted, [])

    def _find(self, dotted: str, name: str) -> str | None:
        """The function `name` in the project module `dotted` stands for."""
        for mod in self._modules(dotted):
            for qual in (f"{mod}:{name}", f"{mod}:{name}.__init__"):
                if qual in self.defs:
                    return qual
        return None

    def _link(self) -> None:
        methods: dict[str, list[str]] = defaultdict(list)
        for qual in self.defs:
            name = qual.split(":")[1]
            if "." in name and not name.endswith("__"):
                methods[name.rsplit(".", 1)[1]].append(qual)
        certain: set[tuple[str, str]] = set()
        for qual, func in self.defs.items():
            mod = qual.split(":")[0]
            followed = guessed = missed = 0
            for call in func.calls:
                found = self._target(mod, func, call, methods)
                if found is None:
                    continue  # a library, a builtin, or a local variable: not counted
                target, guess = found
                if target is None:
                    missed += 1
                    self.missed[qual].append(f"{call.base or '…'}.{call.name}()")
                    continue
                self.calls[qual].add(target)
                self.ordered[qual].append((call.line, target))
                if guess:
                    guessed += 1
                    self.guessed.add((qual, target))
                else:
                    followed += 1
                    certain.add((qual, target))
            self.tally[qual] = Tally(followed, guessed, missed)
        self.guessed -= certain  # a pair that is also called for certain is not a guess
        # Emitting an event runs its listeners: draw that as a call.
        listeners: dict[str, list[str]] = defaultdict(list)
        for qual, (kind, label) in self.entries.items():
            if kind == "event":
                listeners[label[len("event ") :]].append(qual)
        for qual, event, line in self._emits:
            for target in listeners.get(event, ()):
                self.calls[qual].add(target)
                self.ordered[qual].append((line, target))

    def _target(
        self, mod: str, func: Func, call: Call, methods: dict[str, list[str]]
    ) -> tuple[str | None, bool] | None:
        """(target, guessed) for a call; (None, False) if missed; None if it is not counted."""
        imports = self._imports[mod]
        name, base = call.name, call.base
        if call.kind == "name":
            for qual in (f"{mod}:{name}", f"{mod}:{name}.__init__"):
                if qual in self.defs:
                    return qual, False
            if name not in imports:
                return None
            target_mod, target_name = imports[name].split(":")
            if not self._modules(target_mod) or not target_name:
                return None
            found = self._find(target_mod, target_name)
            return (found, False) if found else None
        target = None
        if base == "self" and func.cls and f"{mod}:{func.cls}.{name}" in self.defs:
            target = f"{mod}:{func.cls}.{name}"
        elif base in imports:
            target_mod, target_name = imports[base].split(":")
            if not self._modules(target_mod):
                return None
            # `from pkg import mod` then mod.func(), `import pkg.mod`, or Class.method()
            target = self._find(f"{target_mod}.{target_name}" if target_name else target_mod, name) or (
                self._find(target_mod, f"{target_name}.{name}") if target_name else None
            )
        elif base in func.types:
            cls = func.types[base]
            if f"{mod}:{cls}.{name}" in self.defs:
                target = f"{mod}:{cls}.{name}"
            elif cls in imports:
                target_mod, target_name = imports[cls].split(":")
                target = self._find(target_mod, f"{target_name}.{name}") if target_name else None
        if target:
            return target, False
        # Receiver of unknown type: go by the method name if only one class has it.
        candidates = [] if name in BUILTIN_METHODS else methods.get(name, [])
        if not candidates:
            return None
        return (candidates[0], True) if len(candidates) == 1 else (None, False)
