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
    changemap --plan plan.json   check a plan file and draw it on today's code (section 9)
    changemap --plan plan.json --watch     serve the plan, wait for the developer's answers,
                                           print them and end
    changemap --plan plan.json --answers   print the developer's last answers again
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
`--repo DIR`, `--port N` (with `--watch`), `--stay` (with `--plan --watch`: keep serving after
the developer answers), `--no-cache`. With `--plan`, `--outline` writes the outline of the plan:
its parts, functions and steps by the plan's own names.

- `BASE` defaults to the merge base of `HEAD` and the repo's default branch. `HEAD` defaults to
  the current commit.
- The command prints the path of the page it wrote. `--plan FILE --watch` prints the address
  of the page, and then the answers; `--plan FILE --answers` prints only the answers.
- Exit code 0 when a page was written, or when the answers were printed. `doctor` exits
  non-zero only on a real failure. Errors are one plain sentence that says what to do; a plan
  file that does not fit the code gives one line for each problem (section 9). Both end with
  code 2.
- `feedback` follows the flow in `skills/changemap/references/feedback.md`: a draft, never a
  filed issue without the user's yes. Feedback about the tool is not the same as flags.

It reads both commits straight from git objects. It never checks anything out and never changes
the working tree, with one exception: `--plan FILE --watch` writes the developer's answers to
`FILE`'s name with `.answers.json` in place of `.json`, in the folder of the plan file, which
may be inside the repository. On a local repository it makes no network request. The network is used only
when asked: `pr` uses `gh` if installed (else it fetches from `origin`), `feedback` uses `gh`;
`URL` and `--remote` fetch from the git server named
(a shallow, filter-less-than-blobs fetch of the two commits and of the source files a reader
reads, into a throwaway bare repository in the cache folder, deleted after 30 days unused) and,
for a pull request link, ask that site's web API once or twice for the title and the base (through
`gh` if installed). `--watch` serves the page on
`127.0.0.1` only. With `--plan` that server also takes the answers from its own page (section
9); it takes nothing else and sends nothing off the machine.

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
                          delta.py, plan.py, plancheck.py (the check of a plan file),
                          answers.py (the answers file), planwatch.py (serves a plan and takes
                          the answers), watch.py, remote.py, cache.py, page.py, page.html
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
                   variables[]: name, kind, value_before, value_after, used_by_before[], used_by_after[]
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
shows it on a public pull request, `examples/plan-loop.html` shows a plan, and
`examples/plan-loop-built.html` shows that plan against the code built from it.

### What the page does today

- **The map is the first screen.** Boxes are the parts of the change, each holding the functions
  it touches; "By folder" draws packages instead: the ones the change touched, plus the ones one
  call away. No click is needed to see the picture.
- **One order for the whole change.** Every part has a number, on its card and in the panel's
  list. The parts a plan or an agent wrote keep the order they were given. Of the computed
  parts, those joined by calls are read together, a part before the parts it calls; a part an
  entry point starts comes first, then the part with most changed lines. The smaller parts
  follow, folder by folder, then the separate edits, which have a place in the order and no
  number. The map draws the parts in that order, three across, row after row. A line joins
  each part to the next: where the code joins the two (a call, a use of a variable) it is the
  arrow itself, with its count; where it does not, it is faint and dotted, and the key says
  "read next, no call". The other arrows between parts are drawn with the pointer on a card,
  through the gaps between the rows, over no card.
- **Next goes through the whole change.** "Start" on the first screen opens the first change of
  part 1. Next (`n` or `j`) goes to the next change of the part, and after the last one to the
  first change of the next part; Previous (`p` or `k`) goes back the same way. Every change is
  visited once. The panel says "Part 3 of 89 · change 41 of 298". A part whose changes were
  all opened has a tick in place of its number, on the card and in the list; the page keeps
  that in the browser, as it keeps flags. A plan that is being answered has no ticks: there
  the answers say what is left. An entry flow, which is no part, is walked to its last step.
- **An opened part reads top to bottom.** Its steps stand one under the other in the order
  they run, each with its number. A step is set in under the step that calls it (for a
  variable, the step that uses it), and a short line joins the two. Any other call between two
  steps of the part is drawn at the right edge of the part when one of the two is picked or
  pointed at. Steps with no call between them (the separate edits) stand in two columns, more
  for a very long list. Boxes are not grouped by module here: the module is the small line in each box.
  A call between a step and another part gets no line: the step says how many other parts call
  it and how many it calls ("← 15 parts · → 2 parts", green or red when every one of those calls
  is new or removed), and when the step is picked the cards of those parts say so. The calls
  are listed in the panel.
