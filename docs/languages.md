# Languages

changemap reads six kinds of file. Python uses the standard library's `ast`. The others use
[tree-sitter](https://tree-sitter.github.io/) grammars that install as ordinary wheels, so no
compiler is needed. A repository that mixes languages gives one map; files in any other
language are ignored.

In every language: tests, generated and vendored code are left out, and a function's hash
ignores comments and layout. How calls are linked is the same for all of them: see
[`how-it-works.md`](how-it-works.md).

Changed variables are read in Python only. For the other languages this is not built yet: they
list new named values, as before.

## Python

Files: `.py`.

- Reads functions, methods, classes, imports (relative ones are resolved from the file's place,
  and standard library modules are never taken for project files), variables, and what
  each name holds: annotated parameters, `x = Class()`, `self.attr` set in `__init__` or
  annotated in the class, module-level variables, dataclass and NamedTuple fields, `with`
  targets, `for` targets over a typed list, and a name checked with `isinstance`. A function's
  declared return type, or the class a function plainly returns, types what `f()` gives back.
- Followed through: `self`, `cls`, `super()`, class and static methods, properties,
  `module.Class`, and imported variables. A name given two different classes is not typed.
- Entry points: HTTP decorators with a path (`get`, `post`, `put`, `patch`, `delete`, `route`,
  `websocket`, `head`, with the prefix of a router made in the same file); Django `path()` and
  `re_path()` (also `.as_view()`) and DRF `router.register()`; management commands (named from
  their file); `task` and `shared_task`; Django signals (`@receiver`, `.connect`); click and typer
  commands; argparse sub-commands (`add_parser("name")` with `set_defaults(func=f)`, or an
  `if args.command == "name":` that calls `f`); the commands that `[project.scripts]` of the
  `pyproject.toml` at the root names (`name = "module:function"`); `if __name__ == "__main__":`.
  `emit("name")` calls are recorded as emitted events.
- Variables: a name set outside every function, at the top of the file (also inside an `if`,
  `try` or `with` there) or in a class body, with or without a value (`x: int`). Module values,
  constants, class fields, dataclass fields and enum members are all such names. A name set
  twice is one variable; `A, B = 1, 2` is two, and both count as changed when the line changes.
  `__all__` and `__slots__` are not listed. A function uses a variable when it reads or writes:
  the plain name (its own file's, or imported by name), `module.NAME`, `Class.NAME`, `self.NAME`
  and `cls.NAME`, and a field of an object the code types (`order.MAX` where `order` is an
  annotated parameter, `order = Order()`, `self.limits = limits or Limits()`, or an object the
  file makes at its top). A use is never counted as a call.
- Module-level code is one function, `<module>`. The lines that set a variable are the
  variable's own change, not a change of `<module>`.
- Left out as tests: `tests/`, `test_*` and `conftest` files.
- Misses for variables: `self.x = ...` inside a method is not a variable; a field read through
  an object nothing types, or through a module's object (`conf.opts.name`), is not followed; a
  name read with `getattr` or from `globals()` is not seen.
- Misses: calls on untyped values, dynamic attributes and managers, and the prefix of a router
  or `include()` that lives in another file (a file is read on its own). Only the root
  `pyproject.toml` is read for commands.

## TypeScript and JavaScript

Files: `.ts .tsx .mts .cts .js .jsx .mjs .cjs`.

- Reads functions, arrow functions and function expressions, classes and constructors, React
  components (also inside `memo`, `forwardRef`, `observer`), ES and CommonJS imports (relative,
  bare, and `@scope/pkg` or `#alias` ones, found by the folder they end in), `this` calls
  through fields, and `export *` barrels.
- Types it uses: annotations, `new X()`, `typeof X`, `A | null`, generics, `implements`
  and interfaces, and in JavaScript the JSDoc ones: `@param {T} x`, `@type {T}`, `@typedef`
  and `@import`. A call on a value of a class declared in the project is followed to the
  method, to the one subclass or implementation that has it, or not counted when the class
  may inherit it from a library.
- Old-style JavaScript: an object whose functions are assigned (`app.use = function`,
  `Foo.prototype.use = function`) is a class, and `this.x()` in them is a call to its own
  method. Every name in `res.contentType = res.type = function` is a method (the later ones
  have the same body and calls). `Object.create(Foo.prototype)`, `util.inherits(A, B)`, `Object.setPrototypeOf(a, b)`
  and mixins (`merge-descriptors`, `utils-merge`, `Object.assign(A.prototype, B.prototype)`)
  give an object the methods of its base. A function whose every `return` gives one class says
  so, so `const x = make()` is a `Foo` when `make` returns `new Foo()`; a name given a value
  like that at the top of the file keeps its type in functions that do not declare it again.
  A parameter is never typed by its name (`req`, `res`, `app`): a handler's `res.send()` stays
  matched by name unless the code types the parameter (an annotation or JSDoc `@param {T}`).
- Library and language objects (`Object`, `Math`, `JSON`, `Promise`, `console`, `process`,
  string, array and stream methods) are not counted as calls.
- Entry points: `app.get("/x", handler)` style routes on `app`, `router`, `server`, `fastify`,
  `hono`, `koa`, with middleware before the handler as its first calls; `router.route("/x")
  .get(a).post(b)`; a router mounted with `app.use("/api", router)` in the same file takes the
  prefix; NestJS `@Get`, `@Post` and friends with the controller prefix, `@SubscribeMessage`,
  `@MessagePattern`, `@EventPattern`, GraphQL `@Query`, `@Mutation`, `@ResolveField`,
  `@OnEvent`, `@Cron`, `@Interval`, `@Timeout`, `@Process`; Next.js `app/**/route.ts`,
  `pages/api/**` and `"use server"` actions; React Router `<Route path element>` and TanStack
  `createFileRoute("/x")`; `emitter.on("name")` handlers; queue workers; a file with a `#!`
  line under `bin/` is a command; a script with a `require.main === module` guard, and files
  named `main` or `server`, are "Program start".
- Requests: `fetch("/x")`, `axios.post("/x")`, and generated clients such as
  `client.post({ url: "/api/v1/items" })` link to the handler that carries that route, in any
  language. `${...}` in a template path is read as a path parameter.
- Left out: test, spec, story and fixture files and folders, `.d.ts`, `.min.` files, generated
  folders. Files over 1.5 MB, marked as generated, or made of very long lines are skipped.
- Misses: dynamic `require` and `import()`, routers mounted from another file (the prefix is
  not added), `tsconfig` `paths` and `package.json` `imports` (a `@scope/pkg` is matched by
  folder name only), values typed only by inference (`const x = a.b`, declared return types),
  methods added in a loop (`methods.forEach(m => { app[m] = ... })`), the types of a callback's
  parameters (a handler given to `app.get` is called by code the file does not show), and
  functions passed by name to another call.

## Java

Files: `.java`.

- Reads classes, interfaces, enums, records, constructors, fields (their types resolve calls made
  through them), parents and interfaces. Overloads are one entry; if they return different
  things, the return type is left unknown.
- Types: declared types, `var` from `new`, a cast or a call, and the declared return type of a
  method, so `a.b().c()` and builder chains are followed. A capitalised name that no file
  declares (`System.out`, `List.of`) is a library, not a guess.
- Class setup: static blocks, enum constants and static field values are one function named
  `Class (static setup)`; instance field values and instance initialisers are `Class (field setup)`.
- Entry points: Spring `@GetMapping` and friends and `@RequestMapping`, functional routes
  (`route().GET("/x", h::list)`), JAX-RS verbs with `@Path`, `@EventListener`, Kafka, Rabbit and
  JMS listeners, `@Scheduled`, `@Async`, `CommandLineRunner` and `ApplicationRunner`, picocli
  `@Command` classes, and `public static void main(String[])`.
- Left out: `src/test`, and files ending `Test.java`, `Tests.java`, `IT.java`.
- Misses: reflection, wiring done in configuration files, lambda parameters, and calls on
  values whose type is a type variable.

## Rust

Files: `.rs`.

- Reads functions, `impl Type` and `impl Trait for Type` methods (also when the `impl` is in another
  file than the type), trait methods, inline `mod` blocks, struct and enum fields, `use` paths
  (`crate`, `self`, `super`, re-exports with `pub use`), `mod x;`. A module is named by its crate and
  its path inside `src`.
- Follows what a receiver is from what the code says: a typed parameter, a field, a `let` with a
  type, the return type of a function (`let c = self.db.conn()?`), what a pattern takes out
  (`Some(x)`, `Kind::A(x)`, `for x in &list`), what a closure over a list is given, and `Arc`, `Box`,
  `Option`, `Result`, `Vec` and `await` around them. A name the code binds twice is read with the
  type it had at each call.
- Calls in the arguments of `println!`, `vec!`, `assert!`, `select!`, `join!` and the like are
  read; the bodies of other macros are not, because what they expand to is not what they say.
- Entry points: `main` and `#[tokio::main]`, `.route("/x", get(handler))` (axum, with `.nest()`
  prefixes) and `web::get().to(handler)` (actix), `#[get("/x")]`, `#[tauri::command]`, and each
  variant of a clap `Subcommand` enum that a `match` sends to a function (the entry "command").
- Left out: `tests` and `benches` folders, and items marked `#[test]`, `#[bench]` or
  `#[cfg(test)]`, `#[cfg(all(test, ..))]`.
- Misses: methods of a trait used through a generic or a `dyn` whose type is not written, calls
  through function pointers and closures kept in a variable, items that macros generate, and a
  crate named by `Cargo.toml` other than by its folder.

## C and C++

Files: `.c .h .cc .cpp .cxx .hpp .hh .hxx .ipp .inl .def`.

- Reads functions, classes and methods, constructors and destructors, overloads (one entry),
  `#include` of project headers. A header and its source file are two modules whose members are
  joined, so a call into `x.h` finds the definition in `x.cpp`. Headers are not folded into the
  source: a declaration in a header is drawn only when it has a body.
- A C `static` function, or one in an unnamed namespace, is seen only from files that include its
  file, so two files with a `static` function of the same name never link to each other.
- Calls follow receiver chains (`a.b().c()`), declared return types, `auto`, `->` through
  `RefCountedPtr`/`unique_ptr`-style wrappers, `using` aliases and template parameters. A call on a
  std, libc or absl object is neither followed nor counted as missed.
- A function named without being called (a callback argument, `ops->read = f`, an entry of a
  table such as `file_operations` or Redis's command table) is a reference, followed only when the
  name is certain. A file-level table that names functions is drawn as a function that refers to each.
- Entry points: `main`, `wmain`, `WinMain`; `module_init`/`module_exit` and the `*_initcall`
  macros; `SYSCALL_DEFINEn`; Redis commands from the command table (`commands.def`); gRPC service
  methods as `RPC /Service/Method`; route registrations like `svr.Get("/x", handler)`,
  `CROW_ROUTE(app, "/x")(handler)` and Drogon's `registerHandler`; callbacks given to `signal`,
  `sa_handler`, `atexit`, threads, work items, timers and interrupts.
- Left out: `test`, `tests`, `third_party`, `vendor`, `external`, `build` and `generated` folders,
  files named `*_test.*`, `test_*`, `*.pb.*`, `moc_*`.
- Misses: a name that two headers both define (the kernel's `spin_lock`), variables of an unstated
  type, operators written as `a + b`, and functions made by macros (except `TEST(...)` and
  `SYSCALL_DEFINE` definitions). Calls through function pointers and struct fields are not followed.

## HTML templates

Files: `.html .htm .jinja .jinja2 .njk`.

HTML has no functions, so the map shows what a reviewer of a pull request needs:

- the page itself (the whole file, so any edit shows as a change), each `{% block %}` and
  `{% macro %}`, each `<template id>`, and the functions in inline `<script>` blocks;
- links between them: `{% extends %}`, `{% include %}`, `{% import %}`, `<script src>`;
- links that leave to a route: `<form action>`, `hx-get`/`hx-post` and the like, `<a href="/x">`,
  `fetch("/x")`. They link to the handler that carries that route label, in any language.
- `<script src="/src/main.tsx">` links to the top level of that script, whatever its extension
  (`.js .mjs .cjs .jsx .ts .mts .cts .tsx`).
- Left out: `test`, `fixtures`, `snapshots`, `node_modules`, `vendor`, `build`, `dist` folders,
  `.min.` files, `test_*` files.
- Misses: template tags that build a URL (`url_for`, `{% url %}`), `.hbs`, `.vue` and `.j2`
  files, custom elements, and which block a child block replaces.

## Add a language

A language is one adapter file. See "Add a language" in
[`CONTRIBUTING.md`](../CONTRIBUTING.md).
