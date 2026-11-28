"""Prototype index: definitions, calls and entry points of one Python source tree (stdlib only).

Used by page.py through the Tree class. Throwaway prototype; see SPEC.md.
"""
from __future__ import annotations
import ast, hashlib, json, sys
from collections import defaultdict, deque
from pathlib import Path

# Method names of the built-in containers. `x.get()` or `x.update()` on an unknown receiver is
# far more likely a dict than a project class, so these are never linked by name.
BUILTIN_METHODS = {n for t in (dict, list, str, set, bytes, tuple) for n in dir(t)}
HTTP = {"get", "post", "put", "patch", "delete", "route", "websocket", "head"}


def is_test(p: str) -> bool:
    return "/tests/" in p or "/test_" in p or p.startswith("tests/") or "conftest" in p


def modname(rel: str) -> str:
    return rel[:-3].replace("/", ".").removesuffix(".__init__")


class Tree:
    def __init__(self, root: Path):
        self.root = root
        self.defs = {}      # qual -> (file, line, hash, signature)
        self.calls = defaultdict(set)   # qual -> {(resolved qual | "?name", line)}
        self.entries = {}   # qual -> ("route"|"task", label)
        self.by_tail = defaultdict(set)  # "pkg.mod:func" tails for import resolution
        self.imports_of = {}
        self.decos = {}
        self.names_called = {}
        self.raw = {}       # qual -> (module imports, list of call descriptors)
        self.emits = []     # (qual, event name, line): app.emit("name") runs the listeners of that event
        files = [p for p in root.rglob("*.py") if not is_test(str(p.relative_to(root)))]
        self.mods = {}
        for p in files:
            rel = str(p.relative_to(root))
            try:
                t = ast.parse(p.read_bytes())
            except (SyntaxError, ValueError):
                continue
            self._index(rel, t)
        self._resolve()

    def _index(self, rel, t):
        mod = modname(rel)
        imports = {}  # local name -> dotted target
        for n in ast.walk(t):
            if isinstance(n, ast.ImportFrom) and n.module:
                for a in n.names:
                    imports[a.asname or a.name] = f"{n.module}:{a.name}"
            elif isinstance(n, ast.Import):
                for a in n.names:
                    imports[a.asname or a.name.split(".")[0]] = a.name + ":"
        self.mods[mod] = rel
        self.imports_of[mod] = {v.split(':')[0] for v in imports.values()}

        def visit(body, prefix, cls):
            for n in body:
                if isinstance(n, ast.ClassDef):
                    visit(n.body, prefix + n.name + ".", n.name)
                elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    q = f"{mod}:{prefix}{n.name}"
                    h = hashlib.sha1(ast.dump(n).encode()).hexdigest()[:10]
                    sig = ast.unparse(n.args)
                    self.defs[q] = (rel, n.lineno, h, sig, min([n.lineno] + [d.lineno for d in n.decorator_list]), n.end_lineno)
                    for d in n.decorator_list:
                        kind = self._entry(d)
                        if kind:
                            self.entries[q] = kind
                    calls = []
                    for c in ast.walk(n):
                        if isinstance(c, ast.Call):
                            f = c.func
                            if isinstance(f, ast.Name):
                                calls.append(("name", f.id, None, c.lineno))
                            elif isinstance(f, ast.Attribute):
                                base = f.value.id if isinstance(f.value, ast.Name) else None
                                calls.append(("attr", f.attr, base, c.lineno))
                                if f.attr == "emit":
                                    ev = [k.value for k in c.keywords if k.arg == "event_id"] + c.args[:1]
                                    if ev and isinstance(ev[0], ast.Constant) and isinstance(ev[0].value, str):
                                        self.emits.append((q, ev[0].value, c.lineno))
                    types = {}  # local name -> class name, where the code says so
                    for a in n.args.posonlyargs + n.args.args + n.args.kwonlyargs:
                        t = a.annotation
                        if isinstance(t, ast.Constant) and isinstance(t.value, str):
                            types[a.arg] = t.value.split("[")[0].split(".")[-1].strip()
                        elif isinstance(t, ast.Name):
                            types[a.arg] = t.id
                        elif isinstance(t, ast.Attribute):
                            types[a.arg] = t.attr
                    for c in ast.walk(n):
                        if isinstance(c, ast.Assign) and isinstance(c.value, ast.Call) and isinstance(c.value.func, ast.Name) and c.value.func.id[:1].isupper():
                            for tg in c.targets:
                                if isinstance(tg, ast.Name):
                                    types[tg.id] = c.value.func.id
                    self.raw[q] = (mod, cls, imports, calls, types)
                    self.decos[q] = [ast.unparse(d) for d in n.decorator_list]
                    self.names_called[q] = {c[1] for c in calls}

        visit(t.body, "", None)

    @staticmethod
    def _entry(d):
        call = d if isinstance(d, ast.Call) else None
        f = call.func if call else d
        name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
        if name in ("task", "shared_task"):
            return ("task", name)
        if call and name == "listener" and call.args and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str):
            return ("event", "event " + call.args[0].value)
        if call and name.lower() in HTTP:
            path = None
            for a in call.args[:1]:
                if isinstance(a, ast.Constant) and isinstance(a.value, str):
                    path = a.value
            for k in call.keywords:
                if k.arg == "path" and isinstance(k.value, ast.Constant):
                    path = k.value.value
            if path is not None and path.startswith("/") or (call and any(k.arg == "path" for k in call.keywords)):
                return ("route", f"{name.upper()} {path or '(computed)'}")
        return None

    def _find_mod(self, dotted_mod):
        """Project modules a dotted import name can mean, by suffix match."""
        if not hasattr(self, "_suffix"):
            self._suffix = defaultdict(list)
            for m in self.mods:
                parts = m.split(".")
                for i in range(len(parts)):
                    self._suffix[".".join(parts[i:])].append(m)
                # `from pkg import x` can name the package's __init__
                if parts[-1] == "__init__":
                    for i in range(len(parts) - 1):
                        self._suffix[".".join(parts[i:-1])].append(m)
        return self._suffix.get(dotted_mod, ())

    def _find(self, dotted_mod, name):
        """Resolve 'pkg.mod' + name against indexed modules by suffix match."""
        for m in self._find_mod(dotted_mod):
            q = f"{m}:{name}"
            if q in self.defs:
                return q
            if f"{m}:{name}.__init__" in self.defs:
                return f"{m}:{name}.__init__"
        return None

    def _resolve(self):
        """Link each call to the function it runs.

        A call is followed when its target is certain (a name in this file, an import, self.method,
        or a method on a parameter whose type is written down). It is guessed when the receiver's
        type is unknown but exactly one class in the project has a method of that name. It is missed
        when several classes do. Calls into libraries are not counted at all.
        """
        self.unresolved = 0
        self.total = 0
        self.ordered = defaultdict(list)  # qual -> resolved callees in the order the calls are written
        self.guessed = set()              # (caller, callee) pairs linked by method name only
        self.guessed_sites = 0            # call sites linked by method name only
        self.followed_sites = 0           # call sites linked for certain
        certain = set()                   # pairs some call site links for certain
        self.missed = defaultdict(list)   # qual -> calls that may be project code but could not be linked
        methods = defaultdict(list)
        for d in self.defs:
            fn = d.split(":")[1]
            if "." in fn and not fn.endswith("__"):
                methods[fn.rsplit(".", 1)[1]].append(d)
        project = lambda m: bool(self._find_mod(m))
        for q, (mod, cls, imports, calls, types) in self.raw.items():
            for kind, name, base, line in calls:
                tgt, guess = None, False
                if kind == "name":
                    if f"{mod}:{name}" in self.defs:
                        tgt = f"{mod}:{name}"
                    elif f"{mod}:{name}.__init__" in self.defs:
                        tgt = f"{mod}:{name}.__init__"
                    elif name in imports:
                        m, n = imports[name].split(":")
                        if not project(m):
                            continue  # a library
                        tgt = self._find(m, n) if n else None
                        if tgt is None:
                            continue  # a class with no __init__ of its own, or a re-export
                    else:
                        continue  # builtin or local variable call: not counted
                else:
                    if base == "self" and cls and f"{mod}:{cls}.{name}" in self.defs:
                        tgt = f"{mod}:{cls}.{name}"
                    elif base in imports:
                        m, n = imports[base].split(":")
                        if not project(m):
                            continue  # a library
                        # `from pkg import mod` then mod.func()  /  `import pkg.mod`  /  Class.method()
                        tgt = self._find(f"{m}.{n}" if n else m, name) or (self._find(m, f"{n}.{name}") if n else None)
                    elif base in types:
                        t = types[base]
                        if f"{mod}:{t}.{name}" in self.defs:
                            tgt = f"{mod}:{t}.{name}"
                        elif t in imports:
                            m, n = imports[t].split(":")
                            tgt = self._find(m, f"{n}.{name}") if n else None
                    if tgt is None:
                        # receiver of unknown type: go by the method name if only one class has it
                        cands = methods.get(name, ()) if name not in BUILTIN_METHODS else ()
                        if not cands:
                            continue  # no class in the project has this method: a library call
                        if len(cands) == 1:
                            tgt, guess = cands[0], True
                        else:
                            self.total += 1
                            self.unresolved += 1
                            self.missed[q].append(f"{base or '…'}.{name}()")
                            continue
                self.total += 1
                if tgt:
                    self.calls[q].add(tgt)
                    self.ordered[q].append((line, tgt))
                    if guess:
                        self.guessed.add((q, tgt))
                        self.guessed_sites += 1
                    else:
                        self.followed_sites += 1
                        certain.add((q, tgt))
                else:
                    self.unresolved += 1
                    self.missed[q].append(f"{base}.{name}()" if kind == "attr" else f"{name}()")
        self.guessed -= certain  # a pair that is also called for certain is not a guess
        # emitting an event runs its listeners: draw that as a call
        listeners = defaultdict(list)
        for q, (kind, label) in self.entries.items():
            if kind == "event":
                listeners[label[len("event "):]].append(q)
        for q, event, line in self.emits:
            for tgt in listeners.get(event, ()):
                self.calls[q].add(tgt)
                self.ordered[q].append((line, tgt))


