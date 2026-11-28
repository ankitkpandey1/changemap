# changemap: build spec

This is the handover document. It says what to build, in what order, and how to know it works.
`AGENTS.md` holds the rules. `REQUIREMENTS.md` wins where the two disagree. `prototype/` and
`examples/` show the idea working.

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

## 2. The command

    changemap                    current branch against the default branch's merge base
    changemap BASE HEAD          two commits or refs
    changemap pr NUMBER          a GitHub pull request, through the `gh` tool
    changemap --plan plan.json   draw a plan file on today's code (section 10)
    changemap doctor             check git, the Python version and optional gh; print versions
    changemap feedback           draft a GitHub issue about the tool itself
    changemap --version

Options: `--out FILE` (default `changemap.html` in the current folder), `--open` (open the page
in the browser), `--json FILE` (also write the data file agents read; section 4), `--repo DIR`.

- `BASE` defaults to the merge base of `HEAD` and the repo's default branch. `HEAD` defaults to
  the current commit.
- The command prints the path of the page it wrote.
- Exit code 0 when a page was written. `doctor` exits non-zero only on a real failure. Errors
  are one plain sentence that says what to do.
- `feedback` follows the flow in `skills/changemap/references/feedback.md`: a draft, never a
  filed issue without the user's yes. Feedback about the tool is not the same as flags.

It reads both commits straight from git objects. It never checks anything out and never changes
the working tree. It makes no network request; only `pr` and `feedback` use `gh`.

No other options in the first release. The command is in progress; this section is the
contract it is being built to.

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
      extract/            one small reader per language on a shared core (section 6)
      page.html           the built page template, shipped in the package
    web/                  page source (TypeScript); builds page.html
    skills/changemap/     the agent skill (Agent Skills format)
    .claude-plugin/       Claude Code plugin and marketplace files
    tests/  examples/

Install: `uv tool install changemap` or `pipx install changemap`. Python 3.9+. Users do not
need Node, a JVM, a compiler or Graphviz; maintainers build `web/` and the built page ships
inside the package.

## 4. The delta file

One JSON document. Field names may change during the build; the content may not shrink.
Not built yet: the page and `--json` still use the prototype's data shape (see
`skills/changemap/references/data-file.md`); this section is where they are going.

    version, repo_url, base_sha, head_sha, title
    modules[]      id, name, path, group (package), status: new | deleted | changed | not_edited
                   functions[]: name, kind: new | deleted | signature_changed | body_changed,
                                main (bool), entry (route or job label, if any),
                                signature_before, signature_after, line_before, line_after,
                                calls_before[], calls_after[]
                   new_values[]: name, value (shortened)
    links[]        from, to, when: before | after | both, first_time (bool),
                   calls_before[], calls_after[]   (caller function, callee function, sure)
                   sure: resolved | guessed_by_name
    groups[]       id, label, modules[], functions[], order   (parts of the change that belong
                   together; see "Groups" below)
    not_updated[]  function whose signature changed, and each caller the change did not touch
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
  Follow calls to any depth and record the distance. The flow list shows the nearest first.
  (The prototype stops at distance 1; that is a shortcut to fix.)
- **moved**: a function or module that left one place and appeared in another with the same
  body (compare body hashes, then names). Shown as "moved", never as one deleted plus one new.
- **sure**: every call link says how it was found. `resolved` means the reader followed the
  name to one definition. `guessed_by_name` means only the name matched. The page draws guesses
  differently and counts them. Unresolved calls are counted under blind spots.
- **Groups**: a large pull request usually mixes several jobs. Put changed definitions and the
  changed code that uses them into one group (the ClusterChanges idea, section 13). Order groups
  so that what others depend on comes first. The overview lists groups in that order; nothing
  on the page is ever listed alphabetically.
- **not_updated**: a function's signature changed but a caller was left as it was. This is the
  completeness signal that studies say reviewers miss most.
- **new_values**: new constants and enum members. A new background job registered by name in a
  config table shows up here even when no decorator marks it.

