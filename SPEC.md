# changemap: build spec

This is the handover document. It says what to build, in what order, and how to know it works.
`CLAUDE.md` holds the rules. `prototype/` and `examples/` show the idea working.

## 1. What it is for

A person gets a pull request of 1,000 to 15,000 lines, mostly written by an AI tool. They will
not read it. They need to know: what did this change do to the system? What is gone, what is
new, what is connected differently, and what does each API route do now compared with before?

`changemap` answers that with one page made from two commits.

Not in scope: finding bugs, giving a verdict, style comments, line-level diff. Other tools do
those.

Who uses it:
- A reviewer, on a teammate's pull request.
- An author, on their own branch before asking for review.

## 2. The one command

    changemap [BASE] [HEAD]

- `BASE` defaults to the merge base of `HEAD` and the repo's default branch. `HEAD` defaults to
  the current commit.
- `changemap pr 123` uses the base and head of that pull request (through `gh`).
- Output: `changemap.html` in the current folder. `-o FILE` changes that. `--open` opens it.
- `--json FILE` also writes the delta file (section 4).
- Exit code 0 when a page was written. Errors are one plain sentence that says what to do.

It reads both commits straight from git objects. It never checks anything out and never changes
the working tree.

No other options in the first version.

## 3. How it is built

    two commits ──> index (per commit, per language) ──> delta ──> page

1. **Extractor**, one per language. Reads the source files of one commit and writes an index:
   definitions, signatures, calls, entry points, named values.
2. **Delta.** Compares the two indexes. Language-neutral. Writes one JSON document.
3. **Page.** A prebuilt single HTML file plus the delta JSON placed inside it. The page reads
   only the delta. It knows nothing about Python or TypeScript.

This split is the main design rule. A new language is a new extractor and nothing else.

Suggested layout (small on purpose):

    changemap/            Python package: cli.py, git.py, delta.py, render.py
      extract/python.py   stdlib `ast`
      extract/typescript.py   see section 6
      page.html           the built page template, committed
    web/                  page source (TypeScript); builds page.html
    skills/changemap/     the Claude Code skill
    tests/  examples/

Install: `uv tool install changemap` or `pipx`. Python 3.9+. Users do not need Node or
Graphviz; `web/` is built by maintainers and the result is committed.

## 4. The delta file

One JSON document. Field names may change during the build; the content may not shrink.

    version, repo_url, base_sha, head_sha, title
    modules[]      id, name, path, group (package), status: new | deleted | changed | not_edited
                   functions[]: name, kind: new | deleted | signature_changed | body_changed,
                                main (bool), entry (route or job label, if any),
                                signature_before, signature_after, line_before, line_after,
                                calls_before[], calls_after[]
                   new_values[]: name, value (shortened)
    links[]        from, to, when: before | after | both, first_time (bool),
                   calls_before[], calls_after[]   (pairs: caller function, callee function)
    entries[]      label, handler, module, kind: route | job | command,
                   status: removed | added | reaches_change,
                   distance (calls from the entry to the nearest changed function),
                   reach_before {modules[], links[]}, reach_after {modules[], links[]}
    files          counts of changed lines: source, tests, other; list of changed files that are
                   not source (migrations, dependency files, config, CI), each with a kind
    blind_spots    calls_total, calls_unresolved, files_skipped[], languages_not_supported[]

Definitions:

- **Module**: one source file. **Group**: its folder, used to draw boxes inside a labelled area.
- **not_edited**: a module the change did not touch but that changed code calls or is called
  by. Collapse these to their top-level package.
- **body_changed**: same signature, different body (compare a hash of the body's syntax tree,
  so comments and formatting do not count).
- **main**: an entry point, or called from another module, or a public name. Everything else is
  a helper and is folded away on the page.
- **first_time**: before this change no function in package A called any function in package B.
- **Links kept on the map**: a link that exists on only one side, or that joins two touched
  modules. Links from touched modules to the rest of the system that did not change are counted
  and left out.
- **reaches_change**: an entry point that existed before and can reach a changed function.
  Follow calls to any depth and record the distance. The page lists the nearest first and says
  how many are further away. (The prototype stops at distance 1; that is a shortcut to fix.)