def main():
    base, head = Tree(Path(sys.argv[1])), Tree(Path(sys.argv[2]))
    changed_files = {l.strip() for l in open(sys.argv[3]) if l.strip().endswith(".py") and not is_test(l)}
    out = {}
    out["index"] = {k: dict(defs=len(t.defs), entries=len(t.entries), call_sites=t.total, unresolved=t.unresolved)
                    for k, t in (("base", base), ("head", head))}
    added = sorted(q for q in head.defs if q not in base.defs and head.defs[q][0] in changed_files)
    removed = sorted(q for q in base.defs if q not in head.defs)
    changed = sorted(q for q in head.defs if q in base.defs and head.defs[q][2] != base.defs[q][2])
    sig_changed = [q for q in changed if head.defs[q][3] != base.defs[q][3]]
    out["symbols"] = dict(added=len(added), removed=len(removed), body_changed=len(changed), signature_changed=len(sig_changed))
    be = {(a, b) for a, bs in base.calls.items() for b in bs}
    he = {(a, b) for a, bs in head.calls.items() for b in bs}
    e_add, e_rem = he - be, be - he
    out["edges"] = dict(added=len(e_add), removed=len(e_rem))

    def fmod(q):
        return q.split(":")[0]
    m_add = defaultdict(int); m_rem = defaultdict(int)
    for a, b in e_add:
        if fmod(a) != fmod(b): m_add[(fmod(a), fmod(b))] += 1
    for a, b in e_rem:
        if fmod(a) != fmod(b): m_rem[(fmod(a), fmod(b))] += 1
    bm = {(fmod(a), fmod(b)) for a, b in be}; hm = {(fmod(a), fmod(b)) for a, b in he}
    new_dep = sorted(k for k in m_add if k not in bm)
    gone_dep = sorted(k for k in m_rem if k not in hm)
    out["module_deps"] = dict(new=len(new_dep), gone=len(gone_dep))

    # entry points whose reachable set contains a touched symbol (reverse BFS, per tree)
    def reach(tree, seeds, depth=8):
        rev = defaultdict(set)
        for a, bs in tree.calls.items():
            for b in bs: rev[b].add(a)
        seen = {s: 0 for s in seeds}; dq = deque(seeds); hit = {}
        parent = {}
        while dq:
            x = dq.popleft()
            if x in tree.entries: hit[x] = seen[x]
            if seen[x] >= depth: continue
            for y in rev[x]:
                if y not in seen:
                    seen[y] = seen[x] + 1; parent[y] = x; dq.append(y)
        return hit, parent
    touched_head = set(added) | set(changed)
    touched_base = set(removed) | set(changed)
    hh, hp = reach(head, touched_head); bh, _ = reach(base, touched_base)
    out["entrypoints"] = dict(reach_touched_head=len(hh), reach_touched_base=len(bh),
                              new_entries=sorted(q for q in head.entries if q not in base.entries),
                              removed_entries=sorted(q for q in base.entries if q not in head.entries))
    out["detail"] = dict(
        added=added, removed=removed, signature_changed=[(q, base.defs[q][3], head.defs[q][3]) for q in sig_changed],
        new_module_deps=new_dep, gone_module_deps=gone_dep,
        entry_hits=sorted(((head.entries[q][1], q, d) for q, d in hh.items()), key=lambda x: x[2]),
    )
    # paths: entry -> ... -> touched symbol (head)
    paths = []
    for q in sorted(hh, key=hh.get):
        chain = [q]
        while chain[-1] in hp: chain.append(hp[chain[-1]])
        paths.append(chain)
    out["detail"]["paths"] = paths
    json.dump(out, open("flowdiff.json", "w"), indent=1)
    print(json.dumps({k: v for k, v in out.items() if k != "detail"}, indent=1))


if __name__ == '__main__':
    main()