## 5. The page

REQUIREMENTS.md says what the page must do; this section says how it is built and what exists.
The page in `web/` is the reference for behaviour. `examples/litestar-fullstack-react.html`
shows it on a public pull request. The old `examples/litestar-fullstack-pr237.html` is the
prototype's page and is not a reference any more.

### What the page does today

- **The map is the first screen.** Boxes are packages: the ones the change touched, plus the
  ones one call away. No click is needed to see the picture.
- **Details open in place.** Click a package and it opens into its modules; a module opens into
  its functions and the calls between them. Click a box's title to close it. Neighbours keep
  their positions. Calls roll up to whatever boxes are on the map. Boxes a view opened close
  again when the view is left.
- **One layout for Before, Now and What changed.** The layout is computed once for the union of
  both sides, so boxes never move when the switch changes. Deleted things are not drawn in Now;
  new things are not drawn in Before.
- **Colour plus words.** Green new, red deleted, amber changed, plain not edited. Every colour
  also has its word in the legend and in the panel. Functions where only comments or
  docstrings changed are drawn grey and counted.
- **Arrows mean "calls".** A new call, a removed call, and both are drawn differently. Calls
  matched by method name only are marked in a different line style and listed in the legend.
- **The details panel opens on a click and closes again** (the X, or `Esc`). It is secondary
  to the map; it never replaces the picture with a long list.
- **Click a function**: its diff, one column, per function, with tabs Before, Now and
  Whole file (the whole file on each side). `j` and `k`, and the Previous and Next buttons,
  walk through the changed functions in map order.
- **Click an arrow**: the pairs of calls behind it, added and removed.
- **How it runs (flows).** Routes, tasks and event listeners that are new, moved, removed or
  run changed code are shown as ordered steps, before and now side by side, with added,
  removed and changed steps marked. Choosing a flow numbers its path on the map. Each step
  opens its function. The order is the order calls are written in the code.
- **Parts of the change.** Modules joined by a new or removed call can be lit up together.
- **Flags.** The reader can flag a box, an arrow or a flow and write a note. Notes are kept in
  the browser, listed in one place, and copied or downloaded as Markdown (`# Review notes:`,
  numbered items, each with `Where:` and the note) for the author or an AI agent. Flags never
  leave the machine.
- **What the reader could not follow.** The page shows the totals: calls followed for certain,
  matched by method name only, and not followed. The data file carries the same
  `reader: {followed, guessed, missed}`.
- **What you have looked at** is marked on the boxes.
- **Search** over module names, function names and route paths. `/` focuses it, `Esc` returns
  to the whole picture.
- **"Whole picture" button** returns to the first screen; Back and Forward in the browser walk
  through the views, and every view has an address (`#...`), so a link can point at one box,
  arrow or flow.
- **Light and dark theme.** It starts from the system setting; a switch in the header changes
  it and the choice is remembered in the browser.
- Zoom with scroll, move by dragging, minimap. Works in current Chrome, Firefox and Safari.

### Not built yet

- The plan view in the page (section 10), editing a plan, and plan against built.
- Calling lines on arrows (the lines added or removed in a call).
- Step order that follows branches and loops.
- `--watch`.
- Moved-code detection beyond a deleted and a new module in one package sharing function
  names.
- A page that reads the delta file of section 4; it reads the prototype's data shape today.
- Languages other than Python.

Words on the page follow AGENTS.md rule 3. Test the wording on someone new to the tool.

### How the page is made

- TypeScript + React, built with Vite into a single HTML file (`vite-plugin-singlefile`).
- The map is drawn with React Flow (`@xyflow/react`): zoom, drag, minimap and click handling
  come from the library, not from our own code.
- Layout by ELK (`elkjs`, layered, left to right, nested groups), computed in the browser.
  Parts with no call between them are laid out one by one and packed into rows; otherwise the
  layered layout stacks them into one tall column.
