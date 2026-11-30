"""Index a project's source files and link each call to the function it runs.

Only names are used; nothing is executed or imported. A call is *followed* when its target is
certain, *guessed* when only the method name points to one class, and *missed* when it may be
project code that could not be linked. Calls into libraries are not counted at all.

The rules know no language. What a language does is said by its reader, in the record: a constructor
is a flagged function; a class has members, parents and a module; an import is a module and a name,
or a star (`"module:*"`) that makes every name of the module visible. A reader also says whether the
types its language writes are exact (`exact_types`) and which method names every object has (`builtins`).

`_target` links one call. A plain call `f()` is looked up in this order: the module itself; what it
imports (through the modules that re-export it); what its star imports make visible, from module to
module and including the modules that include or implement them (a header's source). A name that
more than one module offers is never followed. A method call `x.f()` goes:

1. a route request, a module call and a function named but not called (`ref`) have their own ways;
2. `x` is an import: a function of that module, or a method of the class imported (an import of a whole module
   or of its `default` is the class `default` of that module; a call of it runs the module's `default`);
3. what `x` is, from the caller's own class, its typed names and fields (also those of its parents), or
   from a chain (`a.b.c`, `make().f()`): a class of the project, or an object of a library class, whose
   methods are not the project's;
4. the method of that class, or of its parents; where the language is exact and the class has none: the one
   subclass or implementation that has it, nothing when the class extends a library class;
5. when nothing is known of `x`: a guess by method name, if one class that the caller could hold has it.

Calls are linked within one language, except where a reader names another on purpose: a star import,
a `route` call, a `module` call.

A variable (`Func.var`) is kept beside the functions, under its own name. A "use" of a name is linked to a
variable the same way a call is linked to a function, but only when it is certain: the module's own variable,
one it imports by name (through the modules that re-export it), the only one its star imports make visible,
a variable of the module named (`settings.RATE`), a field of the class named or of its parents
(`Limits.MAX`, `self.MAX`), or a field of an object whose class the code states (`order.MAX`).
What is found goes to `reads` and `used_by`, never to `calls`, and is not counted:
a name that is no variable of the project is most often a library's.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from changemap import readers
from changemap.readers.base import ANY_METHOD, FIELD, MODULE, UNKNOWN, Call, Func, Record

ANY_METHODS = {ANY_METHOD, "ALL", "ROUTE", "*"}
MAX_DEPTH = 8  # parents followed, re-exports, and the steps of a written chain
Ty = tuple[str, str, int]  # (module, class as that module names it, wrapper layers around it)
LIBRARY: Ty = ("", "", 0)  # what a chain gives when it ends in an object of a library's class
OPEN = (None, True)  # of a class that lacks a method: nothing says what runs, so the name may point to one


@dataclass(frozen=True)
class Tally:
    """How the calls inside some functions were linked. A reference (a function named, stored or passed but
    not called) is none of these: it is counted apart, so that the three add up to the calls written."""

    followed: int = 0
    guessed: int = 0
    missed: int = 0
    refs: int = 0

    @property
    def total(self) -> int:
        return self.followed + self.guessed + self.missed

    def plus(self, other: Tally) -> Tally:
        return Tally(
            self.followed + other.followed,
            self.guessed + other.guessed,
            self.missed + other.missed,
            self.refs + other.refs,
        )


class Index:
    """The functions of one commit and the calls between them."""

    def __init__(self, records: dict[str, Record], commands: Sequence[tuple[str, str, str]] = ()):
        """`records` maps the path of each readable, non-test source file to its record. `commands` are the
        entry points a manifest names: (label, module, function)."""
        self.names = readers.module_names(records)  # path -> module
        self.paths: dict[str, str] = {}  # module -> path
        self.defs: dict[str, Func] = {}  # "module:Class.method" -> function
        self.by_module: dict[str, list[str]] = defaultdict(list)
        self.entries: dict[str, tuple[str, str]] = {}  # qual -> (kind, label)
        self.consts: dict[str, dict[str, str]] = {}  # module -> named values, where the reader lists no variables
        self.reads: dict[str, set[str]] = defaultdict(set)  # a function or variable -> the variables it uses
        self.read_order: dict[str, list[tuple[int, str]]] = defaultdict(list)  # the same, in written order
        self.used_by: dict[str, set[str]] = defaultdict(set)  # a variable -> the functions and variables that use it
        self.calls: dict[str, set[str]] = defaultdict(set)
        self.ordered: dict[str, list[tuple[int, str]]] = defaultdict(list)  # callees in written order
        self.guessed: set[tuple[str, str]] = set()  # (caller, callee) linked by method name only
        self.refs: set[tuple[str, str]] = set()  # (caller, callee) where the caller only names the callee
        self.missed: dict[str, list[str]] = defaultdict(list)
        self.tally: dict[str, Tally] = {}  # per function: how its calls were linked
        self._imports: dict[str, dict[str, str]] = {}
        self._lang: dict[str, str] = {}  # module -> language
        self._exact: dict[str, bool] = {}  # module -> are the types its language writes exact
        self._by_class: dict[str, bool] = {}  # module -> are receivers named after their class
        self._builtins: dict[str, frozenset[str]] = {}  # module -> the method names its language's objects all have
        self._emits: list[tuple[str, str, int]] = []
        self._local: set[str] = set()  # "module:qual" of the functions only their own module can call
        self._named: dict[str, str] = {}  # "module:name" -> qual; a class's constructor is found by the class name
        self._vars: dict[str, str] = {}  # "module:NAME" or "module:Class.NAME" -> the variable's qual
        self._var_where: dict[str, list[str]] = defaultdict(list)  # a top-level variable -> modules that have it
        self._where: dict[str, list[str]] = defaultdict(list)  # name -> modules that offer it
        self._classes: dict[str, list[str]] = defaultdict(list)  # class -> modules that declare it
        self._classes_in: dict[str, list[str]] = defaultdict(list)  # module -> the classes it declares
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
        for label, dotted, name in commands:
            if len(found := self._modules(dotted)) == 1:
                self._registered.append((found[0], "command", f"command {label}", Call("name", name, None, 0)))
        self._stars: dict[str, list[str]] = {}
        for mod, imports in self._imports.items():
            targets = []
            for value in imports.values():
                if value.endswith(":*") and (found := self._star(value[:-2])):
                    targets += [m for m in found if m != mod]
            self._stars[mod] = list(dict.fromkeys(targets))
        self._closures: dict[str, frozenset[str]] = {}
        self._home_cache: dict[tuple[str, str], list[tuple[str, str]] | None] = {}
        self._method_cache: dict[tuple[str, str, str], str | None] = {}
        self._declared: dict[tuple[str, str], list[str]] = {}
        self._reaches: dict[str, frozenset[str]] = {}
        self._children: dict[str, list[tuple[str, str, str]]] | None = (
            None  # parent -> (module, child, parent as written)
        )
        self._extended: dict[tuple[str, str], list[str]] = defaultdict(list)  # (module, class) -> files adding methods
        for mod, classes in self._classes_in.items():
            for cls in classes:
                if imported := self._imports[mod].get(cls):  # a file that imports the class it gives methods to
                    found = [
                        m for m in self._modules(imported.rpartition(":")[0], mod) for m in self._declaring(m, cls)
                    ]
                    for m in found:
                        if m != mod and m in self._classes.get(cls, ()):
                            self._extended[(m, cls)].append(mod)
        self._routes: dict[tuple[str, str], list[str]] = defaultdict(list)
        self._by_method: dict[tuple[str, str], list[str]] = defaultdict(list)  # (language, method name) -> methods
        self._link()

    def _add(self, path: str, record: Record) -> None:
        mod = self.names[path]
        reader = readers.for_path(path)
        self.paths[mod] = path
        self._lang[mod] = reader.language if reader else ""
        self._builtins[mod] = reader.builtins if reader else frozenset()
        self._exact[mod] = reader.exact_types if reader else False
        self._by_class[mod] = reader.named_receivers if reader else True
        self._imports[mod] = record.imports
        self.consts[mod] = record.consts
        self._members[mod] = record.members
        self._bases[mod] = record.bases
        for cls in {*record.members, *record.bases}:
            self._declare(mod, cls)
        for func in record.funcs:
            if func.var:
                continue
            qual = f"{mod}:{func.qual}"
            self.defs[qual] = func
            self.by_module[mod].append(qual)
            self._named[qual] = qual
            if func.local:
                self._local.add(qual)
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
        for func in record.funcs:  # a variable; where a function has the same name, the name means the function
            qual = f"{mod}:{func.qual}"
            if not func.var or qual in self.defs:
                continue
            self.defs[qual] = func
            self.by_module[mod].append(qual)
            if func.local:
                self._local.add(qual)
            plain = func.qual.removesuffix(FIELD)
            self._vars[f"{mod}:{plain}"] = qual
            if func.cls:  # also by the last name of its class, as methods are
                self._vars.setdefault(f"{mod}:{func.cls.rsplit('.', 1)[-1]}.{plain.rsplit('.', 1)[-1]}", qual)
            else:
                self._var_where[plain].append(mod)
        self._emits += [(f"{mod}:{q}", event, line) for q, event, line in record.emits]
        self._registered += [(mod, kind, label, call) for kind, label, call in record.routes]

    def _declare(self, mod: str, cls: str) -> None:
        for key in {cls, cls.rsplit(".", 1)[-1]}:
            if mod not in self._classes[key]:
                self._classes[key].append(mod)
                self._classes_in[mod].append(key)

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

    def _sees(self, mod: str) -> Callable[[str], bool]:
        """Whether `mod` sees the names of a module: those its stars reach, and those that include or implement
        them. Asked per module, never built as a set: in a C tree a file sees most of the project."""
        reach = self._closure(mod)
        stars = self._stars
        return lambda other: other in reach or not reach.isdisjoint(stars.get(other, ()))

    def _join(self, module: str, name: str) -> str:
        return module + name if module.endswith("/") else f"{module}.{name}"

    def _offered(self, mod: str, key: str, implementers: bool = True) -> list[str]:
        """The functions named `key` in the modules that `mod` sees through star imports.

        A local function (C `static`) is seen only by the modules that include its module, never by a module
        that merely shares a header with it."""
        closure = self._closure(mod)
        sees = self._sees(mod) if implementers else closure.__contains__
        found = []
        for m in self._where.get(key, ()):
            qual = self._named[f"{m}:{key}"]
            if m in closure or (sees(m) and qual not in self._local):
                found.append(qual)
        return found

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
                    if (again := self._imports[mod].get(want)) and (
                        want == "default" or mod not in self._modules(again.rpartition(":")[0])
                    ):
                        module, _, member = again.rpartition(":")  # `pub use a::f;` offers a's f
                        if member and (qual := self._exported(self._modules(module, mod), member, want, depth + 1)):
                            return qual
        return None

    # ---- classes

    def _homes(self, mod: str, cls: str) -> list[tuple[str, str]] | None:
        """(module, class there) for each place the class `cls` is meant in `mod`; None for a library class.

        A class is also in the modules that give it methods and import it (Rust's `impl Type` in another file)."""
        key = (mod, cls)
        if key not in self._home_cache:
            self._home_cache[key] = self._find_homes(mod, cls)
        return self._home_cache[key]

    def _find_homes(self, mod: str, cls: str) -> list[tuple[str, str]] | None:
        found: list[tuple[str, str]] = []
        if mod in self._classes.get(cls, ()):  # and the files it is declared or defined in beside this one
            sees = self._sees(mod)
            found = [(mod, cls), *((m, cls) for m in self._classes[cls] if m != mod and sees(m))]
        imported = self._imports[mod].get(cls)
        if imported:
            module, _, name = imported.rpartition(":")
            there = self._modules(module, mod)
            if not there and not found:
                return None
            before = len(found)
            for want in [name] if name and name != "default" else [cls, "default"]:
                for in_module in there:
                    for m in self._declaring(in_module, want):
                        if m in self._classes.get(want, ()) or (want != "default" and not self._exact[m]):
                            found.append((m, want))  # exactly: no class, no home
                if len(found) > before:
                    break
        elif not found:
            sees = self._sees(mod)
            found = [(m, cls) for m in self._classes.get(cls, ()) if sees(m)]
            if not found:
                # A class no file of the project declares is a library's. One that is declared, but not where this
                # module can see it, is only a library's if the language writes types exactly.
                return None if self._exact[mod] or cls not in self._classes else []
        return list(dict.fromkeys(found + [(b, c) for m, c in found for b in self._extended.get((m, c), ())]))

    def _declaring(self, mod: str, cls: str, depth: int = 0) -> list[str]:
        """Where `cls` is declared when `mod` is where it was imported from: `mod` itself, or the file that a barrel
        (`export * from "./x"`, `export { A } from "./x"`) passes it on from."""
        if mod in self._classes.get(cls, ()) or depth >= MAX_DEPTH:
            return [mod]
        key = (mod, cls)
        found = self._declared.get(key)
        if found is None:
            self._declared[key] = [mod]  # a cycle of barrels ends here
            via = self._forwarded(mod, cls, depth)
            if not via:  # `export *`: the files the barrel passes on, or the files they re-export it from
                for m in self._closure(mod):
                    if m != mod:
                        via += [m] if m in self._classes.get(cls, ()) else self._forwarded(m, cls, depth)
            found = self._declared[key] = list(dict.fromkeys(via)) or [mod]
        return found

    def _forwarded(self, mod: str, cls: str, depth: int) -> list[str]:
        """Where `cls` is declared, by the import of it that `mod` has (`export { A } from "./x"`, `pub use`)."""
        if not (imported := self._imports[mod].get(cls)):
            return []
        module, _, name = imported.rpartition(":")
        return [d for m in self._modules(module, mod) for d in self._declaring(m, name or cls, depth + 1)]

    def _method(self, mod: str, cls: str, name: str, depth: int = 0) -> str | None:
        """The method `cls.name` as `mod` sees the class: where the class is, then its parents. None if there is
        none; "" if several classes of that name define it, so which one runs is not certain."""
        key = (mod, cls, name)
        if depth == 0 and key in self._method_cache:
            return self._method_cache[key]
        found = self._find_method(mod, cls, name, depth)
        if depth == 0:
            self._method_cache[key] = found
        return found

    def _find_method(self, mod: str, cls: str, name: str, depth: int) -> str | None:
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

    def _overridden(self, mod: str, cls: str, name: str) -> tuple[str | None, bool] | None:
        """A call on a value of the declared class `cls` that has no method `name` itself: the one subclass or
        implementation that has it; missed when there are several, or when two classes have the name `cls`; None
        when none has it."""
        homes = self._homes(mod, cls) or []
        if len(homes) > 1:
            return None, False  # two classes of that name: which one the value is, is not certain
        if self._children is None:
            self._children = defaultdict(list)
            for m, classes in self._bases.items():
                for child, parents in classes.items():
                    for parent in parents:
                        self._children[parent.rsplit(".", 1)[-1]].append((m, child, parent))
        found: set[str] = set()
        todo, seen = [(m, c) for m, c in homes], set(homes)
        while todo:
            m, c = todo.pop()
            for child_mod, child, parent in self._children.get(c.rsplit(".", 1)[-1], ()):
                if not set(self._homes(child_mod, parent) or ()) & {(m, c)}:
                    continue
                if (qual := self._named.get(f"{child_mod}:{child}.{name}")) is not None:
                    found.add(qual)
                elif (child_mod, child) not in seen:
                    seen.add((child_mod, child))
                    todo.append((child_mod, child))
        if not found:
            return None
        return (next(iter(found)), False) if len(found) == 1 else (None, False)

    def _lacking(self, mod: str, cls: str, name: str) -> tuple[str | None, bool] | None:
        """A call of `name` on a value of the declared class `cls`, which has no such method: None when it is not
        a project call (a library parent may have it, or the language writes types exactly and nothing has it),
        the one implementation below it, or OPEN when the type is only a hint and the name may still point to one."""
        if self._opaque(mod, cls):
            return None
        return self._overridden(mod, cls, name) if self._exact[mod] else OPEN

    def _opaque(self, mod: str, cls: str, depth: int = 0) -> bool:
        """Does `cls` extend a class of a library, so that it may have methods no file of the project says?"""
        for m, c in self._homes(mod, cls) or []:
            for parent in self._bases.get(m, {}).get(c, ()):
                if depth >= MAX_DEPTH or self._homes(m, parent) is None or self._opaque(m, parent, depth + 1):
                    return True
        return False

    def _member(self, mod: str, cls: str, member: str, depth: int = 0) -> tuple[str, str] | None:
        """(module, class) of `cls`'s member as written in the file that says, or in one of its parents' files, so
        that the class name is read where it was written: "" for a library object."""
        homes = self._homes(mod, cls) or []
        for m, c in homes:
            if (found := self._members[m].get(c, {}).get(member)) is not None:
                return m, found
        if depth < MAX_DEPTH:
            for m, c in homes:
                for parent in self._bases.get(m, {}).get(c, ()):
                    if (inherited := self._member(m, parent, member, depth + 1)) is not None:
                        return inherited
        return None

    def _chain(self, mod: str, cls: str | None, types: dict[str, str], base: str, depth: int = 0) -> Ty | None:
        """What a receiver is, written as a name or a chain of fields and calls (see `Call`): `x`, `a.b.c`,
        `make().f()`, `Class.make()`, `self.db()?.conn`. LIBRARY for an object of a library class; None when the
        code does not say. A part written "x->" reaches through the pointer-like class of x to what it points
        to; a part `?` unwraps one wrapper layer. The first call of a chain on a receiver we know nothing of is
        linked like any call (`lib.open().read()`: `open` is not the project's, so neither is what it gives)."""
        here: Ty | None = None
        parts = [base] if base in types else base.split(".")  # a typed name may hold dots: `$Outer.Inner`
        for i, part in enumerate(parts):
            if here == LIBRARY or depth > MAX_DEPTH:
                return here
            arrow = part.endswith("->")
            part = part.removesuffix("->")
            if i == 0:
                here = self._first(mod, cls, types, part, arrow, depth)
            elif here is None and part.endswith("()") and not any(p.endswith("()") for p in parts[:i]):
                call = Call("attr", part[:-2], ".".join(parts[:i]), 0)
                found = self._resolve(mod, cls, types, call, depth + 1)
                here = (
                    LIBRARY if found is None else self._result(found[0], arrow) if found[0] and not found[1] else None
                )
            else:
                here = self._step(here, part, arrow)
        return here

    def _first(self, mod: str, cls: str | None, types: dict[str, str], part: str, arrow: bool, depth: int) -> Ty | None:
        """What the first part of a chain is: a function called (or a class made), `self`, a typed name, a field of
        the caller's class, or a class named."""
        if part.endswith("()"):
            scope, _, name = part[:-2].rpartition("::")  # `a::f()`
            call = Call("attr" if scope else "name", name, scope or None, 0)
            found = self._by_name(mod, name) if not scope else self._resolve(mod, cls, types, call, depth + 1)
            if found and found[0] and not found[1]:
                return self._result(found[0], arrow)
            if not scope and self._homes(mod, name):
                return (mod, name, 0)  # `Point()`: no constructor written
            return LIBRARY if found is None else None  # not counted: a library's call, so its result is a library's
        if part == "self":
            return (mod, cls, 0) if cls else None
        held, where = types.get(part + "->" if arrow else part), mod
        if held is None and arrow:
            held = types.get(part)
        if held is None and (imported := self._imported(mod, part)) is not None:
            return imported
        if held is None and cls:  # a field: its type is written in the file of the class that has it
            field = self._member(mod, cls, part + "->" if arrow else part)
            if field is None and arrow:
                field = self._member(mod, cls, part)
            where, held = field if field else (mod, None)
        if held and held.startswith("="):  # `auto x = f().g()`: what that expression gives
            return self._chain(where, cls, types, held[1:], depth + 1)
        if held is None:  # a class named in the code: `Class::f()`, `System.out`
            homes = self._homes(mod, part)
            if homes:
                return (mod, part, 0)
            if homes is None and self._exact[mod] and part[:1].isupper():
                return LIBRARY  # a capitalised name no file declares
        return self._typed(where, held)

    def _step(self, here: Ty | None, part: str, arrow: bool) -> Ty | None:
        """What a part after the first gives, of a value of type `here`: a method called, a field, or an unwrap
        (`?`, `?f()`; `~f()` is a method the project may lack, such as `clone`, that gives the same wrapped value)."""
        if here is None:
            return None
        mod, cls, layers = here
        if cls == MODULE:  # `mod.f()`, `mod.Class`: a function or class of that module
            name = part.removesuffix("()")
            if part.endswith("()"):
                found = self._by_name(mod, name)
                if found and found[0] and not found[1]:
                    return self._result(found[0], arrow)
            return (mod, name, 0) if self._homes(mod, name) else None
        wrap = part[0] in "?~"
        if layers and wrap:
            return (mod, cls, layers - (part[0] != "~"))
        if layers or part == "?":
            return None  # a wrapped value has the library's methods and fields
        if part.endswith("()"):
            name = part.lstrip("~")[:-2]
            if method := self._method(mod, cls, name):
                return self._result(method, arrow)
            if wrap or method == "":
                return here if wrap else None
            lacking = self._lacking(mod, cls, name)
            if lacking is None:
                return LIBRARY  # not the project's call, so not the project's value
            return self._result(lacking[0], arrow) if lacking[0] and lacking != OPEN else None
        member = self._member(mod, cls, part + "->" if arrow else part)
        if member is None and arrow:
            member = self._member(mod, cls, part)
        if member is None:
            return LIBRARY if self._opaque(mod, cls) else None  # a field it may inherit from a library class
        return self._typed(*member)

    def _typed(self, mod: str, held: str | None) -> Ty | None:
        """The class `held` (`?Foo` is one wrapper layer around Foo), as `mod` sees it; LIBRARY when no file of the
        project declares it."""
        if held is None or held == UNKNOWN:
            return None
        name = held.lstrip("?")
        return LIBRARY if not name or self._homes(mod, name) is None else (mod, name, len(held) - len(name))

    def _result(self, qual: str, arrow: bool = False) -> Ty | None:
        """What calling this function gives: its constructor's class, or the class it says it returns
        (`Ptr<Foo>` is Foo when reached by an arrow)."""
        func, mod = self.defs[qual], qual.split(":")[0]
        if func.ctor and func.cls:
            return mod, func.cls.rsplit(".", 1)[-1], 0
        outer, _, inner = (func.ret or "").partition("<")
        return self._typed(mod, inner.rstrip(">") if arrow and inner else outer if func.ret is not None else None)

    def _imported(self, mod: str, name: str) -> Ty | None:
        """What an imported name is as a value: an object of a library when its module is one, or the class of a
        variable of the project's module (`from m import x`, also where m only imports it from a third)."""
        if not (imported := self._imports[mod].get(name)):
            return None
        module, _, member = imported.rpartition(":")
        if not self._modules(module, mod):
            return LIBRARY
        if where := self._modules(self._join(module, member) if member else module, mod):
            return (where[0], MODULE, 0) if len(where) == 1 else None  # `from pkg import mod`: its names follow
        return self._typed(*variable) if (variable := self._variable(mod, name)) else None

    def _variable(self, mod: str, name: str, depth: int = 0) -> tuple[str, str] | None:
        """(module, class) of an imported name that is a variable of the other module."""
        module, _, member = self._imports[mod][name].rpartition(":")
        for home in self._modules(module, mod):
            if (found := self._members[home].get(MODULE, {}).get(member)) is not None:
                return home, found
            if depth < MAX_DEPTH and member in self._imports[home] and (via := self._variable(home, member, depth + 1)):
                return via
        return None

    # ---- the links

    def _link(self) -> None:
        methods = self._by_method
        for qual, func in self.defs.items():
            name = qual.split(":")[1]
            if "." in name and not name.endswith("__") and not func.ctor and not func.var:
                methods[(self._lang[qual.split(":")[0]], name.rsplit(".", 1)[1])].append(qual)
        for mod, kind, label, call in self._registered:  # a route named away from its handler
            found = self._target(mod, None, {}, call)
            if found and found[0] and found[0] not in self.entries:
                self.entries[found[0]] = (kind, label)
        for qual, (kind, label) in sorted(self.entries.items()):
            if kind == "route":
                method, _, path = label.partition(" ")
                self._routes[(ANY_METHOD if method in ANY_METHODS else method, _route_path(path))].append(qual)
        certain: set[tuple[str, str]] = set()
        same: dict[tuple[Any, ...], tuple[str | None, bool] | None] = {}  # a call read twice in a module is found twice
        uses: dict[tuple[Any, ...], str | None] = {}
        for qual, func in self.defs.items():
            mod = qual.split(":")[0]
            followed = guessed = missed = refs = 0
            types = tuple(func.types.items()) if func.types else ()
            for call in func.calls:
                if call.kind == "use":
                    root = (call.base or "").split(".")[0]
                    used = (mod, func.cls if root == "self" else None, call.name, call.base, func.types.get(root))
                    if used not in uses:
                        uses[used] = self._use(mod, func.cls, func.types, call)
                    if (variable := uses[used]) and variable != qual:
                        if variable not in self.reads[qual]:
                            self.read_order[qual].append((call.line, variable))
                        self.reads[qual].add(variable)
                        self.used_by[variable].add(qual)
                    continue
                key = (mod, func.cls, types, call.kind, call.name, call.base)
                if key in same:
                    found = same[key]
                else:
                    found = same[key] = self._target(mod, func.cls, func.types, call)
                if found is None:
                    continue  # a library, a builtin, or a local variable: not counted
                target, guess = found
                if target is None:
                    missed += 1
                    dot = "" if (call.base or "").endswith("->") else "."
                    self.missed[qual].append(f"{call.base or '…'}{dot}{call.name}()")
                    continue
                self.calls[qual].add(target)
                self.ordered[qual].append((call.line, target))
                if call.kind == "ref":
                    refs += 1
                    self.refs.add((qual, target))
                elif guess:
                    guessed += 1
                    self.guessed.add((qual, target))
                else:
                    followed += 1
                    certain.add((qual, target))
            self.tally[qual] = Tally(followed, guessed, missed, refs)
        self.guessed -= certain  # a pair that is also called for certain is not a guess
        self.refs -= certain | self.guessed  # nor is it a mere reference
        # Emitting an event runs its listeners: draw that as a call.
        listeners: dict[str, list[str]] = defaultdict(list)
        for qual, (kind, label) in self.entries.items():
            if kind == "event":
                listeners[label[len("event ") :]].append(qual)
        for qual, event, line in self._emits:
            for target in listeners.get(event, ()):
                self.calls[qual].add(target)
                self.ordered[qual].append((line, target))

    def _target(self, mod: str, cls: str | None, types: dict[str, str], call: Call) -> tuple[str | None, bool] | None:
        """(target, guessed) for a call; (None, False) if missed; None if it is not counted."""
        if call.kind == "route":
            return self._by_route(call.name)
        if call.kind == "module":
            found = [q for m in self._modules(call.name) if (q := self._named.get(f"{m}:{MODULE}"))]
            return (found[0], False) if len(found) == 1 else None
        if call.kind == "name":
            return self._by_name(mod, call.name)
        if call.kind == "ref":  # a function named but not called; most names given to a call are values
            if call.base:
                func = self._method(mod, call.base, call.name)
            else:
                named = self._by_name(mod, call.name)
                func = named[0] if named else None
            return (func, False) if func and not self.defs[func].ctor else None
        return self._resolve(mod, cls, types, call) if call.kind == "attr" else None

    def _use(self, mod: str, cls: str | None, types: dict[str, str], call: Call) -> str | None:
        """The variable a use names, when that is certain; else None."""
        name, base = call.name, call.base
        imports = self._imports[mod]
        if base is None:
            if (found := self._vars.get(f"{mod}:{name}")) is not None:
                return found
            if imported := imports.get(name):
                module, _, member = imported.rpartition(":")
                return self._var_in(self._modules(module, mod), member or name) if member else None
            return self._var_offered(mod, name)
        if base == "self":
            return self._field(mod, cls, name) if cls else None
        if base in imports:
            module, _, member = imports[base].rpartition(":")
            where = self._modules(self._join(module, member) if member else module, mod)
            if where:  # `settings.RATE`: a variable of that module
                return self._var_in(where, name)
            if not self._modules(module, mod):
                return None  # a library
            if (variable := self._variable(mod, base)) is not None:  # `from pkg import limits`, an object
                return self._field_of(self._typed(*variable), name)
        if (found := self._field(mod, base, name)) is not None:
            return found
        root = base.split(".")[0]
        if root == "self" or types.get(root, UNKNOWN) != UNKNOWN:  # `order.MAX`, `self.limits.MAX`
            return self._field_of(self._chain(mod, cls, types, base), name)
        return None

    def _field_of(self, typed: Ty | None, name: str) -> str | None:
        """The variable `name` of the class an object is of, when the code says its class and holds one object."""
        if not typed or typed == LIBRARY or typed[2] or not typed[1]:
            return None
        return self._field(typed[0], typed[1], name)

    def _var_in(self, modules: list[str], name: str, depth: int = 0) -> str | None:
        """The variable `name` of one of these modules: its own, or one it passes on from another module."""
        for mod in modules:
            if (found := self._vars.get(f"{mod}:{name}")) is not None:
                return found
        if depth < MAX_DEPTH:
            for mod in modules:
                if again := self._imports[mod].get(name):
                    module, _, member = again.rpartition(":")
                    if member and (found := self._var_in(self._modules(module, mod), member, depth + 1)):
                        return found
                elif found := self._var_offered(mod, name):
                    return found
        return None

    def _var_offered(self, mod: str, name: str) -> str | None:
        """The one top-level variable `name` that `mod` sees through its star imports, as `_offered` finds functions."""
        homes = self._var_where.get(name)
        if not homes:
            return None
        closure = self._closure(mod)
        sees = self._sees(mod)
        found = {
            qual
            for m in homes
            if (qual := self._vars[f"{m}:{name}"]) and (m in closure or (sees(m) and qual not in self._local))
        }
        return next(iter(found)) if len(found) == 1 else None

    def _field(self, mod: str, cls: str, name: str, depth: int = 0) -> str | None:
        """The variable `cls.name` as `mod` sees the class: where the class is, then its parents."""
        homes = self._homes(mod, cls) or []
        for m, c in homes:
            if (found := self._vars.get(f"{m}:{c}.{name}")) is not None:
                return found
        if not homes:  # a class with nothing but fields is known only by them
            return self._vars.get(f"{mod}:{cls}.{name}")
        if depth < MAX_DEPTH:
            for m, c in homes:
                for parent in self._bases.get(m, {}).get(c, ()):
                    if (found := self._field(m, parent, name, depth + 1)) is not None:
                        return found
        return None

    def _resolve(
        self, mod: str, cls: str | None, types: dict[str, str], call: Call, depth: int = 0
    ) -> tuple[str | None, bool] | None:
        """(target, guessed) for a call `x.f()` or `X::f()`; (None, False) if missed; None if it is not counted."""
        name, base = call.name, call.base
        imports = self._imports[mod]
        target: str | None = None
        typed: Ty | None = None
        if base in imports:
            module, _, member = imports[base].rpartition(":")
            # `from pkg import mod` then mod.func(), `import pkg.mod`, or Class.method()
            where = self._modules(self._join(module, member) if member else module, mod)
            if not where and not self._modules(module, mod):
                return None  # a library
            if not where and self._exact[mod] and not self._homes(mod, base):
                return None  # the module is the project's, the type it names is not
            target = self._exported(where, name, base) or self._method(mod, base, name)
            if not target and (variable := self._variable(mod, base)) is not None:  # `from pkg import variable`
                typed = self._typed(*variable)
        elif base is not None:
            if types.get(base.split(".")[0].removesuffix("->")) == UNKNOWN:
                return None, False  # the code does not say what it is: its methods are not guessed
            typed = self._chain(mod, cls, types, base, depth)
        if typed == LIBRARY or (typed and typed[2]):
            return None  # an object of a library class, or a value that holds one: not the project's methods
        if typed:
            target = self._method(*typed[:2], name)
        elif base is not None and base not in imports:
            target = self._method(mod, base, name)
        if target:
            return target, False
        if target == "":
            return None, False  # several classes of that name define it: which one runs is not certain
        if typed and typed[:2] != (mod, base):  # a stated type, not `Class.f()`
            lacking = self._lacking(*typed[:2], name)
            if lacking != OPEN:
                return lacking
        # Receiver of unknown type: go by the method name, among the classes the caller could be holding.
        candidates = [] if name in self._builtins[mod] else self._by_method.get((self._lang[mod], name), [])
        candidates = [c for c in candidates if self._plausible(mod, base, c, cls)]
        if len(candidates) > 1 and not self._by_class[mod]:  # a receiver named like one of them is that one
            candidates = [c for c in candidates if _alike(c.partition(":")[2].rsplit(".", 1)[0], base)] or candidates
        if not candidates:
            return None
        return (candidates[0], True) if len(candidates) == 1 else (None, False)

    def _plausible(self, mod: str, base: str | None, qual: str, cls: str | None) -> bool:
        """Could a receiver called `base` in `mod` be an object of the class that has method `qual`? Not when it
        is another object than `self` and the class is the caller's own: `this.router.param()` in a class with a
        `param` method hands the work to another object, it does not recurse. Where receivers are named by class,
        also only when that class is in the module itself or in one it imports, or is named like the receiver."""
        there, _, name = qual.partition(":")
        owner = name.rsplit(".", 1)[0]
        if cls and owner == cls and there == mod and not _alike(owner, base):
            return False
        if not self._by_class[mod] or there == mod or there in self._reach(mod) or self._sees(mod)(there):
            return True
        return _alike(owner, base)

    def _reach(self, mod: str) -> frozenset[str]:
        """The modules `mod` imports by name."""
        found = self._reaches.get(mod)
        if found is None:
            reach: set[str] = set()
            for value in self._imports[mod].values():
                module, _, member = value.rpartition(":")
                named = self._modules(self._join(module, member), mod) if member else []
                reach.update(named or self._modules(module, mod))
            found = self._reaches[mod] = frozenset(reach)
        return found

    def _by_name(self, mod: str, name: str) -> tuple[str | None, bool] | None:
        """A call `f()` or `new F()`: in the module, in what it imports, or in what it sees through star imports."""
        if (qual := self._named.get(f"{mod}:{name}")) is not None:
            return qual, False
        imported = self._imports[mod].get(name)
        if imported:
            module, _, member = imported.rpartition(":")
            found = self._modules(module, mod)
            if not found:
                return None
            qual = self._exported(found, member or "default", "" if not member else name)
            return (qual, False) if qual else None
        seen = self._offered(mod, name)
        if not seen:
            return None
        return (seen[0], False) if len(set(seen)) == 1 else (None, False)

    def _by_route(self, label: str) -> tuple[str | None, bool] | None:
        """A request to a route: the function whose entry is that route, if there is exactly one. A route written
        without the prefix of its router (`/items/{}` for `/api/v1/items/{}`) is a guess."""
        method, _, path = label.partition(" ")
        key = _route_path(path)
        found = self._routes.get((method, key)) or self._routes.get((ANY_METHOD, key))
        if found:
            return (found[0], False) if len(found) == 1 else (None, False)
        tails = {
            qual
            for (verb, tail), quals in self._routes.items()
            if verb in (method, ANY_METHOD) and _is_tail(tail, key)
            for qual in quals
        }
        return (next(iter(tails)), True) if len(tails) == 1 else None


def _is_tail(tail: str, path: str) -> bool:
    """Is `tail` the end of `path` on whole segments, with two or more segments and a name among them?"""
    parts = tail.strip("/").split("/")
    return len(parts) >= 2 and any(p != "{}" for p in parts) and path.endswith(tail) and path != tail


@lru_cache(maxsize=1 << 16)
def _alike(owner: str, base: str | None) -> bool:
    """Is the receiver named like the class: the same word, or the class name starting or ending with it (`app`,
    `client` for `GrpcClient`)?"""
    receiver, name = _letters((base or "").rsplit(".", 1)[-1]), _letters(owner.rsplit(".", 1)[-1])
    return (
        len(receiver) >= 3
        and len(name) >= 3
        and (name.startswith(receiver) or name.endswith(receiver) or receiver.endswith(name))
    )


_NOT_ALNUM = re.compile(r"[^a-z0-9]")


@lru_cache(maxsize=1 << 16)
def _letters(name: str) -> str:
    return _NOT_ALNUM.sub("", name.lower())


def _route_path(path: str) -> str:
    """A route's path with every parameter (`<id>`, `{id}`, `:id`, `[id]`) as `{}`, so that routes compare."""
    path = re.sub(r"\{[^}]*\}|<[^>]*>|\[+[^\]]*\]+|(?<=/):\w+", "{}", path.split("?")[0])
    return path.rstrip("/") or "/"
