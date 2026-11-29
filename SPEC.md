# changemap: build spec

This is the design document. It says how changemap is built and how to know it works. Where a
part is not built, it says so. `AGENTS.md` holds the rules. `REQUIREMENTS.md` wins where the two
disagree. `examples/` shows the page on real pull requests.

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
    changemap pr NUMBER          a pull request of this repository: through `gh` if installed,
                                 else read from `origin` as a web address
    changemap URL                a pull request or compare link (GitHub), or a merge or pull
                                 request on GitLab, Gitea, Forgejo, Codeberg, Azure DevOps or
                                 Bitbucket Cloud, read from the server with no clone
    changemap --remote URL BASE HEAD   two commits on any git server, with no clone
    changemap --watch [BASE]     the working tree against BASE, redrawn as files change
    changemap --plan plan.json   draw a plan file on today's code (section 9)
    changemap --plan plan.json BASE HEAD   the plan against what was built
    changemap --plan plan.json URL         the same, for a pull request on a server
    changemap doctor             check git, Python, the language packages, optional gh and the
                                 cache folder; print versions and one fix per problem
    changemap feedback           draft a GitHub issue about the tool itself
    changemap --version

Options: `--out FILE` (default `changemap.html` in the current folder), `--open` (open the page
in the browser), `--json FILE` (also write the data file agents read; section 4), `--outline FILE`
(also write a short plain-text outline for an agent; `-` is standard output, and then the page's
path goes to standard error), `--flows FILE` (flows an agent wrote, checked against the map; read
again on every rebuild with `--watch`, where a missing or bad file is a note and not an error),
`--repo DIR`, `--port N` (with `--watch`), `--no-cache`.

- `BASE` defaults to the merge base of `HEAD` and the repo's default branch. `HEAD` defaults to
  the current commit.
- The command prints the path of the page it wrote.
- Exit code 0 when a page was written. `doctor` exits non-zero only on a real failure. Errors
  are one plain sentence that says what to do.
- `feedback` follows the flow in `skills/changemap/references/feedback.md`: a draft, never a
  filed issue without the user's yes. Feedback about the tool is not the same as flags.

It reads both commits straight from git objects. It never checks anything out and never changes
the working tree. On a local repository it makes no network request. The network is used only
when asked: `pr` uses `gh` if installed (else it fetches from `origin`), `feedback` uses `gh`;
`URL` and `--remote` fetch from the git server named
(a shallow, filter-less-than-blobs fetch of the two commits and of the source files a reader
reads, into a throwaway bare repository in the cache folder, deleted after 30 days unused) and,
for a pull request link, ask that site's web API once or twice for the title and the base (through
`gh` if installed). `--watch` serves the page on
`127.0.0.1` only.

## 3. How it is built

    two commits ──> index (per commit, per language) ──> delta ──> page

1. **Extractor**, one per language. Reads the source files of one commit and writes an index:
   definitions, signatures, calls, entry points, named values.
2. **Delta.** Compares the two indexes. Language-neutral. Writes one JSON document.
3. **Page.** A prebuilt single HTML file plus the delta JSON placed inside it. The page reads
   only the delta. It knows nothing about Python or TypeScript.

This split is the main design rule. A new language is a new reader and nothing else: the
`Reader` contract is in `src/changemap/readers/base.py`.

Layout:

    src/changemap/        Python package: cli.py, git.py, snapshot.py, reader.py (links calls),
                          delta.py, plan.py, watch.py, remote.py, cache.py, page.py, page.html
      readers/            one adapter file per language; base.py is the contract
    web/                  page source (TypeScript); builds the page that ships as page.html
    skills/changemap/     the agent skill (Agent Skills format)
    .claude-plugin/       Claude Code plugin and marketplace files
    tests/  examples/  docs/

Install: `uv tool install changemap` or `pipx install changemap`. Python 3.10+. Users do not
need Node, a JVM, a compiler or Graphviz; maintainers build `web/` and the built page ships
inside the package.

## 4. The delta file

Not built yet: this is a target shape. The page and `--json` use the page's own data shape,
which `skills/changemap/references/data-file.md` describes and which is what exists today. Field
names in this section may change; the content may not shrink.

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
  (The first version stopped at distance 1; it now goes up to four calls deep.)