- Lay out the union of before and after once, so boxes never move between views.
- Layout must be deterministic for a given delta.
- Build with `npm run build` in `web/`. The built page is about 1.9 MB, most of it ELK. There
  is no size budget beyond that; a 10,000-line pull request must open in under 2 seconds.

If ELK cannot keep nested groups readable on the acceptance examples, say so with screenshots
before choosing something else.

## 6. Languages

The first release reads six: **Python, TypeScript and JavaScript, C and C++, Java, Rust, HTML.**

One approach for all of them, so there is one install and one design:

- Parse with tree-sitter through `tree-sitter-language-pack` (prebuilt wheels, no compiler).
- A shared core does the work that is the same everywhere: definitions, signatures, body
  hashes, imports, the cache. Each language adds a small file: its tree-sitter queries, how its
  imports and names resolve, and its table of entry-point patterns.
- Our own name resolver on top: imports and includes, module-level names, class hierarchy,
  `self` / `this` calls, and declared types of fields and constructor parameters (this is what
  finds calls made through dependency injection).
- Every call link carries `sure` (section 4). Never drop an unresolved call silently.

What to expect, as a judgement and not a measurement: Java, TypeScript and Rust resolve well
because types are written down; Python is middling; C and C++ are weakest (macros, templates,
virtual calls). Measure and publish the resolved share per language on the examples.

Entry points, as tables of patterns:

- Python: FastAPI, Flask, Litestar, Django REST and Django URL lists, Starlette; Celery-style
  jobs; Click and Typer commands.
- TypeScript and JavaScript: Express, Fastify, NestJS, Next.js route files, tRPC; a page route
  added or removed in a front-end app.
- Java: Spring MVC and JAX-RS annotations, `main`, scheduled jobs.
- Rust: axum, actix-web and rocket routes, `main`, clap commands.
- C and C++: `main` and exported functions in public headers.
- HTML: each file is a module. Links are: scripts and stylesheets it loads, templates it
  includes or extends, custom elements it uses, and forms and links that point at a route.

Always compose a route path with its router or controller prefix.

A mixed repo produces one map. Unsupported file types are counted under blind spots.

Not in the first release: SCIP indexers, language servers or anything that needs the project
to build. They can come later as an opt-in for better resolution.

Python is proven by the prototype (with `ast`, not tree-sitter). The other five are not. Each
starts with a short trial on one public project: index two commits, report the resolved share,
then build.

## 7. Speed

- Index each file once and cache by git blob id under the user cache folder. A second run on a
  nearby commit re-reads only changed files.
- Targets on a repo of 5,000 source files: first run under 60 seconds, later runs under 10.
- The prototype re-reads everything and takes about two minutes for two trees of a large
  repo. That is the number to beat.

## 8. The skill

`skills/changemap/SKILL.md`, in the open Agent Skills format (agentskills.io), so it works in
more than Claude Code. Kept thin, because the tool does the work. Detail is in
`skills/changemap/references/`: `data-file.md`, `plan-file.md`, `feedback.md`.

1. Find the two commits from what the user said (a PR number, a branch, "my changes").
2. Run `changemap ... --json FILE --open`, tell the user where the page is.
3. Pass on `reader: {followed, guessed, missed}`: what the script could not follow.
4. Answer follow-up questions from the data file first; read code only when asked.
5. A summary only when the user asks: at most five plain sentences from the data file, labelled
   as written by a model. Never put model text into the page.
6. When proposing a feature or a large change, write a plan file (section 10), run
   `changemap --plan`, and wait for the user's review before writing code.
7. When the user hands back a flags Markdown file, answer or fix each item, then run
   changemap again.
8. Feedback about the tool follows `references/feedback.md`: draft, search for duplicates,
   leave out the user's code and names, show the draft, file only after a yes.

The plugin (`.claude-plugin/`) gives Claude Code the skill. The `changemap` command is
installed separately.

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
- No handling of moved or renamed code: a move shows as one deleted and one new module.
- Unresolved calls are dropped from the map without a mark.
- No groups and no reading order: 49 boxes arrive at once.
- No list of callers that were not updated after a signature change.
- Migrations, dependency files and config changes are not shown at all.
- No tests.

