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

- Reads functions and methods (nested functions are part of their parent), imports including
  `from x import *`, constants written in capitals, and types from annotated parameters and
  `x = Class()`. `__init__` is the class's constructor, so a call to the class runs it.
- Entry points: HTTP decorators with a path (`get`, `post`, `put`, `patch`, `delete`, `route`,
  `websocket`, `head`), `task` and `shared_task`, `listener("name")` event handlers. `emit("name")`
  calls are recorded as emitted events, and drawn as a call to each listener.
- Left out as tests: a `tests/` folder, a path containing `/test_`, and any path containing
  `conftest`.
- Classes are not read for parents or fields, so inherited methods are found only where a
  call says the class.
- Misses: calls on untyped values, decorators that wrap or register in ways the patterns above
  do not cover.

## TypeScript and JavaScript

Files: `.ts .tsx .mts .cts .js .jsx .mjs .cjs`.

- Reads functions, arrow functions and function expressions, classes and constructors, React
  components (also inside `memo`, `forwardRef`, `observer`), ES imports, `export * from`,
  `require` of a name, JSX tags that name a component, and `this` calls through fields and
  `constructor(private repo: Repo)` parameters.
- Entry points: `app.get("/x", handler)` style routes on `app`, `router`, `server`, `fastify`,
  `hono`, `koa` (the handler may be in another file); NestJS `@Get`, `@Post` and friends with the
  controller prefix, `@OnEvent`, `@Cron`, `@Interval`, `@Timeout`, `@Process`; Next.js
  `app/**/route.ts` (one entry per exported `GET`, `POST`...) and `pages/api/*` files;
  `emitter.on("name")` handlers; `cron.schedule`; `new Worker("queue", handler)`.
- Left out: files named `.test.`, `.spec.` or `.stories.`, folders `__tests__`, `__mocks__`,
  `e2e`, `cypress`, `dist`, `build`, `node_modules`, `vendor`, `.d.ts` and `.min.` files.
- Misses: dynamic `require`, calls through values whose type is not written.

## Java

Files: `.java`.

- Reads classes, interfaces, enums, records, constructors, fields (their types resolve calls made
  through them), parents and interfaces. Overloads are one entry. Every class of the same
  package is visible to its neighbours, as in Java. A module is named from its path under
  `src/main/java`.
- Entry points: Spring `@GetMapping` and friends and `@RequestMapping`, JAX-RS verbs with
  `@Path`, `@EventListener` and `@TransactionalEventListener`, Kafka, Rabbit and JMS listeners,
  `@Scheduled`, `@Async`, and `public static void main(String[])`.
- Left out: `src/test`, and files ending `Test.java`, `Tests.java`, `IT.java`.
- Misses: reflection, and wiring done in configuration files.

## Rust

Files: `.rs`.

- Reads functions, `impl Type` and `impl Trait for Type` methods, trait methods (methods of one
  name from several traits are one entry), inline `mod` blocks, struct fields, `use` paths
  (`crate`, `self`, `super`) and glob imports, `mod x;`. A module is named by its crate and its
  path inside `src`.
- Entry points: `.route("/x", get(handler))` registrations (axum and actix style; the handler
  may be in another file), route attributes such as `#[get("/x")]`, `#[tauri::command]`, and
  `fn main`.
- Left out: `tests`, `benches` and `examples` folders, and items marked `#[test]`, `#[bench]` or
  `#[cfg(test)]`.
- Misses: calls made through macros, and trait objects whose type is not written.

## C and C++

Files: `.c .h .cc .cpp .cxx .hpp .hh .hxx .ipp .inl`.

- Reads functions, classes and methods, constructors and destructors, overloads (one entry),
  `#include` of project headers. A header and its source file are two modules whose members are
  joined, so a call into `x.h` finds the definition in `x.cpp`.
- Entry points: `main`, `wmain`, `WinMain`, `wWinMain`; route registrations like
  `svr.Get("/x", handler)`;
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
  This and `<script src>` are the places where a call crosses from one language to another;
  everywhere else a call is linked only within its own language.
- Left out: `test`, `fixtures`, `snapshots`, `node_modules`, `vendor`, `build`, `dist` folders,
  `.min.` files, `test_*` files.
- Misses: template tags that build a URL (`url_for`, `{% url %}`), `.hbs`, `.vue` and `.j2`
  files, custom elements, and which block a child block replaces.

## Add a language

A language is one adapter file. See "Add a language" in
[`CONTRIBUTING.md`](../CONTRIBUTING.md).
