from __future__ import annotations

import pytest

from changemap.reader import Index
from changemap.readers.base import Call, Func, Record
from changemap.readers.typescript import TypeScriptReader

READER = TypeScriptReader()


def read(source: str) -> Record:
    record = READER.parse(source.encode())
    assert record is not None
    return record


def funcs(source: str) -> dict[str, Func]:
    return {f.qual: f for f in read(source).funcs}


def test_function_shapes_and_names() -> None:
    found = funcs(
        """
export function plain(a: number): string { function inner() { hidden(); } return inner(); }
const arrow = async (x) => x;
let expr = function () {};
export default () => 1;
class Box {
  static make() {}
  get size() { return 1; }
  set size(v) {}
  constructor() {}
  handler = () => 1;
}
const api = { list: () => 1, get() {}, nested: { deep() {} } };
exports.old = function () {};
Legacy.prototype.run = function () {};
export const Card = ({ id }: Props) => <div />;
export const Memo = React.memo(() => <i />);
"""
    )
    assert set(found) == {
        "plain", "arrow", "expr", "default", "Box.make", "Box.get size", "Box.set size", "Box.constructor",
        "Box.handler", "api.list", "api.get", "api.nested.deep", "old", "Legacy.run", "Card", "Memo",
    }  # fmt: skip
    assert found["plain"].sig == "a: number -> string"
    assert [c.name for c in found["plain"].calls] == [
        "hidden",
        "inner",
    ]  # `inner` is not listed; its calls are `plain`'s
    assert found["Box.make"].cls == "Box" and found["api.nested.deep"].cls == "api.nested"


def test_lines_include_decorators_and_export() -> None:
    found = funcs(
        "@Controller()\nexport class A {\n  @Get('x')\n  @Auth()\n  run() {\n  }\n}\nexport const f = () => {\n}\n"
    )
    assert (found["A.run"].line, found["A.run"].start, found["A.run"].end) == (5, 3, 6)
    assert (found["f"].line, found["f"].start, found["f"].end) == (8, 8, 9)


def test_digest_ignores_comments_and_layout_only() -> None:
    a = funcs("function f(a) { return g(a); }")["f"]
    b = funcs("/** doc */\nfunction f(a) {\n  // why\n  return g( a )\n}")["f"]
    c = funcs("function f(a) { return h(a); }")["f"]
    assert a.digest == b.digest != c.digest
    assert READER.same_but_docs("run(a) { /* x */ return 1 }", "run(a) {\n return 1; // y\n}")
    assert not READER.same_but_docs("run(a) { return 1 }", "run(a) { return 2 }")


def test_calls_in_written_order() -> None:
    calls = funcs(
        """
class A {
  run() { a(); this.b(); x?.c(); p.q.d(); new Foo(); ns.make(); this.r.e(); <Panel />; <div />; }
}
"""
    )["A.run"].calls
    assert [(c.kind, c.name, c.base) for c in calls] == [
        ("name", "a", None), ("attr", "b", "self"), ("attr", "c", "x"), ("attr", "d", None),
        ("name", "Foo", None), ("attr", "make", "ns"), ("attr", "e", "self.r"), ("name", "Panel", None),
    ]  # fmt: skip


def test_imports_in_every_form() -> None:
    record = read(
        """
import Def, { a as b, c } from "../svc/user.js";
import * as ns from "@/lib/x/index";
import fs from "node:fs";
import q = require("./q");
const { d, e: f } = require("./m");
const g = require("./g").h;
export { z as y } from "./z";
export * from "./barrel";
"""
    )
    assert record.imports == {
        "Def": "../svc/user.js:default",
        "b": "../svc/user.js:a",
        "c": "../svc/user.js:c",
        "ns": "lib.x:",
        "fs": "node.fs:default",
        "q": "./q:",
        "d": "./m:d",
        "f": "./m:e",
        "g": "./g:h",
        "y": "./z:z",
        "*./barrel": "./barrel:*",
    }  # relative ones are as written: `finish` resolves them with the file's folder
    resolved = READER.finish("web/src/a.ts", record).imports
    assert resolved["Def"] == "/web.svc.user:default" and resolved["*./barrel"] == "/web.src.barrel:*"


def test_types_from_parameters_properties_and_new() -> None:
    source = """
class A {
  private store: Store;
  constructor(private readonly repo: Repo<User>, plain: Plain) { this.cache = new Cache(); }
  run(svc: ns.Service) { const q = new Queue(); const n: Net = make(); }
}
"""
    found = funcs(source)
    assert found["A.constructor"].types["repo"] == "Repo"
    assert found["A.run"].types == {"svc": "Service", "q": "Queue", "n": "Net"}
    assert read(source).members == {"A": {"store": "Store", "repo": "Repo", "cache": "Cache"}}


