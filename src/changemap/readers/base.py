"""What every language reader produces, and what the rest of the program reads.

Call resolution, the delta, flows and the page data work only on these records, so they know
nothing about any one language. To add a language, write a class with the methods of `Reader`
and register it in `changemap/readers/__init__.py`.
"""

from __future__ import annotations

import json
from typing import Any, NamedTuple, Protocol

UNKNOWN = "?"  # in `types`: a value whose class the code does not say; calls on it are missed, never guessed
MODULE = "<module>"  # the qual of the function that holds a file's top-level statements, when they make calls
# The end of the name of a variable where the language lets a field and a method share a name (Java, a Rust
# struct): "Cart.count (field)" beside the method "Cart.count". It is always there, so the name never changes.
FIELD = " (field)"
ANY_METHOD = "ANY"  # the method of a route label that answers every HTTP method: "ANY /x"
ENTRY_KINDS = ("route", "task", "event", "main", "command")


class Call(NamedTuple):
    """A call, as the language writes it. The linker decides what it runs.

    kind "name" is `f()` and `new F()`. kind "attr" is `x.f()`, `X::f()` and `X.f()`; the base is the
    receiver when it is a plain name (a variable, a class, "self" for `this`) or a chain of fields and calls
    written with dots: "self.field", "a.b.c", "make().f()" (what the call gives), "Class.make()".
    kind "ref" is a function named without being called: a callback or an entry of a table. The name is the
    function, the base its class if written; it links only when a function of that name is found, and is never
    counted as missed, since most names given to a call are values.
    kind "route" is a request to another program: name "POST /x", run by whatever has that route.
    kind "module" is a file loaded as a whole (`<script src>`): the name is the module's dotted name.
    kind "use" is not a call: the code reads or writes a name that may be a variable of the project (see
    `Func.var`). The name is the variable; the base is None for a plain name, "self" for a field of the
    function's own class, the module or class it is taken from (`settings.RATE`, `Limits.MAX`), or an object
    written as for kind "attr" (`order.MAX`, `self.limits.MAX`), whose class has the variable. It links only
    when a variable of that name is found, and is counted nowhere: not as followed, guessed or missed.

    A chain reads left to right, its parts separated by ".". The first part is "self", a name in the function's
    `types`, a field of its class, a class (or `a::B`), or a call of a function (`f()`, `a::f()`). After it come a
    field (`conn`), a call (`db()`), a part "x->" that reaches through a pointer-like class, and `?`, which unwraps
    one wrapper layer (Option, Result, a future, a list item). A call written `~name()` returns what its receiver
    is when the receiver is wrapped and the project has no such method (`clone`, `iter`); `?name()` unwraps like
    `?`. The linker reads what the project says about the parts and gives up at the first one it cannot read.
    A value in `Func.types` is a class name, or "=" and a chain when the class is what that chain gives.
    """

    kind: str
    name: str
    base: str | None
    line: int


class Func(NamedTuple):
    qual: str  # "Class.method" or "function", without the module
    cls: str | None  # the class it sits in, with its parents: "Outer.Inner"
    line: int
    digest: str  # hash of the syntax tree, so comments and layout do not count
    sig: str
    start: int  # first line, decorators included
    end: int
    entry: tuple[str, str] | None  # (kind in ENTRY_KINDS, label); a label is unique in its module
    calls: list[Call]
    # local name -> class name, where the code says so; "" is a library's object and UNKNOWN is a value the code
    # does not type. A leading "?" is one wrapper layer (`?Foo` is a list or
    # an Option of Foo, so its own methods are the library's); a value starting with "=" is an expression, as in
    # `Call.base`.
    types: dict[str, str]
    shown: str = ""  # the declaration as its language writes it, "f(a: A): R"; "" means "qual(sig)"
    ctor: bool = False  # the constructor of `cls`, whatever its language calls it
    # the class a call returns, as the file names it, with "?" for each wrapper layer (`?Foo`: an Option, a list or
    # a future of Foo, whose own methods are the library's); "" for a library's class, None when it does not say
    ret: str | None = None
    local: bool = False  # visible only in its own module (C `static`), so no other module's code can call it
    # A variable written outside every function: a value of the module, a field of a class, a member of an enum.
    # `qual` is its name ("RATE", "Limits.MAX"), `start` to `end` the lines that set it, `digest` a hash of what
    # they say, and `calls` holds only its "use" calls: the other variables its value reads. The calls its value
    # makes stay with the function that holds the code run at load (MODULE and its like).
    var: bool = False

    def display(self) -> str:
        return self.shown or f"{self.qual}({self.sig})"