- **moved**: a function or module that left one place and appeared in another with the same
  body (compare body hashes, then names). Shown as "moved", never as one deleted plus one new.
- **sure**: every call link says how it was found. `resolved` means the reader followed the
  name to one definition. `guessed_by_name` means only the name matched. The page draws guesses
  differently and counts them. Unresolved calls are counted under blind spots.
- **Groups**: a large pull request usually mixes several jobs. Put changed definitions and the
  changed code that uses them into one group (the ClusterChanges idea, section 11). Order groups
  so that what others depend on comes first. The overview lists groups in that order; nothing
  on the page is ever listed alphabetically.
- **not_updated**: a function's signature changed but a caller was left as it was. This is the
  completeness signal that studies say reviewers miss most.
- **new_values**: new constants and enum members. A new background job registered by name in a
  config table shows up here even when no decorator marks it.

## 5. The page

REQUIREMENTS.md says what the page must do; this section says how it is built and what exists.
The page in `web/` is the reference for behaviour. `examples/litestar-fullstack-react.html`
shows it on a public pull request, and `examples/plan.html` shows the plan view.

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
- **Click a function**: its diff, per function, in one column or side by side (the reader
  chooses), with tabs What changed, Whole file, Before and Now. A removed run of three or more
  lines that is added again elsewhere is tagged as moved. `j` and `k`, and the Previous and Next buttons,
  walk through the changed functions in map order.
- **Click an arrow**: the pairs of calls behind it, added and removed.
- **How it runs (flows).** Routes, tasks and event listeners that are new, moved, removed or
  run changed code are shown as ordered steps, before and now side by side, with added,
  removed and changed steps marked. Choosing a flow numbers its path on the map. Each step
  opens its function. The order is the order calls are written in the code. Changed functions
  that no entry flow reaches become parts (`kind: "group"`): one starting function and the changed
  code below it, with code shared by several parts made into parts of its own (`shared`, `uses`), and a
  part over 60 functions cut again below its starting function (`parts`, `of`), so a change with no route
  still has parts; each flow carries `changed`, `lines` and `spans`.
  An agent may name, order and complete the flows (`--flows`); the tool drops steps it cannot
  find and marks a hop with no call as claimed. `loose` lists changed functions on no flow.
- **Parts of the change.** Modules joined by a new or removed call can be lit up together.
- **What else changed.** The data lists the changed files the map does not draw (`other`: kind, line counts, and for
  test files the changed functions they name), the author's commit subjects (`commits`) and a pull request
  description when the site's reply holds it (`about`).
- **Flags.** The reader can flag a box, an arrow or a flow and write a note. Notes are kept in
  the browser, listed in one place, and copied or downloaded as Markdown (`# Review notes:`,
  numbered items, each with `Where:` and the note) for the author or an AI agent. Flags never
  leave the machine.
- **What the reader could not follow.** The page shows the totals: calls followed for certain,
  matched by method name only, and not followed. The data file carries the same
  `reader: {followed, guessed, missed, languages}`.
- **What you have looked at** is marked on the boxes.
- **Search** over module names, function names and route paths. `/` focuses it, `Esc` returns
  to the whole picture. `?` lists every key.
- **"Whole picture" button** returns to the first screen; Back and Forward in the browser walk
  through the views, and every view has an address (`#...`), so a link can point at one box,
  arrow or flow.
- **Light and dark theme.** It starts from the system setting; a switch in the header changes
  it and the choice is remembered in the browser.
- Zoom with scroll, move by dragging, minimap. Tested in Chrome; it uses no browser-specific feature.

### Not built yet

- Calling lines on arrows (the lines added or removed in a call).
- Step order that follows branches and loops.
- Moved-code detection beyond a removed run of lines inside one function's diff and a deleted
  and a new module in one package sharing function names.
- A page that reads the delta file of section 4; it reads its own data shape today.
- A list of callers that were not updated after a signature change (`not_updated`), and
  migrations, dependency files and configuration changes.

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
  is no size budget beyond that. Target: a 10,000-line pull request opens in under 2 seconds
  (not yet measured and published).

If ELK cannot keep nested groups readable on the acceptance examples, say so with screenshots
before choosing something else.