def test_express_routes() -> None:
    record = read(
        """
import { list } from "./users";
app.get("/ping", (req, res) => { res.send(); });
router.post("/users", auth, create);
router.get("/users", list);
axios.get("/users", config);
function create() {}
"""
    )
    by_entry = {f.entry: f for f in record.funcs if f.entry}
    assert by_entry[("route", "GET /ping")].calls == [Call("attr", "send", "res", 3)]
    assert by_entry[("route", "POST /users")].qual == "create"
    assert record.routes == [("route", "GET /users", Call("name", "list", None, 5))]  # the handler is elsewhere
    assert len(by_entry) == 2


def test_nest_decorators() -> None:
    found = funcs(
        """
@Controller("cats")
export class CatsController {
  @Get() all() {}
  @Post(":id") one() {}
  @OnEvent("cat.born") born() {}
  @Cron("0 * * * *") tick() {}
  @Process() work() {}
}
"""
    )
    assert found["CatsController.all"].entry == ("route", "GET /cats")
    assert found["CatsController.one"].entry == ("route", "POST /cats/:id")
    assert found["CatsController.born"].entry == ("event", "event cat.born")
    assert found["CatsController.tick"].entry == ("task", "cron 0 * * * *")
    assert found["CatsController.work"].entry == ("task", "process CatsController.work")


def test_events_and_workers() -> None:
    record = read(
        """
bus.on("saved", (doc) => { index(doc); });
export function save() { bus.emit("saved", 1); socket.on("data", noop); }
new Worker("mail", async (job) => { send(job); });
"""
    )
    assert record.emits == [("save", "saved", 3)]
    assert {f.entry for f in record.funcs if f.entry} == {("event", "event saved"), ("task", "worker mail")}


def test_consts_are_short_literals() -> None:
    record = read('const LIMIT = 5;\nconst NAME = "a";\nconst lower = 1;\nconst BIG = ' + '"' + "x" * 80 + '";')
    assert record.consts["LIMIT"] == "5" and record.consts["NAME"] == '"a"'
    assert "lower" not in record.consts and len(record.consts["BIG"]) == 60


@pytest.mark.parametrize(
    ("path", "test"),
    [
        ("src/a.test.ts", True), ("src/a.spec.tsx", True), ("src/__tests__/a.ts", True), ("src/__mocks__/a.js", True),
        ("e2e/a.ts", True), ("cypress/a.ts", True), ("src/a.stories.tsx", True), ("src/types.d.ts", True),
        ("dist/a.js", True), ("web/node_modules/p/a.js", True), ("vendor/a.js", True), ("a.min.js", True),
        ("src/a.ts", False), ("src/latest.tsx", False),
    ],
)  # fmt: skip
def test_is_test(path: str, test: bool) -> None:
    assert READER.is_test(path) is test


def test_module_names() -> None:
    assert READER.module_name("src/svc/user.service.ts") == "src.svc.user.service"
    assert READER.module_name("src/svc/index.tsx") == "src.svc" and READER.is_package("src/svc/index.tsx")
    assert not READER.is_package("src/svc/user.ts")


@pytest.mark.parametrize("source", [b"", b"function (((", b"\xff\xfe class {", b"const x = <<<", b"a\n" * 10])
def test_bad_input_never_raises(source: bytes) -> None:
    record = READER.parse(source)
    assert record is None or isinstance(record, Record)


def test_javascript_and_tsx_with_type_assertions() -> None:
    assert "run" in funcs("const run = function (cb) { return cb(); };\nmodule.exports = { run };")
    assert "f" in funcs("function f() { return <string>g(); }")


def test_linker_follows_imports_this_types_and_routes() -> None:
    files = {
        "src/users/service.ts": "export class UserService { find(id: string) { return this.load(id); } load() {} }",
        "src/users/index.ts": "export const make = () => 1;\n",
        "src/api/routes.ts": (
            'import { UserService } from "../users/service";\n'
            'import { make } from "../users";\n'
            "export function show(svc: UserService) { make(); return svc.find('1'); }\n"
            'router.get("/users/:id", show);\n'
        ),
    }
    index = Index({path: READER.finish(path, read(text)) for path, text in files.items()})
    assert index.calls["src.api.routes:show"] == {"src.users:make", "src.users.service:UserService.find"}
    assert index.calls["src.users.service:UserService.find"] == {"src.users.service:UserService.load"}
    assert index.entries["src.api.routes:show"] == ("route", "GET /users/:id")


