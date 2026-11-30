"""Check a plan file before it is drawn.

A plan is written by a model, so it is read with care: every field is checked for its kind, words
that mean the same are read as meant (`added` for `new`, `./a.py` for `a.py`), and every place
where the plan meets today's code is compared with it. Each problem is one line that names the
place and says what to write instead, so the model that wrote the plan can fix it by itself.
A plan with a problem is not drawn. `check` returns the plan in one fixed form, which is all
`plan.build` reads.
"""

from __future__ import annotations

import difflib
import json
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any, NamedTuple

from changemap import readers
from changemap.errors import ChangemapError
from changemap.readers.base import Func
from changemap.snapshot import Snapshot

Data = dict[str, Any]

STATUS = {
    "new": "new",
    "added": "new",
    "add": "new",
    "create": "new",
    "created": "new",
    "changed": "changed",
    "change": "changed",
    "modified": "changed",
    "edited": "changed",
    "updated": "changed",
    "deleted": "deleted",
    "delete": "deleted",
    "removed": "deleted",
    "remove": "deleted",
    "gone": "deleted",
}
ENTRY_STATUS = {"new": "added", "changed": "changed", "deleted": "removed"}  # an entry's words, kept as before
SAMPLE = "billing/api.py:create_invoice"
VAR_SAMPLE = "TAX_RATE"
VARIABLE = re.compile(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)*")  # RATE, Limits.MAX
MAX_PROBLEMS = 60  # lines printed; the count of the rest is said


class Checked(NamedTuple):
    plan: Data  # the plan in its fixed form; only good when `problems` is empty
    problems: list[str]
    warnings: list[str]