## 6. Languages

Six are read: **Python, TypeScript and JavaScript, Java, Rust, C and C++, HTML.** What each one
reads and misses is in `docs/languages.md`.

One approach for all of them, so there is one install and one design:

- Python is parsed with the standard library's `ast`. The others are parsed with tree-sitter
  through one prebuilt wheel per grammar (no compiler).
- A shared core does the work that is the same everywhere (`reader.py`, `delta.py`, the
  cache). Each language is one adapter file in `src/changemap/readers/` that produces the
  records of `readers/base.py`: definitions, signatures, body hashes, calls, imports, class
  members and parents, and entry points.
- Our own name resolver on top: imports and includes, module-level names, class hierarchy,
  `self` / `this` calls, and stated types of locals, fields and constructor parameters.
- Every call is followed, matched by name only, or not followed, and the page counts all three.
  Never drop an unresolved call silently.

A mixed repo produces one map. Files in a language no reader handles are ignored. Source files
that cannot be read (too large, minified, generated or broken) are skipped and counted.

Always compose a route path with its router or controller prefix.

Not in 1.0.0: SCIP indexers, language servers or anything that needs the project to build. They
could come later as an opt-in for better resolution. Not done: measuring and publishing the
share of calls followed per language on public projects.

## 7. Speed

- Each distinct file is parsed once and cached by git blob id under the user cache folder. A
  second run on a nearby commit parses only the files that changed.
- Targets on a repo of 5,000 source files: first run under 60 seconds, later runs under 10.
  Not yet measured and published.
- With no clone, the two commits and only the source files a reader reads are fetched, in one
  request.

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
6. When proposing a feature or a large change, write a plan file (section 9), run
   `changemap --plan`, and wait for the user's review before writing code.
7. When the user hands back a flags Markdown file, answer or fix each item, then run
   changemap again.
8. Feedback about the tool follows `references/feedback.md`: draft, search for duplicates,
   leave out the user's code and names, show the draft, file only after a yes.

The plugin (`.claude-plugin/`) gives Claude Code the skill. The `changemap` command is
installed separately.

## 9. Plan before code

The same page shows a change that does not exist yet. When an AI proposes a feature, it also
writes a small plan file in the delta format: modules it will add, delete and change, the
links between them, the entry points, and one plain sentence per module on what it is for.

- `changemap --plan plan.json` draws the plan on top of the real index of the current commit.
  Views: Today / After the plan / What the plan changes. The reader accepts, rejects or asks on
  each item, edits the plan on the map, and copies the answers and edits back for the AI.
- Planned boxes and arrows are dashed and the page says, on screen, that a dashed line is a
  claim by a model and not computed from code.
- After the code is written, `changemap --plan plan.json BASE HEAD` marks each planned item as
  built, not found in the code, or built but not planned (a fourth view, "Plan against built").
- Tokens are spent only on writing the plan file, which the model does anyway.
- The skill tells the model to write the plan file and run this whenever it proposes work.

`plan/plan.json` in this repo is the plan for building this tool, written in that format;
`examples/plan.html` is that plan drawn. `plan/README.md` describes the view.

## 10. Acceptance and status

What the tests check (`pytest`): small repositories written for the tests cover new, deleted and
changed modules; body, signature and comment-only changes; calls followed, matched by name and
not followed; routes and events with their ordered flows; test files left out; unreadable files
counted; the plan, plan against built, `--watch`, remote reading and the cache; each language
reader; and that the same input gives identical output.

Reproduced on a public pull request: `changemap ce750ec^ ce750ec` on litestar-fullstack gives
8 new modules, 2 deleted, 15 changed, with the signals-to-listeners replacement visible on the
map (`examples/litestar-fullstack-react.html`).

Not done:

- Browser tests that click through the page. The page is checked by hand in a real browser.
- Measured speed and resolved share per language on public projects (sections 6 and 7).
- Asking people who have not seen the tool to answer questions about a large public pull
  request with the page, and fixing what they get wrong. No study has measured how people
  understand large AI-written pull requests, so this is the evidence the tool still lacks.

## 11. What the design takes from research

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
- Nearby tools are compared in the README ("How it compares"). They were read about, not
  all run.