def test_objects_built_by_assignment_have_the_bases_the_code_gives_them() -> None:
    record = read(
        """
var app = exports = module.exports = {};
app.init = function () { this.setup(); };
var res = Object.create(http.ServerResponse.prototype);
util.inherits(Child, Parent);
Object.setPrototypeOf(Sub.prototype, Base.prototype);
Late.prototype = Object.create(Early.prototype);
const mixin = require("merge-descriptors");
mixin(Thing.prototype, Part.prototype);
Object.assign(Other.prototype, Extra.prototype);
"""
    )
    assert record.bases == {
        "default": ["app"], "res": ["ServerResponse"], "Child": ["Parent"], "Sub": ["Base"],
        "Late": ["Early"], "Thing": ["Part"], "Other": ["Extra"],
    }  # fmt: skip
    assert next(f for f in record.funcs if f.qual == "app.init").cls == "app"


def test_what_a_file_exports_as_a_whole_is_its_default() -> None:
    assert read("function make() {}\nmodule.exports = make;").imports == {"default": "<self>:make"}
    assert read("module.exports = require('./lib/app');").imports == {"default": "./lib/app:default"}
    assert read("export default class Box { run() {} }").bases == {"default": ["Box"]}
    made = READER.finish("lib/express.js", read("exports = module.exports = make;\nfunction make() {}"))
    assert made.imports == {"default": "/lib.express:make"}
    root = READER.finish("examples/a/index.js", read("var express = require('../..');\nvar x = require('../../lib');"))
    assert root.imports == {"express": "/index:", "x": "/lib:"}  # a folder is its index file


def test_a_called_function_gives_what_it_returns_unless_a_parameter_hides_the_name() -> None:
    found = funcs(
        """
function plain() { return new Foo(); }
function either(x) { if (x) { return new Foo(); } return new Bar(); }
async function later() { return new Foo(); }
function made() { var o = new Foo(); return o; }
function nested() { [1].map(function () { return new Bar(); }); return null; }
var app = express();
function use() { app.use(); }
function hidden(app) { app.use(); }
function again() { const app = other(); app.use(); }
function pulled({ app }) { app.use(); }
"""
    )
    assert [found[q].ret for q in ("plain", "either", "later", "made", "nested")] == ["Foo", None, None, "Foo", None]
    assert [found[q].types for q in ("use", "hidden", "again", "pulled")] == [
        {"app": "=express()"}, {}, {"app": "=other()"}, {},
    ]  # fmt: skip


def test_linker_follows_objects_made_by_assignment_and_what_a_function_returns() -> None:
    files = {
        "lib/proto.js": (
            "var app = module.exports = {};\napp.init = function () { this.setup(); };\napp.setup = function () {};"
        ),
        "lib/make.js": (
            "function Part() { this.start(); }\nPart.prototype.go = function () {};\n"
            "Part.prototype.start = function () {};\nfunction make() { return new Part(); }\nexports.make = make;"
        ),
        "lib/use.js": "const { make } = require('./make');\nfunction run() { const p = make(); p.go(); }",
    }
    index = Index({path: READER.finish(path, read(text)) for path, text in files.items()})
    assert index.calls["lib.use:run"] == {"lib.make:make", "lib.make:Part.go"}
    assert index.calls["lib.proto:app.init"] == {"lib.proto:app.setup"}
    assert index.calls["lib.make:Part"] == {"lib.make:Part.start"}  # `this` in a constructor function


def test_every_name_given_in_one_statement_is_a_method() -> None:
    files = {
        "lib/res.js": (
            "var res = module.exports = {};\n"
            "res.send = function () { this.type('html'); this.header('a', 'b'); };\n"
            "res.contentType =\nres.type = function contentType(t) { return this.set('Content-Type', t); };\n"
            "res.set =\nres.header = function header(f, v) { return this; };\n"
        ),
    }
    index = Index({path: READER.finish(path, read(text)) for path, text in files.items()})
    assert index.calls["lib.res:res.send"] == {"lib.res:res.type", "lib.res:res.header"}
    assert index.calls["lib.res:res.type"] == index.calls["lib.res:res.contentType"] == {"lib.res:res.set"}
    assert index.calls["lib.res:res.header"] == index.calls["lib.res:res.set"] == set()  # one body, no invented hop


