# Languages

changemap reads six kinds of file. Python uses the standard library's `ast`. The others use
[tree-sitter](https://tree-sitter.github.io/) grammars that install as ordinary wheels, so no
compiler is needed. A repository that mixes languages gives one map; files in any other
language are ignored.

In every language: tests, generated and vendored code are left out, and a function's hash
ignores comments and layout. How calls are linked is the same for all of them: see
[`how-it-works.md`](how-it-works.md).

## Python

Files: `.py`.

- Reads functions, methods, classes, imports, named constants, and types from annotated
  parameters and `x = Class()`.
- Entry points: HTTP decorators with a path (`get`, `post`, `put`, `patch`, `delete`, `route`,
  `websocket`, `head`), `task` and `shared_task`, `listener("name")` event handlers. `emit("name")`
  calls are recorded as emitted events.
- Left out as tests: `tests/`, `test_*` and `conftest` files.
- Misses: calls on untyped values, decorators that wrap or register in ways the patterns above
  do not cover.

## TypeScript and JavaScript

Files: `.ts .tsx .mts .cts .js .jsx .mjs .cjs`.

- Reads functions, arrow functions and function expressions, classes and constructors, React
  components (also inside `memo`, `forwardRef`, `observer`), ES and CommonJS imports (relative
  and bare), `this` calls through fields.
- Entry points: `app.get("/x", handler)` style routes on `app`, `router`, `server`, `fastify`,
  `hono`, `koa`; NestJS `@Get`, `@Post` and friends with the controller prefix, `@OnEvent`,
  `@Cron`, `@Interval`, `@Timeout`, `@Process`; Next.js `app/**/route.ts`; `emitter.on("name")`
  handlers; queue workers.
- Left out: test and spec files and folders, `.d.ts`, `.min.` files, generated folders.
  Files over 2 MB, or with a line over 2,000 characters, are skipped.
- Misses: dynamic `require`, calls through values whose type is not written.

## Java

Files: `.java`.

- Reads classes, interfaces, enums, records, constructors, fields (their types resolve calls made
  through them), parents and interfaces. Overloads are one entry.
- Entry points: Spring `@GetMapping` and friends and `@RequestMapping`, JAX-RS verbs with
  `@Path`, `@EventListener`, Kafka, Rabbit and JMS listeners, `@Scheduled`, `@Async`, and
  `public static void main(String[])`.
- Left out: `src/test`, and files ending `Test.java`, `Tests.java`, `IT.java`.
- Misses: reflection, and wiring done in configuration files.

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
- Left out: `tests`, `benches` and `examples` folders, and items marked `#[test]`, `#[bench]` or
  `#[cfg(test)]`, `#[cfg(all(test, ..))]`.
- Misses: methods of a trait used through a generic or a `dyn` whose type is not written, calls
  through function pointers and closures kept in a variable, items that macros generate, and a
  crate named by `Cargo.toml` other than by its folder.

## C and C++

Files: `.c .h .cc .cpp .cxx .hpp .hh .hxx .ipp .inl`.

- Reads functions, classes and methods, constructors and destructors, overloads (one entry),
  `#include` of project headers. A header and its source file are two modules whose members are
  joined, so a call into `x.h` finds the definition in `x.cpp`.
- Entry points: `main`, `wmain`, `WinMain`; route registrations like `svr.Get("/x", handler)`;
  callbacks given to `signal`, `atexit` and threads.
- Left out: `test`, `tests`, `third_party`, `vendor`, `external`, `build` and `generated` folders,
  files named `*_test.*`, `test_*`, `*.pb.*`, `moc_*`.
- Misses: calls through function pointers, operators written as `a + b`, and functions made by
  macros (except `TEST(...)`-like definitions).

## HTML templates

Files: `.html .htm .jinja .jinja2 .njk`.

HTML has no functions, so the map shows what a reviewer of a pull request needs:

- the page itself (the whole file, so any edit shows as a change), each `{% block %}` and
  `{% macro %}`, each `<template id>`, and the functions in inline `<script>` blocks;
- links between them: `{% extends %}`, `{% include %}`, `{% import %}`, `<script src>`;
- links that leave to a route: `<form action>`, `hx-get`/`hx-post` and the like, `<a href="/x">`,
  `fetch("/x")`. They link to the handler that carries that route label, in any language.
- Left out: `test`, `fixtures`, `snapshots`, `node_modules`, `vendor`, `build`, `dist` folders,
  `.min.` files, `test_*` files.
- Misses: template tags that build a URL (`url_for`, `{% url %}`), `.hbs`, `.vue` and `.j2`
  files, custom elements, and which block a child block replaces.

## Add a language

A language is one adapter file. See "Add a language" in
[`CONTRIBUTING.md`](../CONTRIBUTING.md).