def read(path: Path) -> Any:
    """The plan file as JSON."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ChangemapError(f"Could not read the plan file {path}. Check the path.") from None
    except OSError:
        raise ChangemapError(f"Could not read the plan file {path}. Check the path.") from None
    except UnicodeDecodeError:
        raise ChangemapError(f"The plan file {path} is not text in UTF-8.") from None
    except json.JSONDecodeError as bad:
        raise ChangemapError(
            f"The plan file {path} is not valid JSON (line {bad.lineno}). Fix it and try again."
        ) from None


def load(path: Path, today: Snapshot) -> tuple[Data, list[str]]:
    """The checked plan and the warnings. Raises ChangemapError with every problem, one per line."""
    raw = read(path)
    done = check(raw, today)
    if done.problems:
        raise ChangemapError(said(path, done.problems, _built_hint(path, raw, done.problems)))
    return done.plan, done.warnings


EXISTS = "is marked new, but the file exists today."


def _built_hint(path: Path, raw: Any, problems: list[str]) -> str:
    """A plan whose new files exist is most often a plan that is being built: say how to see it against the code."""
    if not any(EXISTS in line for line in problems):
        return ""
    from changemap import answers  # here, because answers reads plans

    saved = answers.read(answers.file_for(path))
    base = (saved or {}).get("on") or (raw.get("base_sha") if isinstance(raw, dict) else "")
    base = base[:7] if isinstance(base, str) and base else "BASE"
    where = "" if base != "BASE" else " BASE is the commit the plan was written on."
    command = f"changemap --plan {path} {base} HEAD"
    return f"If the code for this plan is already being written, see the plan against it: {command}.{where}"


def said(path: Path, problems: list[str], hint: str = "") -> str:
    """The problems as the command prints them: a count, then one per line."""
    count = len(problems)
    lines = [f"The plan file {path} has {count} problem{'' if count == 1 else 's'}. Nothing was drawn."]
    lines += problems[:MAX_PROBLEMS]
    if count > MAX_PROBLEMS:
        lines.append(f"... and {count - MAX_PROBLEMS} more.")
    if hint:
        lines.append(hint)
    return "\n".join(lines)


def check(raw: Any, today: Snapshot) -> Checked:
    """Compare a plan with what a plan may hold and with the code at `today`."""
    checker = _Check(today)
    plan = checker.run(raw)
    return Checked(plan, checker.problems, checker.warnings)


def clean_path(written: str) -> str:
    """A path as git writes it: forward slashes, no `./` in front."""
    path = written.strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    while "//" in path:
        path = path.replace("//", "/")
    return path


def split_id(written: str) -> tuple[str, str]:
    """`path:function` in two. Arguments written after the name are dropped."""
    path, _, name = written.partition(":")
    return clean_path(path), name.split("(")[0].strip()


class _Check:
    def __init__(self, today: Snapshot):
        self.today = today
        self.problems: list[str] = []
        self.warnings: list[str] = []
        self._funcs: dict[str, dict[str, Func] | None] = {}
        self._vars: dict[str, dict[str, Func]] = {}
        self._linked: set[tuple[str, str]] | None = None
        self.unsure: set[str] = set()  # planned files whose function list could not be read

    # small helpers --------------------------------------------------------------------------

    def bad(self, where: str, what: str) -> None:
        self.problems.append(f"{where}: {what}")

    def functions_today(self, path: str) -> dict[str, Func] | None:
        """The functions of today's file by name. None when there is no such file or no reader reads it."""
        if path not in self._funcs:
            found: dict[str, Func] | None = None
            self._vars[path] = {}
            reader = readers.for_path(path)
            if path in self.today.files and reader:
                self.today.load_text([path])
                text = self.today.text(path)
                record = reader.parse(text.encode()) if text is not None else None
                if record is not None:
                    found = {f.qual: f for f in record.funcs if not f.var}
                    self._vars[path] = {f.qual: f for f in record.funcs if f.var}
            self._funcs[path] = found
        return self._funcs[path]

    def variables_today(self, path: str) -> dict[str, Func]:
        """The variables of today's file by name (`RATE`, `Class.FIELD`); none when the file is not read."""
        self.functions_today(path)
        return self._vars[path]

    def linked(self, a: str, b: str) -> bool | None:
        """Does today's code call from file `a` into file `b`? None when changemap does not read one of them."""
        index = self.today.index
        if a not in index.names or b not in index.names:
            return None
        if self._linked is None:
            self._linked = {
                (caller.split(":")[0], callee.split(":")[0])
                for caller, callees in index.calls.items()
                for callee in callees
            }
        return (index.names[a], index.names[b]) in self._linked

    def text(self, holder: Data, key: str, where: str) -> str:
        value = holder.get(key, "")
        if value is None:
            return ""
        if not isinstance(value, str):
            self.bad(where, f"`{key}` must be text.")
            return ""
        return value.strip()

    def items(self, holder: Data, key: str, where: str) -> list[Any]:
        value = holder.get(key, [])
        if isinstance(value, list):
            return value
        kind = "is null" if value is None else "is text" if isinstance(value, str) else "is not a list"
        self.bad(where, f"`{key}` {kind}. Write a list: [...]. An empty list is [].")
        return []

    def step(self, holder: Data, where: str) -> int:
        value = holder.get("step", 1)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            self.bad(where, "`step` must be a whole number from 1 up. It is the place in the build order.")
            return 1
        return value

    def word(self, value: Any, where: str) -> str | None:
        """A status word as `new`, `changed` or `deleted`; None, with a problem, for anything else."""
        if isinstance(value, str) and value.strip().lower() in STATUS:
            return STATUS[value.strip().lower()]
        shown = json.dumps(value, ensure_ascii=False)
        self.bad(where, f"`status` is {shown}. Use new, changed or deleted.")
        return None

    def path(self, value: Any, where: str, key: str = "path") -> str | None:
        if not isinstance(value, str) or not value.strip():
            self.bad(where, f"`{key}` must be a file path from the top of the repository, such as billing/api.py.")
            return None
        path = clean_path(value)
        if path.startswith("/") or ".." in path.split("/") or (len(path) > 1 and path[1] == ":"):
            self.bad(where, f"`{key}` is {value!r}. Write the path from the top of the repository.")
            return None
        return path

    def close(self, name: str, among: Iterable[str]) -> str:
        found = difflib.get_close_matches(name, sorted(among), n=1)
        return f" The closest is {found[0]}." if found else ""

    # the plan ---------------------------------------------------------------------------------

    def run(self, raw: Any) -> Data:
        plan: Data = {
            "title": "",
            "note": "",
            "base_sha": "",
            "modules": [],
            "links": [],
            "entries": [],
            "parts": [],
        }
        if not isinstance(raw, dict):
            self.bad("plan", 'the file must hold one object: {"title": "...", "modules": [...]}.')
            return plan
        if raw.get("version", 1) not in (1, 2):
            self.bad("plan", f"`version` is {raw.get('version')!r}. This changemap reads versions 1 and 2.")
        for key in ("title", "note", "base_sha"):
            plan[key] = self.text(raw, key, "plan")
        if not isinstance(raw.get("modules"), list):
            self.bad("plan", "needs a list called modules, each with a path.")
            return plan
        planned = self.modules(raw["modules"])
        plan["modules"] = list(planned.values())
        self.calls(planned)
        self.uses(planned)
        plan["links"] = self.links(self.items(raw, "links", "plan"), planned)
        plan["entries"] = self.entries(self.items(raw, "entries", "plan"), planned)
        plan["parts"] = self.parts(self.items(raw, "parts", "plan"), planned)
        base = plan["base_sha"]
        if base and not (self.today.sha.startswith(base) or base.startswith(self.today.sha)):
            self.warnings.append(
                f"The plan says it was written on commit {base[:7]}. It is drawn on {self.today.sha[:7]}."
            )
        if plan["parts"]:
            in_part = {step for part in plan["parts"] for step in part["steps"]}
            alone = [f"{m['path']}:{f['name']}" for m in plan["modules"] for f in m["functions"]]
            alone = [name for name in alone if name not in in_part]
            if alone:
                shown = ", ".join(alone[:5]) + (f" and {len(alone) - 5} more" if len(alone) > 5 else "")
                self.warnings.append(
                    f"{len(alone)} planned function{'' if len(alone) == 1 else 's'} in no part of the plan: {shown}. "
                    "The page lists them apart. Name each in the `steps` of a part."
                )
        return plan

    def modules(self, raw: list[Any]) -> dict[str, Data]:
        planned: dict[str, Data] = {}
        for i, item in enumerate(raw):
            where = f"modules[{i}]"
            if not isinstance(item, dict):
                self.bad(where, 'must be an object: {"path": "...", "status": "new", "functions": [...]}.')
                continue
            path = self.path(item.get("path"), where)
            if path is None:
                continue
            where = f"{where} {path}"
            if path in planned:
                self.bad(where, "this path is listed twice. Keep one.")
                continue
            exists = path in self.today.files
            status: str | None = "changed" if exists else "new"
            if item.get("status") is not None:
                status = self.word(item["status"], where)
            if status == "new" and exists:
                self.bad(where, f"{EXISTS} Use changed.")
                status = "changed"  # read the rest as if it said so, so one mistake is one line
            elif status in ("changed", "deleted") and not exists:
                hint = self.close(path, self.today.files)
                self.bad(where, f"is marked {status}, but there is no such file today. Check the path.{hint}")
            group = item.get("group")
            if group is not None and not isinstance(group, str):
                self.bad(where, "`group` must be text, the name of the folder box to draw the file in.")
                group = None
            fns = self.functions(item, path, status or "changed", where)
            planned[path] = {
                "path": path,
                "status": status or "changed",
                "group": group.strip() if group else None,
                "step": self.step(item, where),
                "why": self.text(item, "why", where),
                "functions": fns,
                "variables": self.variables(item, path, status or "changed", where, {f["name"] for f in fns}),
            }
        return planned

    def functions(self, item: Data, path: str, status: str, where: str) -> list[Data]:
        today = self.functions_today(path)
        out: list[Data] = []
        names: set[str] = set()
        if not isinstance(item.get("functions", []), list):
            self.unsure.add(path)
        for j, written in enumerate(self.items(item, "functions", where)):
            at = f"{where} functions[{j}]"
            fn = {"sig": written} if isinstance(written, str) else written
            if not isinstance(fn, dict):
                self.bad(at, 'must be text such as "total(items)", or an object with `sig`.')
                continue
            sig = fn.get("sig", fn.get("name"))
            if not isinstance(sig, str) or not sig.split("(")[0].strip():
                self.bad(at, '`sig` must be the function as it will be written, such as "total(items)".')
                continue
            name = sig.split("(")[0].strip()
            at = f"{where} {name}"
            if name in names:
                self.bad(at, "this function is listed twice. Keep one.")
                continue
            names.add(name)
            there = today is not None and name in today
            said = self.word(fn["status"], at) if fn.get("status") is not None else None
            if status in ("new", "deleted"):
                if said not in (None, status):
                    self.bad(at, f"is marked {said} in a file the plan marks {status}. Drop its `status`.")
                kind = status
            elif said is None:
                kind = "changed" if there else "new"
            else:
                kind = said
                if today is not None and said == "new" and there:
                    self.bad(at, "is marked new, but today's file has a function of that name. Use changed.")
                elif today is not None and said != "new" and not there:
                    self.bad(
                        at, f"is marked {said}, but today's file has no function of that name.{self.close(name, today)}"
                    )
            if kind == "deleted" and status == "deleted" and today is not None and not there:
                self.bad(
                    at, f"is to be deleted, but today's file has no function of that name.{self.close(name, today)}"
                )
            steps: list[Data] = []
            for k, step in enumerate(self.items(fn, "steps", at)):
                if isinstance(step, str) and step.strip():
                    steps.append({"text": step.strip()})
                elif isinstance(step, dict) and isinstance(step.get("call"), str):
                    steps.append({"call": step["call"], "text": self.text(step, "text", f"{at} steps[{k}]")})
                elif isinstance(step, dict) and isinstance(step.get("text"), str) and step["text"].strip():
                    steps.append({"text": step["text"].strip()})
                else:
                    self.bad(f"{at} steps[{k}]", f'must be plain words, or a call: {{"call": "{SAMPLE}"}}.')
            calls = list(self.items(fn, "calls", at))
            out.append(
                {
                    "name": name,
                    "sig": sig.strip(),
                    "status": kind,
                    "does": self.text(fn, "does", at),
                    "steps": steps,
                    "calls": calls,
                    "today": today.get(name) if today else None,
                }
            )
        return out

    def variables(self, item: Data, path: str, status: str, where: str, taken: set[str]) -> list[Data]:
        """A file's planned variables, checked like its functions: the same words, the same rules about today's file."""
        listed = self.items(item, "variables", where)
        reader = readers.for_path(path)
        if listed and (reader is None or reader.language != "Python"):
            self.bad(where, "has `variables`, which are read in Python files only. Drop them.")
            return []
        today = self.variables_today(path) if path in self.today.files else None
        out: list[Data] = []
        names: set[str] = set()
        for j, written in enumerate(listed):
            at = f"{where} variables[{j}]"
            if not isinstance(written, dict):
                self.bad(at, f'must be an object: {{"name": "{VAR_SAMPLE}", "status": "new", "value": "..."}}.')
                continue
            name = written.get("name")
            if not isinstance(name, str) or not VARIABLE.fullmatch(name.strip()):
                self.bad(at, f"`name` must be the variable as the code writes it, such as {VAR_SAMPLE} or Limits.MAX.")
                continue
            name = name.strip()
            at = f"{where} {name}"
            if name in names or name in taken:
                self.bad(at, "this name is listed twice in the file, as a variable or a function. Keep one.")
                continue
            names.add(name)
            there = today is not None and name in today
            said = self.word(written["status"], at) if written.get("status") is not None else None
            if status in ("new", "deleted"):
                if said not in (None, status):
                    self.bad(at, f"is marked {said} in a file the plan marks {status}. Drop its `status`.")
                kind = status
            elif said is None:
                kind = "changed" if there else "new"
            else:
                kind = said
                if today is not None and said == "new" and there:
                    self.bad(at, "is marked new, but today's file has a variable of that name. Use changed.")
                elif today is not None and said != "new" and not there:
                    self.bad(
                        at, f"is marked {said}, but today's file has no variable of that name.{self.close(name, today)}"
                    )
            if kind == "deleted" and status == "deleted" and today is not None and not there:
                self.bad(
                    at, f"is to be deleted, but today's file has no variable of that name.{self.close(name, today)}"
                )
            value = self.text(written, "value", at).split("\n")[0].strip()
            if kind != "deleted" and not value:
                self.bad(
                    at, f"needs `value`: the line that sets it, as it will be written, such as {VAR_SAMPLE} = 0.2."
                )
            used = list(self.items(written, "used_by", at))
            if kind == "deleted" and used:
                self.bad(at, "is to be deleted, so it cannot have `used_by`. Drop it.")
                used = []
            out.append(
                {
                    "name": name,
                    "status": kind,
                    "value": value,
                    "does": self.text(written, "does", at),
                    "used_by": used,
                    "today": today.get(name) if today else None,
                }
            )
        return out

    def target(
        self, written: Any, where: str, planned: dict[str, Data], calling: bool, variables: bool = False
    ) -> str | None:
        """A function named as `path:function`, as "path:function" in its clean form; None with a problem.
        With `variables`, a variable of the plan or of today's file is found too."""
        if not isinstance(written, str) or ":" not in written:
            shown = json.dumps(written, ensure_ascii=False)
            self.bad(where, f"{shown} does not name a function. Write path:function, such as {SAMPLE}.")
            return None
        path, name = split_id(written)
        if not path or not name:
            self.bad(where, f'"{written}" does not name a function. Write path:function, such as {SAMPLE}.')
            return None
        today = self.functions_today(path)
        if variables and today is not None:
            today = {**today, **self.variables_today(path)}
        if path in self.unsure:
            return f"{path}:{name}"
        if path in planned:
            mine = planned[path]["functions"] + (planned[path]["variables"] if variables else [])
            fn = next((f for f in mine if f["name"] == name), None)
            if fn:
                if calling and fn["status"] == "deleted":
                    self.bad(where, f"calls {path}:{name}, which the plan deletes.")
                    return None
                return f"{path}:{name}"
            if planned[path]["status"] != "new" and (today is None or name in today):
                return f"{path}:{name}"
            names = {f["name"] for f in mine} | set(today or ())
            self.bad(where, f"{path} has no function {name} in the plan or in today's code.{self.close(name, names)}")
            return None
        if path in self.today.files:
            if today is None or name in today:
                return f"{path}:{name}"
            self.bad(
                where, f"{path} has no function {name} today, and the plan does not add it.{self.close(name, today)}"
            )
            return None
        among = set(planned) | set(self.today.files)
        self.bad(where, f"{path} is not in the plan and not in today's code.{self.close(path, among)}")
        return None

    def calls(self, planned: dict[str, Data]) -> None:
        """Every call a planned function names, checked and written one way. A call in the steps is a call."""
        for path, module in planned.items():
            for fn in module["functions"]:
                where = f"{path} {fn['name']}"
                found: list[str] = []
                for step in fn["steps"]:
                    if "call" in step:
                        to = self.target(step["call"], f"{where} steps", planned, True)
                        if to:
                            step["call"] = to
                            if to not in found:
                                found.append(to)
                        else:
                            step["text"] = step["text"] or str(step.pop("call"))
                            step.pop("call", None)
                for written in fn["calls"]:
                    to = self.target(written, f"{where} calls", planned, True)
                    if to and to not in found:
                        found.append(to)
                if fn["status"] == "deleted" and found:
                    self.bad(where, "is to be deleted, so it cannot have calls. Drop `calls` and `steps`.")
                    found = []
                fn["calls"] = [c for c in found if c != f"{path}:{fn['name']}"]

    def uses(self, planned: dict[str, Data]) -> None:
        """The functions each planned variable says use it, checked and written as `path:function`."""
        for path, module in planned.items():
            for var in module["variables"]:
                where = f"{path} {var['name']} used_by"
                found: list[str] = []
                for written in var["used_by"]:
                    to = self.target(written, where, planned, False)
                    if to and to not in found:
                        at, name = split_id(to)
                        if any(
                            f["name"] == name and f["status"] == "deleted"
                            for f in planned.get(at, {}).get("functions", ())
                        ):
                            self.bad(where, f"{to} is deleted by the plan, so it cannot use a variable.")
                        else:
                            found.append(to)
                var["used_by"] = found

    def links(self, raw: list[Any], planned: dict[str, Data]) -> list[Data]:
        out: list[Data] = []
        seen: set[tuple[str, str]] = set()
        for i, link in enumerate(raw):
            where = f"links[{i}]"
            if not isinstance(link, dict):
                self.bad(where, 'must be an object: {"from": "a.py", "to": "b.py"}.')
                continue
            a, b = self.path(link.get("from"), where, "from"), self.path(link.get("to"), where, "to")
            if a is None or b is None:
                continue
            where = f"{where} {a} -> {b}"
            removed = False
            if link.get("status") is not None:
                said = link["status"].strip().lower() if isinstance(link["status"], str) else None
                if said in ("kept", "keep", "same"):
                    removed = False
                elif said in STATUS:
                    removed = STATUS[said] == "deleted"
                else:
                    shown = json.dumps(link["status"], ensure_ascii=False)
                    self.bad(where, f"`status` is {shown}. Leave it out, or use removed.")
            ok = True
            for end in (a, b):
                if end not in planned and end not in self.today.files:
                    among = set(planned) | set(self.today.files)
                    self.bad(where, f"{end} is not in the plan and not in today's code.{self.close(end, among)}")
                    ok = False
            if not ok or (a, b) in seen or a == b:
                continue
            seen.add((a, b))
            there = self.linked(a, b)
            if removed and there is False:
                self.bad(where, "is marked removed, but today's code has no call from the first file into the second.")
                continue
            out.append({"from": a, "to": b, "removed": removed, "today": bool(there)})
        return out

    def entries(self, raw: list[Any], planned: dict[str, Data]) -> list[Data]:
        out: list[Data] = []
        labels: set[str] = set()
        for i, entry in enumerate(raw):
            where = f"entries[{i}]"
            if not isinstance(entry, dict):
                self.bad(where, 'must be an object: {"label": "POST /invoices", "kind": "route", "status": "added"}.')
                continue
            label = entry.get("label")
            if not isinstance(label, str) or not label.strip():
                self.bad(where, '`label` must be text, such as "POST /invoices" or the name of a command.')
                continue
            label = " ".join(label.split())
            where = f"{where} {label}"
            if label in labels:
                self.bad(where, "this label is listed twice. Keep one.")
                continue
            labels.add(label)
            status = self.word(entry["status"], where) if entry.get("status") is not None else "new"
            module = None
            if entry.get("module") is not None:
                module = self.path(entry["module"], where, "module")
                if module is not None and module not in planned and module not in self.today.files:
                    among = set(planned) | set(self.today.files)
                    self.bad(
                        where,
                        f"its module {module} is not in the plan and not in today's code.{self.close(module, among)}",
                    )
                    module = None
            out.append(
                {
                    "label": label,
                    "kind": self.text(entry, "kind", where),
                    "status": ENTRY_STATUS[status or "new"],
                    "module": module,
                    "step": self.step(entry, where),
                    "why": self.text(entry, "why", where),
                }
            )
        return out

    def parts(self, raw: list[Any], planned: dict[str, Data]) -> list[Data]:
        out: list[Data] = []
        titles: set[str] = set()
        for i, part in enumerate(raw):
            where = f"parts[{i}]"
            if not isinstance(part, dict):
                self.bad(where, f'must be an object: {{"title": "...", "why": "...", "steps": ["{SAMPLE}"]}}.')
                continue
            title = part.get("title")
            if not isinstance(title, str) or not title.strip():
                self.bad(where, "`title` must be text: what this part of the plan does, in a few words.")
                continue
            title = " ".join(title.split())
            where = f"{where} {title}"
            if title in titles:
                self.bad(where, "two parts have this title. Give each its own.")
                continue
            titles.add(title)
            if "steps" in part and "functions" in part:
                self.bad(where, "has both `steps` and `functions`. Keep `steps`: the functions in the order they run.")
            skim = part.get("skim", False)
            if not isinstance(skim, bool):
                self.bad(where, "`skim` must be true or false.")
                skim = False
            steps: list[str] = []
            for written in self.items(part, "steps" if "steps" in part else "functions", where):
                to = self.target(written, f"{where} steps", planned, False, True)
                if to and to not in steps:
                    steps.append(to)
            if not steps and not any(p.startswith(where) for p in self.problems):
                self.bad(where, f'has no steps. List its functions in the order they run: ["{SAMPLE}"].')
            out.append({"title": title, "why": self.text(part, "why", where), "skim": skim, "steps": steps})
        return out