- **An entry point opens as one list.** A flow that is not a part of the change (a route, a
  command, a task) is drawn alone on the map as a box of its own: its steps top to bottom in the
  order they run, numbered and set in as in the panel beside it, the steps that were not edited
  in their place and joined by a plain grey line. It used to open every part that holds one of
  its steps. In Before and in Now it holds the steps of that side; a flow with no step on that
  side is one card that says "Did not exist before the change." A step that was not edited
  opens as its function or module and the list stays on the map. This holds in By folder too:
  a flow opened there is shown by part until the reader is back at the whole picture, which is
  drawn by folder again.
- **A very large change stays readable.** The map draws the 24 biggest parts in reading
  order and the 150 biggest of the smaller parts under them, and says how many there are. The
  others are reached by search and by folder. Lists in the panel show a screen and grow on
  request. On a picture with more than 160 arrows, layout uses only the two strongest arrows
  of each box; the other arrows are drawn when a box is pointed at or picked, and the map says
  how many are waiting.
- **Details open in place.** Click a package and it opens into its modules; a module opens into
  its functions and the calls between them. Click a box's title to close it. Neighbours keep
  their positions. Calls roll up to whatever boxes are on the map. Boxes a view opened close
  again when the view is left.
- **One layout for Before, Now and What changed.** The layout is computed once for the union of
  both sides, so boxes never move when the switch changes. Deleted things are not drawn in Now;
  new things are not drawn in Before. An opened part is the one exception: in Before and in Now
  it holds the steps of that side only, closed up and set in by that side's calls, so each
  reads as the flow on that side with no gaps.
- **Colour plus words.** Green new, red deleted, amber changed, plain not edited. Every colour
  also has its word in the legend and in the panel. Functions where only comments or
  docstrings changed are drawn grey and counted.
- **Arrows mean "calls".** A new call, a removed call, and both are drawn differently. Calls
  matched by method name only are marked in a different line style and listed in the legend.