- **new_values**: new constants and enum members. A new background job registered by name in a
  config table shows up here even when no decorator marks it.

## 5. The page

The prototype page is the reference for behaviour: open
`examples/litestar-fullstack-pr237.html`. Keep what it does; fix what section 9 lists.

Layout: a header (title, the two commits, Before / Now / What changed, search), a row of
headline counts, the map on the left, a detail panel on the right.

Must do:

- **One fixed layout** for Before, Now and What changed. Boxes never move when the view
  switches. Deleted things hide in Now, new things hide in Before.
- **Colour plus words.** Red deleted, green new, amber changed, white not edited. Every colour
  also has its word in the legend and in the panel; never colour alone.
- **Box size and text size follow the amount of change.** At "fit to screen" on a 1440×900
  display every box name is readable. If there are too many boxes for that, groups start
  collapsed into one box each and open on click. Decide by measuring, not by a fixed number.
- **Click a box**: status, file path, link to the code at the right commit, functions grouped as
  deleted / new / signature changed / body changed, main ones first and helpers folded, new
  named values, "calls" and "is called by".
- **Click a function**: signature before and after, links to the code at each commit, what it
  calls before and after.
- **Click an arrow**: the calls removed, added, and on both sides. Arrows have a wide click
  target.
- **Click an entry point**: light up what it reaches. The highlight follows the Before / Now
  switch and the panel says which side is shown. This is the "how the flow was, how it is now"
  view and must be one click from the overview.
- **Overview panel** (the start state): the headline counts, the deleted and new modules, the
  ten modules with the most change, entry points that changed, and what the tool could not see.
- **Search** over module names, function names and route paths.
- **Every state has an address** (`#...`), so a link can point at one box, arrow or route.
- **Keyboard**: `/` search, `Esc` overview, `1` `2` `3` views, Tab reaches everything.
- **Hover** shows a one-line summary. Zoom with scroll, move by dragging, a Fit button.
- Light and dark theme from the system setting. Works in current Chrome, Firefox and Safari.

Words on the page follow CLAUDE.md rule 4. Test the wording on someone new to the tool.

### How the page is made

Use a front-end framework; the prototype's hand-written script strings will not stay
maintainable.

- TypeScript + Preact, built with Vite into a single HTML file (`vite-plugin-singlefile`).
- Layout by ELK (`elkjs`, layered algorithm with nested groups), computed in the browser, drawn
  as plain SVG by the page's own components. This removes the Graphviz dependency.
- Layout must be deterministic for a given delta.
- Budget: the built template under 600 KB; a 10,000-line pull request opens in under 2 seconds.

If ELK cannot keep nested groups readable on the acceptance examples, say so with screenshots
before choosing something else.

## 6. Languages

**Python** (proven by the prototype): stdlib `ast`. Resolve calls through imports, module-level
names, `self.` methods inside a class, and class attributes where the type is plain to see.
Entry points: route decorators of FastAPI, Flask, Litestar, Django REST, Starlette; Django URL
lists; Celery-style task decorators; Click and Typer commands. Compose the route path with the
router or controller prefix. Make entry-point detection a table of patterns, not branches.

**TypeScript and JavaScript** (not proven; nothing has been tried): must be done before the
tool is called finished. First step is a spike: index one public TypeScript project at two
commits and report resolved-call rate. Preferred approach is tree-sitter from Python, so the
tool stays one install; fall back to the TypeScript compiler API through Node only if the
spike shows tree-sitter cannot resolve imports well enough. Entry points: Express, Fastify,
NestJS, Next.js route files, tRPC routers; React components count as modules, and a new or
removed page route is an entry point.

A mixed repo produces one map with both languages. A link between a front-end `fetch` and a
back-end route is out of scope.

Unsupported file types are counted under blind spots, never ignored silently.

## 7. Speed

- Index each file once and cache by git blob id under the user cache folder. A second run on a
  nearby commit re-reads only changed files.