class Record(NamedTuple):
    # local name -> "module:name" ("module:" for `import module`, "module:*" for a star import: every name the
    # module offers). A module starting with "/" is the exact full module name; without it the linker matches
    # by the end of the name, which is how `./users` in one folder finds the file.
    imports: dict[str, str]
    funcs: list[Func]
    emits: list[tuple[str, str, int]]  # (function qual, event name, line)
    consts: dict[str, str]  # NAME = literal, shortened
    # Class -> member -> class of its value, "" for an object of a library class. The linker merges what
    # the files of one class (a header and its source) say.
    members: dict[str, dict[str, str]] = {}  # noqa: RUF012 (never changed)
    bases: dict[str, list[str]] = {}  # noqa: RUF012  class -> its parents as written, nearest first
    # Entry points registered away from the handler: (kind, label, the call that names the handler).
    routes: list[tuple[str, str, Call]] = []  # noqa: RUF012


class Reader(Protocol):
    """One language. `parse` must depend only on the bytes it is given."""

    language: str  # shown to people, e.g. "Python"
    extensions: tuple[str, ...]  # e.g. (".py",)
    # Method names that nearly every object of the language's library has (`get`, `map`). On a receiver of
    # unknown type they are far more likely the library's than the project's, so the linker never guesses them.
    builtins: frozenset[str]
    # True when a type the code writes names the class exactly (Java, Rust, C++, TypeScript), so a type that no
    # file of the project declares is a library's. False when it is a hint (Python annotations may be partial
    # or strings), so the call stays a guess by method name.
    exact_types: bool
    # True when code usually names a receiver after its class (`this.router`, `client`), so of the classes with a
    # method of that name the ones the caller can see or that the receiver is named like are a fair guess. False
    # when it does not (Rust's `fut`, Python's `qs`, an ORM manager): a method name that many classes share stays
    # missed, not guessed.
    named_receivers: bool

    def is_test(self, path: str) -> bool:
        """Test files are left out of the map."""

    def module_name(self, path: str) -> str:
        """A dotted name for the file, as code in the project would import or name it."""

    def is_package(self, path: str) -> bool:
        """True for a file that stands for its folder (Python's `__init__.py`)."""

    def parse(self, source: bytes) -> Record | None:
        """The file's definitions, calls and imports; None if the file cannot be read.

        What it returns is cached by the file's content, so it must not depend on the path.
        """

    def finish(self, path: str, record: Record) -> Record:
        """The record, with what needs the file's path: relative imports, entry points named by folders.

        Called for every path, also with a record that came from the cache.
        """

    def same_but_docs(self, a: str, b: str) -> bool:
        """True when two versions of a function differ only in comments and documentation."""


def dump(record: Record | None) -> str:
    """The record as JSON text, for the cache."""
    return json.dumps(record, separators=(",", ":"))


def load(text: str) -> Record | None:
    """The record dump() wrote."""
    raw = json.loads(text)
    if raw is None:
        return None
    imports, funcs, emits, consts, members, bases, routes = raw
    return Record(
        imports,
        [_func(row) for row in funcs],
        [(e[0], e[1], e[2]) for e in emits],
        consts,
        members,
        bases,
        [(kind, label, Call(*call)) for kind, label, call in routes],
    )


def _func(row: list[Any]) -> Func:
    entry = (row[7][0], row[7][1]) if row[7] else None
    return Func(
        row[0],
        row[1],
        row[2],
        row[3],
        row[4],
        row[5],
        row[6],
        entry,
        [Call(*c) for c in row[8]],
        row[9],
        row[10],
        row[11],
        *row[12:15],  # a record cached before these fields existed has fewer
    )