- **Facts in view, explanations one click away.** A count worked out from the code is always
  shown. The sentences that say how to read a list ("a step set further right is called by the
  one above it") are behind "How to read this" beside the count.
- **A thing is said once on the first screen.** By part the parts stand on the map, so the panel
  beside it does not list them a second time: the list of parts, the biggest changes by file and
  the rows of entry points are one click away, and what the author wrote is one row that opens.
  Where the map cannot draw every part (a very large change), and for a plan, the list of parts
  stays open, because it is then the way to the rest. In a part's panel the parts it calls and
  is called by are one line of counts ("Called by 15 parts", "Calls 2 parts"); a click on a
  count lists the names under it, each with its number of calls. A single part is named in the line.
- **The key says the colours**, and by part the dotted line "read next, no call", which no
  colour explains. The other kinds of line, and what a click and a drag do, are behind "Lines
  and clicks" in the key.
- **A list opened once stays open.** The page remembers that the reader opened the list of
  parts, the biggest changes or the rest of the key, and shows it open on the next visit to
  that screen. In a part's panel the names under a count stay open from one part to the next.
- **The details panel opens on a click and closes again** (the X, or `Esc`). It is secondary
  to the map; it never replaces the picture with a long list.
- **Click a function**: its diff, per function, in one column or side by side (the reader
  chooses), with tabs What changed, Whole file, Before and Now. The code comes first, right
  under the name. One line above it counts what is around the function (Calls, Uses, Called by,
  Flows, Tests); each count goes to its list, and the lists stand below the code. A call is
  listed once. When the function was reached on a flow, its calls are in the order they run and
  a name goes to its step on that flow. The code is coloured by a small reader of our own
  (comments, strings, keywords, numbers, the name after `def` or `class`) for Python,
  TypeScript and JavaScript, Java, Rust, C and C++; other files are plain, and so is a text of
  more than 400,000 characters. The colours are blue, violet and grey, so green, red and amber
  keep their one meaning. An added or removed line has a bar at its left edge and a light
  tint; the words that changed inside it have a strong mark. A long line that wraps goes on
  at its own indent, two characters in. A new or deleted function shown as plain code wraps the
  same way and has the same Wrap button. A removed run of three or more
  lines that is added again elsewhere is tagged as moved. A line that stays where it was and only
  starts further in or out is shown once, marked as indent only. `j` and `k`, and the Previous and Next buttons,
  walk through the changes in the reading order of the parts.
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
- **Search** over module names, function names and route paths. `/` focuses it, Enter opens
  the first thing found, `Esc` returns to the whole picture (from a box you are typing a note
  in, `Esc` first only leaves the box). `?` lists every key.
- **"Whole picture" button** returns to the first screen; Back and Forward in the browser walk
  through the views, and every view has an address (`#...`), so a link can point at one box,
  arrow or flow.
- **Light and dark theme.** It starts from the system setting; a switch in the header changes
  it and the choice is remembered in the browser.
- Zoom with scroll, move the picture by dragging its background, minimap. Tested in Chrome; it
  uses no browser-specific feature.
- **Variables.** A variable outside a function that was added, changed or deleted is a box with
  a variable mark, a double border and its value: `0.2 → 0.25`, `= 30` for a new one, `was "EUR"`
  for a deleted one. An arrow with an open head runs from each function that reads or writes it;
  it says "uses", and is counted apart from calls everywhere (the arrow's panel, a function's
  "Uses" list, "Uses variables of" between parts). A function that uses a changed variable is
  drawn even when its code was not edited. The variable's panel shows the line before and now
  and lists who uses it on each side, with the file, the line and the code of each use. By part, a variable sits in the one
  part that uses it; the rest are one part named "Variables", each with its users. Python only;
  not built yet for the other languages.
- **Drag a box** to move it; an open box is dragged by its title row. Its arrows follow. A box
  inside an open box stays inside it. A button on the map puts the boxes back. A moved box
  keeps its place until the picture is drawn again (a box is opened or closed), and is found
  there again on Back.
- **Drag the corner of a box** (bottom right, shown when the pointer is on the box) to make it
  larger or smaller. A box made larger shows its whole name on as many lines as it has room
  for. Its arrows are drawn again to its new edge. The same button puts the size back. This is
  kept as a moved box is: in the page only, until the picture is drawn again.
- **Inside an open module** of up to 120 boxes, the functions are laid out by the calls between
  them: callers at the left, what they call at the right, with every arrow drawn, and the
  functions no call joins in columns beside them. A longer module is a list in columns; the
  arrows between its functions are drawn for the picked function, in the gaps between the boxes.
- **Before and Now in a function's panel.** Before shows the code and the signature as they
  were and leaves out calls that are new; Now shows them as they are and leaves out calls that
  were removed; What changed shows the diff. The tabs still switch by hand.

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
- Lay out the union of before and after once, so boxes never move between views (an opened
  part is laid out for the side shown; see "One layout for Before, Now and What changed"
  above).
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
   `changemap --plan FILE --watch --open`, read the answers it prints, change the plan and run
   it again until the answers say approved. Write code only then.
7. When the user hands back a flags Markdown file, answer or fix each item, then run
   changemap again.
8. Feedback about the tool follows `references/feedback.md`: draft, search for duplicates,
   leave out the user's code and names, show the draft, file only after a yes.

The plugin (`.claude-plugin/`) gives Claude Code the skill. The `changemap` command is
installed separately.

## 9. Plan before code

The same page shows a change that does not exist yet. When an AI proposes a feature, it also
writes a small plan file. The page draws it like a finished change: the parts of the work, the
functions of each part in run order, what each function does and its steps, and the calls.
The format, with an example, is in `skills/changemap/references/plan-file.md`.

**The plan file** (version 2; version 1, files with function names only, is still drawn):

- `parts[]`: `title`, `why`, `steps` (functions in run order), optional `skim`.
- `modules[]`: `path`, `status` (`new`, `changed`, `deleted`), `why`, `functions[]`. A function
  is a signature as text, or `{sig, status, does, steps, calls}`; a step is plain words or
  `{"call": "path:function", "text": ...}`.
- `modules[].variables[]`, optional, Python files only: `name` (`RATE` or `Class.FIELD`),
  `status` (`new`, `changed`, `deleted`, read as for a function), `value` (the line that sets
  it, for `new` and `changed`), `does`, and `used_by` (functions, as `path:function`, that read
  or write it). A part may list a variable in its `steps` as `path:NAME`; a part that lists a
  function shows the planned variables that function is said to use.
- `links[]` and `entries[]`, both optional; `title`, `note`, `base_sha`.
- A function is named `path:function` everywhere.

**The check** (`plancheck.py`). Before anything is drawn the file is compared with the code at
HEAD: a `new` file must not exist, a `changed` or `deleted` one must; a `changed` or `deleted`
function must be in its file; a `new` variable must not be in its file at HEAD, a `changed` or
`deleted` one must; every call, step, `used_by` and link must name something in the plan or in
the code; a removed link must be a call the code has. A plan with problems is not drawn: the
command prints the count and one line for each problem and ends with code 2. When the files a
plan marks `new` exist, the message names the command that shows the plan against the code.

**The page.** Views: Today, After the plan, What the plan changes. The first screen is the
plan's parts with their reasons and the calls between them. Planned boxes and arrows are
dashed, and the key says that dashed means planned and not code yet. A function shows what it
does and its steps; a step that is a call leads to the function it calls. Every part, function,
step and call takes one of four answers (OK, Not needed, Ask with a note, More detail), by
button or by key (`a`, `x`, `q`, `m`); a call also takes "Call this instead", picked from the
functions of the plan and of the code. No answer means no objection. The page has no form to
edit the plan.

**The answers** (`answers.py`). An answer is kept under a key made of names (`f:path:function`,
`part:title`, `c:from>to`, `s:path:function:` and a digest of the step), with a digest of what
the plan said there. So an answer stays on the same thing when the plan is revised, and stops
counting when the plan changes what it says there. The file is `plan.answers.json` beside
`plan.json`; its state is `draft`, `sent` or `approved`, and it remembers what the plan said
when the answers were last sent.

**The hand-back** (`planwatch.py`). `changemap --plan FILE --watch` serves the page on
`127.0.0.1` and waits.

- The port is worked out from the plan's path, so the address is the same on every run and a
  page left open finds the next run. `--port N` picks another.
- The server takes one request that writes: `POST /answers` from its own page. It is refused
  unless the `Host` is the server's own address, the content type is `application/json`, the
  body is at most 1,000,000 bytes, and the header `X-Changemap-Token` holds the token made for
  this run and given only to the page. It writes only the answers file.
- Answers are saved as they are made. When the developer presses Send or Approve, the command
  prints the answers (first line `changes asked`, `approved` or `approved with changes`; then
  one line for each answer; then what to do next) and ends with code 0. `--stay` keeps it
  serving. `--answers` prints the last answers again without serving.
- When the plan file or HEAD changes, the page is drawn again. It marks what is new, changed
  or gone since the answers were last sent, and shows the number of the round.
- While the command is not running, the page says it is not connected, keeps the answers,
  offers them as text to copy, and sends them when the command is back.
- A page written as a file (`changemap --plan FILE` with no `--watch`) cannot send. It offers
  the answers as text to copy.

**Plan against built.** After the code is written, `changemap --plan FILE BASE HEAD` marks each
planned item as built or not found in the code, and each changed thing the plan never named as
built but not planned (a fourth view, "Plan against built"). The plan's parts are the parts of
the page, each with how many of its functions were built, not found, or changed without being
planned; a built function shows what the plan said beside its code. Files match by path and
functions by name. A planned variable is a box like a function: built when the code has that
variable with that change (new, deleted or changed), not found when not, and never planned when
the code changes one the plan did not name. A function that uses a variable is a use, drawn and
counted apart from the calls: a use is never a call that was not planned.

Tokens are spent only on writing the plan file, which the model does anyway. The skill tells
the model to write the plan file and run this whenever it proposes work.

`plan/plan-loop.json` in this repo is the plan this hand-back was built from, in version 2;
`plan/plan.json` is the plan for building the tool, in version 1. `examples/` holds both drawn.
`plan/README.md` says how to draw them.

Not built yet: a plan drawn against the working tree while the code is being written; answer
buttons on the box itself; a way for a plan to say that something is renamed.

## 10. Acceptance and status

What the tests check (`pytest`): small repositories written for the tests cover new, deleted and
changed modules; body, signature and comment-only changes; calls followed, matched by name and
not followed; routes and events with their ordered flows; test files left out; unreadable files
counted; the plan, the check of a plan file, the answers file and the server that takes the
answers (its refusals too), plan against built, `--watch`, remote reading and the cache; each
language reader; and that the same input gives identical output.

Reproduced on a public pull request: `changemap ce750ec^ ce750ec` on litestar-fullstack gives
7 new modules, 2 deleted, 16 changed, with the signals-to-listeners replacement visible on the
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

A second pass was done on 2026-11-30 for the way the page is laid out. Each source below was
found by a web search and its abstract or summary was read; the full texts were not.

- Of five rules for drawing a graph that were tested on readers, fewer crossing lines helped
  understanding by far the most; fewer bends and more symmetry helped less (Purchase, "Which
  Aesthetic Has the Greatest Effect on Human Understanding?", Graph Drawing 1997, LNCS 1353,
  doi:10.1007/3-540-63938-1_67). Hence an opened part is a list with one short line per step,
  and the other calls are drawn only for the step picked or pointed at.
- About four things can be held in mind at once (Cowan, "The magical number 4 in short-term
  memory", Behavioral and Brain Sciences 24(1), 2001, doi:10.1017/S0140525X01003922; the
  figure is argued over in the replies printed with it). Hence a step's place says who calls
  it, so the reader does not carry an arrow across the map, and a panel says each thing once.
- Put what matters most first and the detail after it, because a reader may stop at any point
  (Schade, "Inverted Pyramid: Writing for Comprehension", Nielsen Norman Group, 2018). Hence
  a function's panel starts with its code, and the lists around it stand below.
- Show the main things first and put the rest one step away; what is on the first screen is
  read as what matters (Nielsen, "Progressive Disclosure", Nielsen Norman Group). "Get rid of
  half the words on each page, then get rid of half of what's left" (Krug, "Don't Make Me
  Think", chapter "Omit needless words"). Hence the words that say how to read a list are
  behind "How to read this", and the counts worked out from the code stay in view.