def test_exported_aliases_share_one_body_and_invent_no_call() -> None:
    files = {
        "lib/m.js": "exports.a = exports.b = function () { save(); };\nfunction save() {}\n",
        "lib/use.js": "const m = require('./m');\nexports.x = function () { m.b(); };\n",
    }
    index = Index({path: READER.finish(path, read(text)) for path, text in files.items()})
    assert index.calls["lib.m:a"] == index.calls["lib.m:b"] == {"lib.m:save"}
    assert index.calls["lib.use:x"] == {"lib.m:b"}


def test_linker_follows_what_a_module_exports_as_a_whole() -> None:
    files = {
        "index.js": "module.exports = require('./lib/express');",
        "lib/express.js": (
            "var proto = require('./application');\nvar mixin = require('merge-descriptors');\n"
            "exports = module.exports = createApplication;\n"
            "function createApplication() {\n  var app = function (req, res) { app.handle(req, res); };\n"
            "  mixin(app, proto, false);\n  return app;\n}"
        ),
        "lib/application.js": (
            "var app = exports = module.exports = {};\n"
            "app.handle = function () { this.use(); };\napp.use = function () {};"
        ),
        "examples/a/index.js": (
            "var express = require('../..');\nvar app = module.exports = express();\napp.use();\n"
            "function hidden(app) { app.use(); }"
        ),
    }
    index = Index({path: READER.finish(path, read(text)) for path, text in files.items()})
    assert index.calls["lib.express:createApplication"] == {"lib.application:app.handle"}
    assert index.calls["examples.a:<module>"] == {"lib.express:createApplication", "lib.application:app.use"}
    assert index.guessed == {("examples.a:hidden", "lib.application:app.use")}  # a parameter is never typed by its name


def entries(source: str, path: str = "a.ts") -> dict[str, tuple[str, str] | None]:
    record = READER.finish(path, read(source))
    return {f.qual: f.entry for f in record.funcs}


def test_router_prefixes_chains_and_middleware() -> None:
    record = READER.finish(
        "a.ts",
        read(
            "const router = express.Router();\n"
            "router.get('/users', auth, list);\n"
            "router.route('/x').get(one).post((req, res) => { save(); });\n"
            "app.use('/api', router);\n"
            "function list() {}\n"
        ),
    )
    found = {f.qual: f.entry for f in record.funcs}
    assert found["list"] == ("route", "GET /api/users")
    assert found["POST /api/x"] == ("route", "POST /api/x")
    assert [r[1] for r in record.routes] == ["GET /api/x"]
    assert [c.name for c in next(f for f in record.funcs if f.qual == "POST /api/x").calls] == ["save"]


def test_requests_name_the_route_they_call() -> None:
    record = READER.finish(
        "a.ts",
        read(
            "async function go(id) {\n"
            "  await fetch('/x', { method: 'POST' });\n"
            "  await axios.delete(`${API}/items/${id}`);\n"
            "  await client.get({ url: '/api/v1/y' });\n"
            "}\n"
        ),
    )
    routes = [c.name for c in record.funcs[0].calls if c.kind == "route"]
    assert routes == ["POST /x", "DELETE /items/{}", "GET /api/v1/y"]


def test_pages_actions_commands_and_programs_are_entries() -> None:
    assert entries('"use server";\nexport async function save() { db(); }')["save"] == ("route", "ACTION save")
    assert entries('export const Route = createFileRoute("/login")({ component: Login });\nfunction Login() { go(); }')[
        "Login"
    ] == ("route", "GET /login")
    assert entries(
        "function App() { return <Route path='/a' element={<Home />} />; }\nfunction Home() { go(); }", "a.tsx"
    )["Home"] == ("route", "GET /a")
    assert entries("#!/usr/bin/env node\nrun();", "bin/tool.js")["<module>"] == ("command", "command tool")
    assert entries("if (require.main === module) { run(); }")["<module>"] == ("main", "main")


def test_jsdoc_types_and_globals() -> None:
    record = read("class A {\n  /** @param {Svc} svc */\n  run(svc) { svc.go(); JSON.parse(x); }\n}\n")
    calls = next(f for f in record.funcs if f.qual == "A.run")
    assert calls.types == {"svc": "Svc"}
    assert [(c.name, c.base) for c in calls.calls] == [("go", "svc")]  # JSON is the language's


def test_test_folders_are_left_out() -> None:
    assert READER.is_test("lib/__tests__/a.js") and READER.is_test("src/a.stories.tsx")
    assert not READER.is_test("lib/testing-utils.js")
