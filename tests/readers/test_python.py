"""The Python reader: what it writes for each rule, and that the linker can follow it."""

from __future__ import annotations

from changemap.reader import Index, Tally
from changemap.readers import finish
from changemap.readers.base import Func, Record
from changemap.readers.python import PythonReader, scripts

READER = PythonReader()


def read(source: str, path: str = "pkg/mod.py") -> Record:
    record = READER.parse(source.encode())
    assert record is not None
    return finish(path, record)


def index(files: dict[str, str]) -> Index:
    return Index({path: read(text, path) for path, text in files.items()})


def funcs(source: str) -> dict[str, Func]:
    return {f.qual: f for f in read(source).funcs}


def test_what_a_call_gives_back_and_what_self_holds_are_followed() -> None:
    found = index(
        {
            "pkg/repo.py": "class Repo:\n    def save(self) -> None: ...\n",
            "pkg/make.py": "from .repo import Repo\n\ndef make() -> Repo:\n    return Repo()\n",
            "pkg/use.py": (
                "from .make import make\nfrom .repo import Repo\n\n"
                "class Service:\n"
                "    def __init__(self, repo: Repo):\n        self.repo = repo\n"
                "    def run(self):\n"
                "        self.repo.save()\n"
                "        make().save()\n"
                "        thing = make()\n        thing.save()\n"
                "        for each in self.items:\n            each.save()\n"
            ),
        }
    )
    run = "pkg.use:Service.run"
    assert found.calls[run] == {"pkg.repo:Repo.save", "pkg.make:make"} and found.tally[run] == Tally(
        5, 1, 0
    )  # `each` is unknown


def test_super_cls_and_a_class_the_code_checks_with_isinstance() -> None:
    found = index(
        {
            "pkg/base.py": "class Base:\n    def __init__(self): ...\n    def go(self): ...\n",
            "pkg/other.py": "class Other:\n    def go(self): ...\n",
            "pkg/sub.py": (
                "from .base import Base\n\nclass Sub(Base):\n"
                "    def __init__(self):\n        super().__init__()\n"
                "    @classmethod\n    def build(cls):\n        return cls()\n"
                "    def check(self, x):\n        if isinstance(x, Sub):\n            x.go()\n        x.go()\n"
            ),
        }
    )
    assert found.calls["pkg.sub:Sub.__init__"] == {"pkg.base:Base.__init__"}
    assert found.calls["pkg.sub:Sub.build"] == {"pkg.sub:Sub.__init__"}
    assert found.calls["pkg.sub:Sub.check"] == {"pkg.base:Base.go"}  # only inside the isinstance branch
    assert found.tally["pkg.sub:Sub.check"] == Tally(1, 0, 1)


def test_a_name_that_is_assigned_two_classes_is_not_typed() -> None:
    found = funcs("def f(flag):\n    x = A()\n    if flag:\n        x = B()\n    x.go()\n    y = A()\n    y.go()\n")
    assert found["f"].types == {"y": "A"}


def test_a_relative_import_names_its_module_exactly_and_the_standard_library_is_not_the_project() -> None:
    record = read("from . import a\nfrom ..b import c\nimport json\n", "pkg/sub/mod.py")
    assert record.imports == {"a": "/pkg.sub:a", "c": "/pkg.b:c", "json": "/json:"}


def test_entry_points() -> None:
    record = read(
        "from litestar import get\n"
        "from django.urls import path\n"
        "router = APIRouter(prefix='/items')\n"
        "@router.get('/{id}')\ndef one(): ...\n"
        "@click.command()\ndef sync(): ...\n"
        "@shared_task\ndef later(): ...\n"
        "@receiver(post_save)\ndef saved(sender): ...\n"
        "urlpatterns = [path('items/', views.index)]\n"
        "if __name__ == '__main__':\n    one()\n"
    )
    entries = {f.qual: f.entry for f in record.funcs}
    assert entries["one"] == ("route", "GET /items/{id}") and entries["sync"] == ("command", "command sync")
    assert entries["later"] == ("task", "task later") and entries["saved"] == ("event", "event post_save")
    assert entries["__main__"] == ("main", "main")
    assert [(k, label, c.name) for k, label, c in record.routes] == [("route", "ANY /items/", "index")]


def test_argparse_sub_commands_and_the_scripts_of_a_manifest_are_commands() -> None:
    record = read(
        "def build(sub):\n"
        "    sub.add_parser('run').set_defaults(func=run)\n"
        "    p = sub.add_parser('init')\n"
        "    p.set_defaults(func=cli.setup)\n"
        "def main(args):\n"
        "    if args.cmd == 'stop':\n        return halt(args)\n"
        "    if args.cmd == 'run':\n        sys.exit(run(args))\n"
    )
    assert sorted((label, c.name) for _, label, c in record.routes) == [
        ("command init", "setup"),
        ("command run", "run"),
        ("command run", "run"),
    ]  # `stop` was never made a sub-command, so its branch says nothing
    text = (
        "[project]\nname = 'x'\n[project.scripts]\nx = 'pkg.cli:main'  # one\n"
        "'y-z' = \"pkg.other:run [extra]\"\n[tool.x]\na = 'b:c'\n"
    )
    assert scripts(text) == [("x", "pkg.cli", "main"), ("y-z", "pkg.other", "run")]


def test_a_management_command_is_named_by_its_file() -> None:
    source = "class Command(BaseCommand):\n    def handle(self): ...\n"
    assert read(source, "app/management/commands/sync.py").funcs[0].entry == ("command", "command sync")
    assert read(source, "app/other.py").funcs[0].entry is None


def test_an_annotation_with_nothing_inside_it_does_not_stop_the_reader() -> None:
    assert read("x: Optional[()] = f()\n\ndef g(a: Union[()]): ...\n").funcs