## 10. Plan before code (confirmed by the owner)

The same page shows a change that does not exist yet. When an AI proposes a feature, it also
writes a small plan file in the delta format: modules it will add, delete and change, the
links between them, the entry points, and one plain sentence per module on what it is for.

- `changemap --plan plan.json` draws the plan on top of the real index of the current commit.
  Views: Today / After the plan / What the plan changes.
- Planned boxes and arrows are dashed and the page says, on screen, that a dashed line is a
  claim by a model and not computed from code.
- After the code is written, `changemap --plan plan.json BASE HEAD` marks each planned item as
  built, not built, or built but not planned.
- Tokens are spent only on writing the plan file, which the model does anyway.
- The skill tells the model to write the plan file and run this whenever it proposes work.

`plan/plan.json` in this repo is the plan for building this tool, written in that format. The
design for this view is the "Plan view" artboard the owner holds; `plan/README.md` describes
it. The first job of this feature is to draw that file.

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

**M2. Plan before code.** Section 10. Acceptance: `changemap --plan plan/plan.json` draws this
repo's own plan; after M1 the built-or-not marks are correct for it; browser tests cover the
three views.

**M3. Five more languages.** One trial and one reader each. Acceptance per language: the
fixture cases of M1, one public pull request of over 1,000 lines in `examples/`, and the
resolved share measured and written in the README.

**M4. Skill and plugin.** Install from a clean machine, run the skill on a PR number, get the
page. The skill writes a plan file when it proposes work. README shows the real commands.

**M5. Does it help?** Give three people who have not seen the tool a large public pull request
and the page. Ask five questions about what the change does. Write down what they got wrong
and fix the page. No study has measured how people understand large AI-written pull requests,
so this is the only evidence the tool will have.

M1's reader, M1's page and the M3 language trials do not depend on each other once the delta format
in section 4 is fixed, so three agents can work at the same time.

## 12. What the prototype showed

- On a private pull request of about 6,000 lines: 49 boxes and 66 links after leaving out
  unchanged links; removed routes, new job names and first-time links were found by the script;
  a reader could follow one route from its handler to the new module it now reaches.
- On the public example: the replacement of two `signals` modules by two `listeners` modules
  and a new `domain` package are visible at a glance.
- Not shown yet: that it helps on a 15,000-line change, that any language but Python works, and
  that people other than the owner find it clear.

## 13. What the design takes from research

A research pass was done on 2026-11-28. Links were collected by a search agent and not all
were opened in full; treat details as leads to check, not as settled fact.

- Understanding a change is the main work of review, and tools support it poorly (Bacchelli and
  Bird, 2013). This tool is for understanding only.
- Reviewers struggle most with a change's completeness and its effect on other parts (Tao et
  al., 2012). Hence `not_updated` and the "is called by" lists.
- Grouping changed definitions with their changed uses matches how developers split a change
  (Barnett et al., ClusterChanges, 2015). Many changes mix unrelated work (Herzig and Zeller,
  2013). Hence groups.
- The order in which files are shown changes what reviewers notice; alphabetical order is not
  neutral. Hence a reading order and the "looked at" marks.
- Moved and renamed code must be detected or the picture lies (GumTree, RefactoringMiner).
- For graphs that change over time people prefer boxes and arrows, but that advantage shrinks
  as graphs grow; a matrix or list stays readable. Hence the map starts at packages, and flows are ordered lists.
- Python call graphs by static analysis reach high precision but miss calls (PyCG reports
  about 99% precision and 70% recall). Hence the `sure` mark and the blind-spot count.
- stack-graphs is archived; SCIP indexers and Joern need Node, a JVM or a building project.
  Hence tree-sitter plus our own resolver.
- Nearby open-source tools found (not tried): vizzle, codiff, CodeBoarding, diffcore. None
  was seen to cover these six languages with click-through signatures and route reach. Check
  them before the first public release and say honestly how this tool differs.