- Targets on a repo of 5,000 source files: first run under 60 seconds, later runs under 10.
- The prototype re-reads everything and takes about two minutes for two trees of a large
  repo. That is the number to beat.

## 8. The skill

`skills/changemap/SKILL.md`. Kept thin, because the tool does the work.

1. Find the two commits from what the user said (a PR number, a branch, "my changes").
2. Run `changemap`, open the page, tell the user where it is.
3. Optional, and the only place tokens are spent: read the delta JSON (not the diff) and write
   at most five plain sentences on what the change does. Show them in the chat, marked as
   written by a model. Do not put model text into the page.
4. Answer follow-up questions from the delta JSON first, and read code only when asked.

Package the repo as a Claude Code plugin (`.claude-plugin/plugin.json`) so one install gives
the skill and the command.

## 9. Known faults of the prototype to fix

- Route paths lack the router or controller prefix.
- "Routes that call changed code" counts only one call away.
- Calls through a variable, a parent class or dependency injection are not followed. On one
  large private codebase 38% of counted call sites were unresolved. Raise the resolved share
  and always show the figure.
- Module names are shortened by a rule that fits one repo layout (a doubled top folder).
  Replace with: shortest suffix that is unique in the repo.
- Test files are detected by path guesses. Use common conventions per language and list what
  was treated as tests.
- New named values are only found at module level with literal values. Add enum members and
  dictionary keys in registry tables.
- Small boxes are hard to read at fit. Lit boxes with no visible arrow look disconnected.
- No handling of renamed or moved files: a move shows as one deleted and one new module. Use
  git rename detection and show "moved".
- Migrations, dependency files and config changes are not shown at all.
- No tests.

## 10. Proposed, waiting for the owner's yes: plan before code

The same page can show a change that does not exist yet. An AI that proposes a plan also writes
a small file in the delta format: modules it will add, delete and change, the links between
them, the entry points. `changemap --plan plan.json` draws it on top of the real index of the
current commit.

- Planned boxes are drawn dashed and labelled "planned": they are a claim by a model, not a
  computed fact.
- After the code is written, `changemap --plan plan.json BASE HEAD` marks each planned item as
  built, not built, or built but not planned.
- This costs tokens only for writing the plan file, which the model is writing anyway.

Do not build this until the owner confirms. Keep the delta format able to carry it
(`source: computed | planned` on modules and links).

## 11. Milestones and acceptance

Each milestone ends with its checks passing and a short honest report.

**M1. Python, end to end.** Extractor, delta, CLI, the page in the new front-end stack.
- `changemap ce750ec^ ce750ec` on litestar-fullstack reproduces what the example shows: 8 new
  modules, 2 deleted, 15 changed, and the signals-to-listeners replacement visible on the map.
  Regenerate `examples/` with the real tool.
- Fixture repos in `tests/fixtures/` (written for this repo) cover: new, deleted, moved module;
  signature change; body-only change; first-time link; added and removed route with prefix; new
  job found only through a named value; an unresolved call.
- Browser tests (Playwright) click a box, an arrow, a route, each view, search, Esc, and a
  direct `#` address, and check the panel and the highlighted set.
- Same input twice gives identical output.
- Speed targets of section 7 measured and reported.

**M2. TypeScript.** Spike first, then the extractor. Acceptance: one public TypeScript pull
request of over 1,000 lines added to `examples/`, plus the same fixture cases as Python.

**M3. Skill and plugin.** Install from a clean machine, run the skill on a PR number, get the
page. README shows the real commands.

**M4. Plan before code**, only if confirmed (section 10).

M1's extractor, M1's page and the M2 spike do not depend on each other once the delta format
in section 4 is fixed, so three agents can work at the same time.

## 12. What the prototype showed

- On a private pull request of about 6,000 lines: 49 boxes and 66 links after leaving out
  unchanged links; removed routes, new job names and first-time links were found by the script;
  a reader could follow one route from its handler to the new module it now reaches.
- On the public example: the replacement of two `signals` modules by two `listeners` modules
  and a new `domain` package are visible at a glance.
- Not shown yet: that it helps on a 15,000-line change, that TypeScript works, and that people
  other than the owner find it clear.
