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
from changemap.readers.base import ANY_METHOD, MODULE, UNKNOWN, Call, Func, Record

ANY_METHODS = {ANY_METHOD, "ALL", "ROUTE", "*"}
MAX_DEPTH = 8  # parents followed, and re-exports
Methods = dict[tuple[str, str], list[str]]  # (language, method name) -> the methods of that name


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
        self._exact: dict[str, bool] = {}  # module -> are the types its language writes exact
        self._builtins: dict[str, frozenset[str]] = {}  # module -> the method names its language's objects all have
        self._emits: list[tuple[str, str, int]] = []
        self._named: dict[str, str] = {}  # "module:name" -> qual; a class's constructor is found by the class name
        self._where: dict[str, list[str]] = defaultdict(list)  # name -> modules that offer it
        self._classes: dict[str, list[str]] = defaultdict(list)  # class -> modules that declare it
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
        return None

    # ---- classes

    def _homes(self, mod: str, cls: str) -> list[tuple[str, str]] | None:
        """(module, class there) for each place the class `cls` is meant in `mod`; None for a library class."""
        if mod in self._classes.get(cls, ()):  # and the files it is declared or defined in beside this one
            return [(mod, cls), *((m, cls) for m in self._classes[cls] if m != mod and m in self._sight(mod))]
        imported = self._imports[mod].get(cls)
        if imported:
            module, _, name = imported.rpartition(":")
            found = self._modules(module, mod)
            if not found:
                return None
            return [(m, name if name and name != "default" else cls) for m in found]
        sight = self._sight(mod)
        homes = [(m, cls) for m in self._classes.get(cls, ()) if m in sight]
        # A class no file of the project declares is a library's. One that is declared, but not where this
        # module can see it, is only a library's if the language writes types exactly.
        return homes or (None if self._exact[mod] or cls not in self._classes else [])

    def _method(self, mod: str, cls: str, name: str, depth: int = 0) -> str | None:
        """The method `cls.name` as `mod` sees the class: where the class is, then its parents.
        None if there is none; "" if several classes of that name define it."""
        homes = self._homes(mod, cls) or []
        found = {q for m, c in homes if (q := self._named.get(f"{m}:{c}.{name}")) is not None}
        if len(found) == 1:
            return next(iter(found))
        if found:
            return ""
        if depth >= MAX_DEPTH:
            return None
        for m, c in homes:
            for parent in self._bases.get(m, {}).get(c, ()):
                if (qual := self._method(m, parent, name, depth + 1)) is not None:
                    return qual
        return None

    def _member(self, mod: str, cls: str, member: str, depth: int = 0) -> tuple[str, str] | None:
        """(module, class) of `cls`'s member, from any file that says, or from its parents: class "" for a library
        object."""
        homes = self._homes(mod, cls) or []
        for m, c in homes:
            if (found := self._members[m].get(c, {}).get(member)) is not None:
                return m, found
        for m, c in homes if depth < MAX_DEPTH else ():
            for parent in self._bases.get(m, {}).get(c, ()):
                if (inherited := self._member(m, parent, member, depth + 1)) is not None:
                    return inherited
        return None

    def _type_of(
        self, mod: str, cls: str | None, types: dict[str, str], base: str, methods: Methods, depth: int = 0
    ) -> tuple[str, str] | None:
        """(module, class) of the value a receiver names: class "" for an object of a library class; None when
        the code does not say. A receiver is a name, `a.b` (the member `b` of what `a` is), or "=f" (what a call
        of `f` gives back: its declared type, or the class of a constructor)."""
        if depth > MAX_DEPTH:
            return None
        if base.startswith("="):
            return self._result(mod, cls, types, base, methods, depth)
        if base in types:
            held = types[base]
            return self._type_of(mod, cls, types, held, methods, depth + 1) if held.startswith("=") else (mod, held)
        root, _, attr = base.rpartition(".")
        top = base.split(".")[0]
        if root and top in self._imports[mod] and top not in types:  # a chain from an imported name
            module, _, member = self._imports[mod][top].rpartition(":")
            if not self._modules(module, mod):
                return mod, ""  # `os.path.join`: of a library
            if root == top:  # `module.Class`
                for home in self._modules(self._join(module, member) if member else module, mod):
                    if home in self._classes.get(attr, ()):
                        return home, attr
        if root:
            holder = (mod, cls) if root == "self" and cls else self._type_of(mod, cls, types, root, methods, depth + 1)
            if holder is None or not holder[1]:
                return holder
            owned = self._member(holder[0], holder[1], attr)
            return (holder[0], "") if owned is None and self._from_library(*holder) else owned
        if base in self._imports[mod] and base not in types:
            return self._variable(mod, base)
        if cls and (field := self._member(mod, cls, base)) is not None:
            return field
        if base[:1].isupper():  # a class named in the code: `Util.make()`, `System.out`
            homes = self._homes(mod, base)
            if homes is None and self._exact[mod]:
                return mod, ""
            return (mod, base) if homes else None
        return None

    def _result(
        self, mod: str, cls: str | None, types: dict[str, str], base: str, methods: Methods, depth: int
    ) -> tuple[str, str] | None:
        """(module, class) of what a chain of calls gives back: "=a.f" is `a.f()`, "==a.f.g" is `a.f().g()`. The
        first call is linked like any call; each next one is a method of the class the one before gave back,
        so a chain of any length costs a step each."""
        count = len(base) - len(base.lstrip("="))
        parts = base[count:].split(".")
        if len(parts) < count:
            return None
        names, root = parts[-count:], ".".join(parts[:-count])
        typed: tuple[str, str] | None = None
        for step, name in enumerate(names):
            if step == 0:
                call = Call("attr", name, root, 0) if root else Call("name", name, None, 0)
                found = self._target(mod, cls, types, call, methods, depth + 1)
            else:
                found = self._on(typed, name, methods) if typed else None
                if typed is None:
                    return None
            if found is None:
                typed = (mod, "")  # not project code, so what it gives back is not either
                continue
            if found[0] is None or found[1]:
                return None
            func, home = self.defs[found[0]], found[0].split(":")[0]
            kind = func.cls if func.ctor else func.returns
            if not kind:
                return None
            typed = (home, kind)
        return typed

    # ---- the links

    def _link(self) -> None:
        methods: Methods = defaultdict(list)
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
        self, mod: str, cls: str | None, types: dict[str, str], call: Call, methods: Methods, depth: int = 0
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
        name, base = call.name, call.base
        imports = self._imports[mod]
        target = None
        if base == "self" and cls:
            target = self._method(mod, cls, name)
            if target is None and self._unlisted(mod, cls):
                return None  # the class is known, so what it lacks is a library's or generated: no guess
        elif base in imports:
            module, _, member = imports[base].rpartition(":")
            # `from pkg import mod` then mod.func(), `import pkg.mod`, or Class.method()
            where = self._modules(self._join(module, member) if member else module, mod)
            if not where and not self._modules(module, mod):
                return None  # a library
            target = self._exported(where, name, base) or self._method(mod, base, name)
            if not target and (held := self._variable(mod, base)) is not None:  # `from pkg import variable`
                return self._on(held, name, methods)
        elif base is not None and types.get(base.lstrip("=").split(".")[0]) == UNKNOWN:
            return None, False  # the code does not say what it is, and the language writes types: not guessed
        elif base is not None:
            typed = self._type_of(mod, cls, types, base, methods, depth)
            if typed is not None:
                return self._on(typed, name, methods)
            target = self._method(mod, base, name)
        if target:
            return target, False
        if target == "":
            return None, False  # several classes of that name define it: which one runs is not certain
        return self._guess(mod, name, methods)

    def _on(self, typed: tuple[str, str], name: str, methods: Methods) -> tuple[str | None, bool] | None:
        """The call of method `name` on a value whose class is known; None if it is not counted."""
        mod, cls = typed
        if not cls or self._homes(mod, cls) is None:
            return None  # an object of a library class: its methods are not the project's
        target = self._method(mod, cls, name)
        if target:
            return target, False
        if target == "":
            return None, False  # several classes of that name define it: which one runs is not certain
        return None if self._unlisted(mod, cls) else self._guess(mod, name, methods)

    def _unlisted(self, mod: str, cls: str) -> bool:
        """True when what the class does not define is not a project call: its language writes types exactly, or a
        parent is a library class, so the method is the library's or is generated."""
        return self._exact[mod] or self._from_library(mod, cls)

    def _from_library(self, mod: str, cls: str, depth: int = 0) -> bool:
        """True if the class, or a class above it, is a library's."""
        if depth > MAX_DEPTH:
            return False
        for m, c in self._homes(mod, cls) or []:
            for parent in self._bases.get(m, {}).get(c, ()):
                homes = self._homes(m, parent)
                if homes is None or (homes and self._from_library(m, parent, depth + 1)):
                    return True
        return False

    def _variable(self, mod: str, name: str, depth: int = 0) -> tuple[str, str] | None:
        """(module, class) of an imported name that is a variable of the other module (`from m import x`),
        also where that module only imports it from a third."""
        module, _, member = self._imports[mod][name].rpartition(":")
        for home in self._modules(module, mod):
            if (found := self._members[home].get(MODULE, {}).get(member)) is not None:
                return home, found
            if depth < MAX_DEPTH and member in self._imports[home] and (via := self._variable(home, member, depth + 1)):
                return via
        return None

    def _guess(self, mod: str, name: str, methods: Methods) -> tuple[str | None, bool] | None:
        """A receiver of unknown type: go by the method name if only one class has it."""
        candidates = [] if name in self._builtins[mod] else methods.get((self._lang[mod], name), [])
        if not candidates:
            return None
        return (candidates[0], True) if len(candidates) == 1 else (None, False)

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


def _route_path(path: str) -> str:
    """A route's path with every parameter (`<id>`, `{id}`, `:id`, `[id]`) as `{}`, so that routes compare."""
    path = re.sub(r"\{[^}]*\}|<[^>]*>|\[+[^\]]*\]+|(?<=/):\w+", "{}", path.split("?")[0])
    return path.rstrip("/") or "/"
