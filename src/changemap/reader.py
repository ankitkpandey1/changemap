"""Index a project's source files and link each call to the function it runs.

Only names are used; nothing is executed or imported. A call is *followed* when its target is
certain, *guessed* when only the method name points to one class, and *missed* when it may be
project code that could not be linked. Calls into libraries are not counted at all.

The rules know no language. What a language does is said by its reader, in the record: a constructor
is a flagged function; a class has members, parents and a module; an import is a module and a name,
or a star (`"module:*"`) that makes every name of the module visible. Names are looked up in this
order: the module itself; what it imports; what its star imports make visible, followed from module
to module and including the modules that include or implement them (a header's source). A name that
more than one module offers is never followed. Calls are linked within one language, except where a
reader names another on purpose: a star import, a `route` call, a `module` call.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from changemap import readers
from changemap.readers.base import ANY_METHOD, MODULE, Call, Func, Record

ANY_METHODS = {ANY_METHOD, "ALL", "ROUTE", "*"}
MAX_DEPTH = 8  # parents followed, and re-exports
Ty = tuple[str, str, int]  # (module, class as that module names it, wrapper layers); "" is a library's class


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
        """`records` maps the path of each readable, non-test source file to its record."""
        self.names = readers.module_names(records)  # path -> module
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
        self._lang: dict[str, str] = {}  # module -> language
        self._home_of: dict[tuple[str, str], list[tuple[str, str]] | None] = {}
        self._method_of: dict[tuple[str, str, str], str | None] = {}
        self._exact: dict[str, bool] = {}  # module -> are the types its language writes exact
        self._builtins: dict[str, frozenset[str]] = {}  # module -> the method names its language's objects all have
        self._emits: list[tuple[str, str, int]] = []
        self._named: dict[str, str] = {}  # "module:name" -> qual; a class's constructor is found by the class name
        self._where: dict[str, list[str]] = defaultdict(list)  # name -> modules that offer it
        self._classes: dict[str, list[str]] = defaultdict(list)  # class -> modules that declare it
        self._declared: dict[str, list[str]] = defaultdict(list)  # module -> the classes it declares
        self._members: dict[str, dict[str, dict[str, str]]] = {}  # module -> class -> member -> class
        self._bases: dict[str, dict[str, list[str]]] = {}  # module -> class -> parents
        self._registered: list[tuple[str, str, str, Call]] = []
        for path in sorted(records):
            self._add(path, records[path])
        self._suffixes: dict[str, list[str]] = defaultdict(list)
        self._within: dict[str, list[str]] = defaultdict(list)  # a folder -> the modules directly in it
        for mod in self.paths:
            parts = mod.split(".")
            for i in range(len(parts)):
                self._suffixes[".".join(parts[i:])].append(mod)
                if i < len(parts) - 1:
                    self._within[".".join(parts[i:-1])].append(mod)
        self._stars: dict[str, list[str]] = {}
        self._included_by: dict[str, list[str]] = defaultdict(list)
        for mod, imports in self._imports.items():
            targets = []
            for value in imports.values():
                if value.endswith(":*") and (found := self._star(value[:-2])):
                    targets += [m for m in found if m != mod]
            self._stars[mod] = list(dict.fromkeys(targets))
            for target in self._stars[mod]:
                self._included_by[target].append(mod)
        self._extended: dict[tuple[str, str], list[str]] = defaultdict(list)  # (module, class) -> files adding methods
        for mod, classes in self._declared.items():
            for cls in classes:
                if imported := self._imports[mod].get(cls):  # a file that imports the class it gives methods to
                    for m, c in self._reached(self._modules(imported.rpartition(":")[0], mod), cls):
                        if m != mod and m in self._classes.get(c, ()):
                            self._extended[(m, c)].append(mod)
        self._closures: dict[str, frozenset[str]] = {}
        self._sights: dict[str, frozenset[str]] = {}
        self._routes: dict[tuple[str, str], list[str]] = defaultdict(list)
        self._link()

    def _add(self, path: str, record: Record) -> None:
        mod = self.names[path]
        reader = readers.for_path(path)
        self.paths[mod] = path
        self._lang[mod] = reader.language if reader else ""
        self._builtins[mod] = reader.builtins if reader else frozenset()
        self._exact[mod] = reader.exact_types if reader else False
        self.consts[mod] = record.consts
        self._imports[mod] = record.imports
        self._members[mod] = record.members
        self._bases[mod] = record.bases
        for cls in {*record.members, *record.bases}:
            self._declare(mod, cls)
        for func in record.funcs:
            qual = f"{mod}:{func.qual}"
            self.defs[qual] = func
            self.by_module[mod].append(qual)
            self._named[qual] = qual
            self._where[func.qual].append(mod)
            if func.cls:
                self._declare(mod, func.cls)
            if func.entry:
                self.entries[qual] = func.entry
        for func in record.funcs:  # the constructor of a class is the function a call to the class runs
            for key in {func.cls, (func.cls or "").rsplit(".", 1)[-1]} if func.ctor else ():
                if key and f"{mod}:{key}" not in self._named:
                    self._named[f"{mod}:{key}"] = f"{mod}:{func.qual}"
                    self._where[key].append(mod)
        self._emits += [(f"{mod}:{q}", event, line) for q, event, line in record.emits]
        self._registered += [(mod, kind, label, call) for kind, label, call in record.routes]

    def _declare(self, mod: str, cls: str) -> None:
        for key in {cls, cls.rsplit(".", 1)[-1]}:
            if mod not in self._classes[key]:
                self._classes[key].append(mod)
                self._declared[mod].append(key)

    @property
    def languages(self) -> set[str]:
        """The languages of the files in this index."""
        return set(self._lang.values())

    def tally_of(self, quals: set[str]) -> Tally:
        """The sum of the call tallies of these functions."""
        total = Tally()
        for qual in quals:
            total = total.plus(self.tally.get(qual, Tally()))
        return total

    # ---- where names are found

    def _modules(self, dotted: str, mod: str | None = None) -> list[str]:
        """The project modules an import can mean. "/a.b" is exactly the module a.b; "a.b" is any module that
        ends so. With `mod`, only the modules in the same language."""
        if dotted.startswith("/"):
            found = [dotted[1:]] if dotted[1:] in self.paths else []
        else:
            found = self._suffixes.get(dotted, [])
        return [m for m in found if self._lang[m] == self._lang[mod]] if mod else found

    def _star(self, dotted: str) -> list[str]:
        """The modules a star import makes visible: the module itself, or else the modules in that folder."""
        found = self._modules(dotted)
        return found or ([] if dotted.startswith("/") else self._within.get(dotted, []))

    def _closure(self, mod: str) -> frozenset[str]:
        """The module and every module its star imports reach, one star after another."""
        found = self._closures.get(mod)
        if found is None:
            seen, stack = {mod}, [mod]
            while stack:
                for target in self._stars.get(stack.pop(), ()):
                    if target not in seen:
                        seen.add(target)
                        stack.append(target)
            found = self._closures[mod] = frozenset(seen)
        return found

    def _sight(self, mod: str) -> frozenset[str]:
        """The modules whose names `mod` sees: those its stars reach, and those that include or implement them."""
        found = self._sights.get(mod)
        if found is None:
            reach = set(self._closure(mod))
            for target in self._closure(mod):
                reach.update(self._included_by.get(target, ()))
            found = self._sights[mod] = frozenset(reach)
        return found

    def _join(self, module: str, name: str) -> str:
        return module + name if module.endswith("/") else f"{module}.{name}"

    def _offered(self, mod: str, key: str, implementers: bool = True) -> list[str]:
        """The functions named `key` in the modules that `mod` sees through star imports."""
        sight = self._sight(mod) if implementers else self._closure(mod)
        return [self._named[f"{m}:{key}"] for m in self._where.get(key, ()) if m in sight]

    def _exported(self, modules: list[str], name: str, local: str, depth: int = 0) -> str | None:
        """What module(s) offer under `name`: a function of its own, or one it re-exports through a star import.

        An import of the default export that finds none is the function the importer named."""
        for want in (name, local) if name == "default" else (name,):
            for mod in modules:
                if (qual := self._named.get(f"{mod}:{want}")) is not None:
                    return qual
            if depth < MAX_DEPTH:
                for mod in modules:
                    found = self._offered(mod, want, implementers=False)
                    if len(found) == 1:
                        return found[0]
                    if (again := self._imports[mod].get(want)) and mod not in self._modules(again.rpartition(":")[0]):
                        module, _, member = again.rpartition(":")  # `pub use a::f;` offers a's f
                        if member and (qual := self._exported(self._modules(module, mod), member, want, depth + 1)):
                            return qual
        return None

    # ---- classes

    def _homes(self, mod: str, cls: str) -> list[tuple[str, str]] | None:
        """(module, class there) for each place the class `cls` is meant in `mod`; None for a library class.

        A class is also in the modules that give it methods and import it (Rust's `impl Type` in another file)."""
        key = (mod, cls)
        if key not in self._home_of:
            self._home_of[key] = self._find_homes(mod, cls)
        return self._home_of[key]

    def _find_homes(self, mod: str, cls: str) -> list[tuple[str, str]] | None:
        found: list[tuple[str, str]] = []
        if mod in self._classes.get(cls, ()):  # and the files it is declared or defined in beside this one
            found = [(mod, cls), *((m, cls) for m in self._classes[cls] if m != mod and m in self._sight(mod))]
        imported = self._imports[mod].get(cls)
        if imported:
            module, _, name = imported.rpartition(":")
            there = self._modules(module, mod)
            if not there and not found:
                return None
            found += self._reached(there, name if name and name != "default" else cls)
        elif not found:
            sight = self._sight(mod)
            found = [(m, cls) for m in self._classes.get(cls, ()) if m in sight]
            if not found:
                return None if self._exact[mod] else []  # a type nobody here declares: a library's, if exact
        return list(dict.fromkeys(found + [(b, c) for m, c in found for b in self._extended.get((m, c), ())]))

    def _reached(self, modules: list[str], name: str, depth: int = 0) -> list[tuple[str, str]]:
        """Where the class `name` is, in these modules or in the modules they re-export it from."""
        found = []
        for m in modules:
            if m in self._classes.get(name, ()) or depth >= MAX_DEPTH or not (again := self._imports[m].get(name)):
                if m in self._classes.get(name, ()) or not self._exact[m]:  # in an exact language, no class is no home
                    found.append((m, name))
                continue
            module, _, member = again.rpartition(":")  # `pub use a::Type;`
            found += self._reached(self._modules(module, m), member or name, depth + 1) or [(m, name)]
        return found

    def _method(self, mod: str, cls: str, name: str, depth: int = 0) -> str | None:
        """The method `cls.name` as `mod` sees the class: where the class is, then its parents."""
        key = (mod, cls, name)
        if depth == 0 and key in self._method_of:
            return self._method_of[key]
        found = self._find_method(mod, cls, name, depth)
        if depth == 0:
            self._method_of[key] = found
        return found

    def _find_method(self, mod: str, cls: str, name: str, depth: int) -> str | None:
        homes = self._homes(mod, cls) or []
        found = {q for m, c in homes if (q := self._named.get(f"{m}:{c}.{name}")) is not None}
        if len(found) == 1:
            return next(iter(found))
        if found or depth >= MAX_DEPTH:
            return None
        for m, c in homes:
            for parent in self._bases.get(m, {}).get(c, ()):
                if (qual := self._method(m, parent, name, depth + 1)) is not None:
                    return qual
        return None

    def _member(self, mod: str, cls: str, member: str) -> Ty | None:
        """The class of `cls`'s member, as the module that says so names it: "" for a library object."""
        for m, c in self._homes(mod, cls) or []:
            if (found := self._members[m].get(c, {}).get(member)) is not None:
                return _ty(m, found)
        return None

    def _eval(self, mod: str, cls: str | None, types: dict[str, str], expr: str, depth: int = 0) -> Ty | None:
        """The type of an expression `=a.b().c` (see `Call`), or None where the project does not say."""
        if depth > MAX_DEPTH:
            return None
        first, *rest = expr[1:].split(".")
        cur: Ty | None
        if first == "self":
            cur = (mod, cls, 0) if cls else None
        elif first in types:
            cur = self._of(mod, cls, types, types[first], depth + 1)
        elif first.endswith("()"):  # a function called by its name or its path
            base, _, name = first[:-2].rpartition("::")
            cur = self._returned(self._callee(mod, cls, types, Call("attr" if base else "name", name, base or None, 0)))
        else:
            cur = (mod, first, 0) if self._homes(mod, first) else None
        for part in rest:
            if cur is None:
                return None
            m, c, wrapped = cur
            if c == "":  # what a library object gives back is the library's too
                continue
            call = part.endswith("()")
            name = part.lstrip("~?").removesuffix("()") if call else ""
            if wrapped and (part == "?" or part[0] in "~?"):
                cur = (m, c, wrapped - (part[0] != "~"))
            elif wrapped or part == "?":
                return None
            elif call:
                found = self._method(m, c, name)
                cur = self._returned(found) if found or part[0] != "~" else cur
            else:
                cur = self._member(m, c, part)
        return cur

    def _of(self, mod: str, cls: str | None, types: dict[str, str], value: str, depth: int) -> Ty | None:
        """The type a `types` value stands for: a class name as `mod` writes it, or an expression."""
        return self._eval(mod, cls, types, value, depth) if value.startswith("=") else _ty(mod, value)

    def _returned(self, qual: str | None) -> Ty | None:
        func = self.defs.get(qual or "")
        return _ty(qual.split(":")[0], func.ret) if qual and func and func.ret else None

    def _callee(self, mod: str, cls: str | None, types: dict[str, str], call: Call) -> str | None:
        """The function a call certainly runs, or None."""
        found = self._by_name(mod, call.name) if call.kind == "name" else self._resolve(mod, cls, types, call)
        return found[0] if found and found[0] else None

    # ---- the links

    def _link(self) -> None:
        methods: dict[tuple[str, str], list[str]] = defaultdict(list)
        for qual, func in self.defs.items():
            name = qual.split(":")[1]
            if "." in name and not name.endswith("__") and not func.ctor:
                methods[(self._lang[qual.split(":")[0]], name.rsplit(".", 1)[1])].append(qual)
        for mod, kind, label, call in self._registered:  # a route named away from its handler
            found = self._target(mod, None, {}, call, methods)
            if found and found[0] and found[0] not in self.entries:
                self.entries[found[0]] = (kind, label)
        for qual, (kind, label) in sorted(self.entries.items()):
            if kind == "route":
                method, _, path = label.partition(" ")
                self._routes[(ANY_METHOD if method in ANY_METHODS else method, _route_path(path))].append(qual)
        certain: set[tuple[str, str]] = set()
        for qual, func in self.defs.items():
            mod = qual.split(":")[0]
            followed = guessed = missed = 0
            for call in func.calls:
                found = self._target(mod, func.cls, func.types, call, methods)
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
        self, mod: str, cls: str | None, types: dict[str, str], call: Call, methods: dict[tuple[str, str], list[str]]
    ) -> tuple[str | None, bool] | None:
        """(target, guessed) for a call; (None, False) if missed; None if it is not counted."""
        if call.kind == "route":
            return self._by_route(call.name)
        if call.kind == "module":
            found = [q for m in self._modules(call.name) if (q := self._named.get(f"{m}:{MODULE}"))]
            return (found[0], False) if len(found) == 1 else None
        if call.kind == "name":
            return self._by_name(mod, call.name)
        if call.kind != "attr":
            return None
        target, open_ = self._resolve(mod, cls, types, call)
        if target:
            return target, False
        if not open_:
            return None
        # Receiver of unknown type: go by the method name if only one class has it.
        candidates = [] if call.name in self._builtins[mod] else methods.get((self._lang[mod], call.name), [])
        if not candidates:
            return None
        return (candidates[0], True) if len(candidates) == 1 else (None, False)

    def _resolve(self, mod: str, cls: str | None, types: dict[str, str], call: Call) -> tuple[str | None, bool]:
        """(target, open): the function `x.f()` or `X::f()` certainly runs; `open` says that, with none, the
        receiver is of unknown type and the name may still point to one. Not open: it is a library's."""
        name, base = call.name, call.base
        imports = self._imports[mod]
        held: Ty | None = None
        if base == "self" and cls:
            held = (mod, cls, 0)
        elif base in imports:
            module, _, member = imports[base].rpartition(":")
            # `from pkg import mod` then mod.func(), `import pkg.mod`, or Class.method()
            where = self._modules(self._join(module, member) if member else module, mod)
            if not where and not self._modules(module, mod):
                return None, False  # a library
            if not where and self._exact[mod] and not self._homes(mod, base):
                return None, False  # the module is the project's, the type it names is not
            return self._exported(where, name, base) or self._method(mod, base, name), True
        elif base is not None:
            held = self._held(mod, cls, types, base)
            if held is None:
                return self._method(mod, base, name), True
        if held is None:
            return None, True
        m, c, wrapped = held
        if wrapped or not c or self._homes(m, c) is None:
            return None, False  # an object of a library class: its methods are not the project's
        if target := self._method(m, c, name):
            return target, True
        return None, not self._exact[mod]  # the project's class has no such method: a parent's from a library

    def _held(self, mod: str, cls: str | None, types: dict[str, str], base: str) -> Ty | None:
        """The type of the receiver `base` of a call."""
        if base.startswith("="):
            return self._eval(mod, cls, types, base)
        if (value := types.get(base)) is not None:
            return self._of(mod, cls, types, value, 0)
        if cls:
            return self._member(mod, cls, base[5:] if base.startswith("self.") else base)
        return None

    def _by_name(self, mod: str, name: str) -> tuple[str | None, bool] | None:
        """A call `f()` or `new F()`: in the module, in what it imports, or in what it sees through star imports."""
        if (qual := self._named.get(f"{mod}:{name}")) is not None:
            return qual, False
        imported = self._imports[mod].get(name)
        if imported:
            module, _, member = imported.rpartition(":")
            found = self._modules(module, mod)
            if not found or not member:
                return None
            qual = self._exported(found, member, name)
            return (qual, False) if qual else None
        seen = self._offered(mod, name)
        if not seen:
            return None
        return (seen[0], False) if len(set(seen)) == 1 else (None, False)

    def _by_route(self, label: str) -> tuple[str | None, bool] | None:
        """A request to a route: the function whose entry is that route, if there is exactly one."""
        method, _, path = label.partition(" ")
        key = _route_path(path)
        found = self._routes.get((method, key)) or self._routes.get((ANY_METHOD, key))
        if not found:
            return None
        return (found[0], False) if len(found) == 1 else (None, False)


def _ty(mod: str, text: str) -> Ty:
    """The type `?Foo` (one wrapper layer) as the module `mod` writes it."""
    name = text.lstrip("?")
    return mod, name, len(text) - len(name)


def _route_path(path: str) -> str:
    """A route's path with every parameter (`<id>`, `{id}`, `:id`, `[id]`) as `{}`, so that routes compare."""
    path = re.sub(r"\{[^}]*\}|<[^>]*>|\[+[^\]]*\]+|(?<=/):\w+", "{}", path.split("?")[0])
    return path.rstrip("/") or "/"
