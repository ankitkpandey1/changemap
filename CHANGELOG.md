# Changelog

All notable changes are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project follows
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.2.0]

### Added
- Drag the corner of a box on the map to make it larger or smaller. A larger box shows its
  whole name. The button that puts moved boxes back puts sizes back too.
- Code is coloured: comments, strings, keywords, numbers and the name after `def` or `class`,
  for Python, TypeScript and JavaScript, Java, Rust, C and C++. No new dependency: the page
  reads the code with a small tokenizer of its own.

### Changed
- In a diff, an added or removed line has a bar at its left edge and a lighter tint, and the
  words that changed in it have a stronger mark. A long line that wraps keeps its indent.
- An opened part reads top to bottom: its steps stand one under the other in run order, a step
  set in under the step that calls it, with a short line between the two. The other calls
  inside the part are drawn at its right edge when a step is picked or pointed at. Boxes in a
  part are no longer grouped by module. Separate edits stand in two columns.
- An entry point (a route, a command, a task) opens on the map as one list of its own steps,
  top to bottom, numbered and set in as in the panel, with the steps that were not edited in
  their place. It used to open every part that holds one of its steps: 22 boxes and 75 steps
  for one route of the example, now 1 box and 10 steps. The same list is drawn when the flow
  is opened from By folder; the whole picture is by folder again.
- A step's calls from and into other parts are no longer drawn as lines across the map. The
  step says the count ("← 15 parts", "→ 2 parts"), in green or red when all of them are new or
  removed. When the step is picked, the cards of those parts say "calls this step" or "this
  step calls it". The calls themselves are listed in the panel, as before.
- In Before and in Now an opened part holds the steps of that side only, closed up.
- A function's panel starts with its code. One line above the code counts its calls, uses,
  callers, flows and tests; each count goes to its list, which now stands below the code.
- A function's calls are listed once. The names that stood beside the code ("Calls next",
  "Uses", "Called by") are gone; the lists below the code carry them. When the function was
  reached on a flow, its calls are in the order they run and a name goes to its step on that
  flow.
- The first screen says a thing once. By part, the panel beside the map no longer lists the
  parts a second time: the list of parts, the biggest changes by file and the rows of entry
  points are one click away, and the author's words are one row that opens. For a plan, and for
  a change with more parts than the map draws, the list stays open.
- A part's panel says how many parts it calls and is called by in one line ("Called by 15
  parts"); a click on a count lists the names, each with its number of calls. It used to name
  every one in bold links.
- The key shows the colours and, by part, the dotted line "read next, no call". The other
  kinds of line, and what a click and a drag do, are behind "Lines and clicks".
- A list the reader opened stays open: the page remembers it.
- A new or deleted function shown as plain code wraps its long lines, with the same Wrap
  button as a diff.
- The map starts under its buttons when they take two rows, so the note about more arrows does
  not cover a box's name.
- Fewer words at rest. The words that say how to read the parts and the steps are behind
  "How to read this"; the counts stay in view. A step in a part's panel is two lines: its name,
  then its module, what happened to it and its marks. The card of edits in one file shows the
  file's path where it used to repeat one sentence.

## [1.1.0]

### Added
- A plan can name variables to add, change or delete (Python only): a `variables` list in a
  module of the plan file, with the functions that use each. They are drawn as variable boxes,
  answered with the same keys as functions, and plan against built says built, not found or
  never planned. A use is drawn and counted apart from a call, and the lists of built and
  never planned say "variable" and count variables apart from functions.
- "Start" on the first screen opens the first change of part 1. A part whose changes were all
  opened shows a tick in place of its number, on its card and in the list; the page keeps this
  in the browser.
- A plan reads like a finished change that has not been made yet. Version 2 of the plan file
  has parts (what each is for, and its functions in run order), and for each function one
  sentence on what it does, its steps in plain words and its calls. The first screen of a plan
  is its parts with their reasons. Version 1 files are still drawn.
- A plan file is checked against the code before it is drawn. One that does not fit (a "new"
  file that exists, a call to a function that is not there, a path that matches nothing) is
  refused with one line for each problem and exit code 2.
- Answers to a plan, by clicking: OK, Not needed, Ask (with a note) and More detail on any part,
  function, step or call, and "Call this instead" on a call, picked from a list. Keys `a`, `x`,
  `q` and `m` do the same. No answer means no objection.
- `changemap --plan FILE --watch` serves the plan on `127.0.0.1`, takes the answers from its own
  page, keeps them in `FILE`'s folder as `plan.answers.json`, prints them when the developer
  presses Send or Approve, and ends. Nothing is copied by hand. `--stay` keeps it serving;
  `--answers` prints the last answers again.
- When the plan file changes, the served page draws the next round and marks what is new,
  changed or gone since the last answers. An answer stays on the thing it was given to.
- Plan against built is read by the plan's own parts: each part with what was built, what was
  not found in the code and what changed without being planned. A built function shows what the
  plan said beside its code.
- `--outline` with `--plan` writes the outline of the plan by its parts, functions and steps.
- `--stay` without a served plan, and `--answers` without a plan, say what they go with.
- `plan/plan-loop.json`, the plan this work was built from, and two example pages:
  `examples/plan-loop.html` and `examples/plan-loop-built.html`.
- Arrow keys move between boxes on the map. "Skip to the map" is the first Tab stop.
- A "Wrap" button on a diff, so the changed end of a long line is not off the edge.
- Enter in the search box opens the first thing found.
- Variables, for Python. A variable outside a function (a module value, a constant, a class
  field, an enum member) that was added, changed or deleted is a box on the map with its old and
  new value. An arrow marked "uses" runs from every function that reads or writes it, and a
  function that uses a changed variable is drawn even when its own code was not edited. A
  variable has a panel with its line before and now and the list of who uses it; under each name
  is the file, the line and the code where it does, also for a file that was not edited. Under
  By folder an arrow to a changed variable is drawn at rest, also when the use is as before. In
  the data file a variable is an item of `fns` with `var: true`, `used_before`, `used_now`,
  `at_before`, `at_now` and `users`;
  a function lists `uses`; a link lists `uses` pairs. The other languages are not built yet.
- A box on the map can be dragged; an open box by its title row. Its arrows follow, and a
  button on the map puts the boxes back.

### Changed
- The parts of a change are read in one order and have numbers. The first screen draws them in
  that order, three across, with a line from each part to the next: the arrow with its count
  where the code joins the two, a faint dotted line where the next part is only next. The
  other arrows between parts show with the pointer on a card. Before, parts that call each
  other were drawn in layered groups, and the rest in rows by size.
- Next and Previous go through the whole change: after the last change of a part comes the
  first change of the next part. The panel says "Part 3 of 89 · change 41 of 298". Before,
  Next stopped at the end of a part, and `j` and `k` walked the functions in file order with a
  count of their own. `j` and `k` now do what `n` and `p` do.
- A diff shows a line that only moved in or out (a block put under a new `try:` or `if`) once,
  with a mark, where it showed it removed and added again. The count above the code says how
  many lines only moved in or out. The bright mark inside a changed line follows whole words.
- A call in the code that can be followed is blue and underlined; it was a dotted underline in
  the colour of the code.
- Python: `x = a or Class()` types `x` when every side says the same class, so calls on `x`
  are followed where they were missed.
- Data file: a flow step's `mod` is the short name of the function's own file, also for a file
  that was not edited. It was the package box for such a file.
- "By folder": the functions of an open module are laid out by the calls between them, callers
  at the left and what they call at the right, with the arrows drawn. They were one column with
  curved arrows piled at its right. A module of more than 120 boxes is a list in columns, and the
  arrows of the picked function run in the gaps between the boxes.
- Arrowheads keep one size. On a thick arrow they were three times as big.
- Only the next step of a flow says "next". Every function the picked one calls used to.
- A very large change opens in seconds. The map draws the 24 biggest parts and the 150 biggest
  of the smaller ones, and says how many there are; search and "By folder" reach the others.
  Lists in the panel show a screen and grow on request. On a crowded picture only the two
  strongest arrows of each box show until a box is pointed at or picked. On a made-up change of
  40,000 functions the first box is drawn in about 3 seconds, where it took 169.
- The first screen draws its text at a readable size (11 px or more at 1440 by 900) and lets
  the picture run past the edge, where it used to shrink everything to fit.
  "By folder" does the same: a picture too big for the screen opens at 80% (it was 45%) and is
  read by panning and the small map.
- The key sits under the map and no longer covers boxes.
- "By folder" groups the files of a source folder that holds several projects (such as
  `web/src`) into one box each, where they were loose boxes before.
- A plan page has a one-row header: the views are one "Show" choice, and the header holds one
  send button.
- Today, on a plan page, shows only what is in the code today.
- The functions of a part of a plan are one column of cards with one right edge.
- In a list, a function name that does not fit beside its tags goes to its own line whole. It
  used to break in the middle of a word.
- Parts that call no other part are laid three across, so the first screen of such a change
  fits beside the panel at 1440 wide. Four across ran under the panel. (At 1280 wide the third
  column is still partly under it.)
- The first screen starts with the first part in the panel's list: the biggest part of a
  change, the first part of a plan. Parts that call each other used to be drawn at the top
  whatever their size, and the widest group of them first, so a change could open on its
  smallest parts and a built plan on code the plan never named.
- The "step 2" tag beside a call in the code can be clicked, like the name it sits beside.
- `docs/` screenshots, the recording and the pages in `examples/` are made again with this page.
- A box you have looked at is marked with an eye, not a tick.
- The plan page that is a file (no `--watch`) gives only the answers as text to copy, not the
  whole plan again.

### Fixed
- Before and Now did nothing in a function's panel: it kept showing the diff and every call.
  Before now shows the code and signature as they were, without the calls that are new; Now
  shows them as they are, without the calls that were removed.
- An answer no longer moves to another item when the plan is revised. Answers are kept by
  file path and function name, not by position.
- A plan with `functions`, `links` or `entries` that are not lists, or a `status` that is not
  text, gets one plain line and no traceback. A module status the tool does not know is refused
  instead of drawn as "changed".
- A plan against built no longer shows text left from planning ("No code is written until you
  accept the plan", "0 of 6 answered").
- Small wording: "1 modules", a header that read "on" with no commit after it, a changed
  command listed under commands the plan adds.
- Comparing a commit with itself says so, on the page and in the terminal.
- A page that is watching says "No source file has changed yet", not that nothing changed
  between two commits.
- The page no longer scrolls sideways at phone width.
- Plan against built: a function, file or entry point that was deleted, removed or edited
  without being planned says so ("deleted, never planned"). It used to read "built, never
  planned".
- "1 module is new" in the summary, where it said "1 modules are new".
- "Skip to the map" lands on the box at the top left of the map, where reading starts. It
  landed on whichever box came first in the page's own order.
- Esc in a box you are typing a note in only leaves the box. It used to close the view, so the
  next key was no longer about the thing you were answering.
- An untouched file that sits beside changed files of its folder (`web/src/lens.ts`) is drawn
  inside that folder's box, not loose beside it.

### Removed
- "Edit the plan" on the plan page: the forms to rename, add and delete modules and functions
  and to draw links, Undo and Redo, and "Download edited plan.json". The developer answers a
  plan; the agent that wrote it changes it.

## [1.0.2]

### Changed
- The opening picture is laid out by who calls whom and draws only the strongest call of each
  part. The other calls show when a part is picked, and the part's panel lists them.
- A part is named by where it lives, then by what starts it. No two parts share a name.
- Changed functions in the same file that do not call each other form a part of their own, and
  the smaller parts sit in a grid under the picture. "Separate edits" holds only functions on
  their own.
- Inside a big part, boxes are grouped by module, arrows go around boxes, and with a step picked
  only its own arrows are strong.
- Search says how many functions matched and can show the rest.
- Accepting every plan answer at once can be undone.
- On a narrow screen the key starts folded.
- React 19, @xyflow/react 13 and TypeScript 7.

### Fixed
- A diff no longer hides a real change as "changed only in spacing" (a space inside a string, or
  a Python line moved to another indent).
- A call that was reversed (`a` called `b`, now `b` calls `a`) is shown in the right order on
  each side.
- A function named by a changed test file is no longer reported as in no test. Where a name
  search cannot tell, the page says so.
- JavaScript: `exports.a = exports.b = function` gives both names the same body, with no
  made-up call between them.
- `--watch` rebuilds when a file outside the map changes, such as a README, and lists deleted and
  new files.
- Counts of files outside the map are true totals, and a binary file shows no line counts.
- "Ask" on a planned arrow has a place to write the question.
- A link to a nested package opens that package in a new tab.
- Keys do nothing on the page behind an open dialog.

## [1.0.1]

### Added
- A flows file may list the `functions` of a part without an order. changemap orders them by the
  real calls, so an agent can group a change by theme and no step is marked "(not found)".

### Changed
- With a step picked, each arrow to a next call leaves the box on its own line, and a call that
  leaves the part ends in a short named stub.
- JavaScript: every name in `a.f = a.g = function` is read as a method.
- The agent skill says what followed, matched by name and not followed mean, when to use
  `functions` and when `steps`, and how to list the changed ids from the outline.
- New demo recording and screenshots that show the parts of a change and the flow in the code.

## [1.0.0]

First release.

### Added

- `install.sh`: one-line install for macOS and Linux (uses uv or pipx, installs uv if neither is there).
- Reading aids: the calls a function makes next, in order, full names, calls in code as links, the flow
  marked in the code, and "Read this part top to bottom".
- Flows for changes with no entry point: changed functions that no route, job or `main` reaches
  become parts, group flows: a starting function and the changed code below it, with shared code as parts of its own. Every flow now carries `changed`,
  `lines` and `spans`; the data lists `loose` (changed functions on no flow). Steps carry `id`,
  functions carry `lines`, modules carry `module`.
- Data: `commits` (the author's own subjects, oldest first), `about` (a pull request description when it is known
  without extra requests), and `other` (changed files the map does not draw, by kind, with line counts and, for
  tests, the changed functions they name). A range of more than one commit is titled "N commits".
- An entry flow keeps the steps that run changed code when it is longer than sixteen steps.
- `--outline FILE` (`-` for standard output): a short plain-text outline of the flows and changed
  functions, at most about 60 KB, for an agent to read in place of the data file.
- `--flows FILE`: flows an agent wrote, checked against the map (unknown steps dropped, hops with
  no call marked as claimed) and drawn before the computed ones. Works with `--watch` (read again
  on every rebuild) and `--plan FILE BASE HEAD`.
- The page draws the parts ("By part" or "By folder"), the flows an agent wrote (marked as
  written by the agent and not checked), the changed functions on no flow, the commits, the
  description, the files it does not draw, and why each skipped file was skipped.
- The `changemap` command: one offline HTML page from the current branch, two commits
  (`changemap BASE HEAD`), a GitHub pull request (`changemap pr NUMBER`), a plan file
  (`--plan`), or the working tree (`--watch`). Options: `--out`, `--open`, `--json`, `--outline`, `--flows`, `--repo`,
  `--remote`, `--port`, `--no-cache`, `--version`. Commands: `doctor` and `feedback`.
- Pull requests by web address, with no clone: `changemap URL` for a pull request or compare
  link on GitHub, or a merge or pull request on GitLab, Gitea, Forgejo, Codeberg, Azure DevOps
  or Bitbucket Cloud, and `changemap --remote URL BASE HEAD` for two commits on any git
  server. `changemap pr NUMBER` uses `gh` if it is installed and otherwise reads `origin`.
  `--plan FILE URL` judges a plan against a pull request on a server. `changemap doctor` also
  checks the language packages and the cache folder.
- Six language readers: Python (standard library `ast`), TypeScript and JavaScript, Java, Rust,
  C and C++, and HTML templates (tree-sitter). Entry points found: routes, background tasks,
  event listeners, commands (also argparse sub-commands and `[project.scripts]`) and `main`.
- The page: a map that opens in place from packages to modules to functions; Before, Now and
  What changed on one layout; per-function diffs with line numbers and a whole-file tab; ordered
  "how it runs" flows, before and now; flags with Markdown export; search, keys, Back and
  Forward, light and dark theme; the totals of calls followed, matched by name and not followed (counted over the functions the map
  draws, and the data says so in `reader.scope`).
- Plan view: draw a plan on today's code; accept, reject or ask on each item; edit the plan;
  copy the answers back to the AI; and `--plan FILE BASE HEAD` to compare the plan with what
  was built (built, not found in the code, built but not planned).
- `--watch`: serve the working tree on `127.0.0.1`; the open page redraws as files change and
  marks what just changed.
- Side-by-side diffs, code that moved inside a function tagged as moved, a list of keys (`?`),
  and a page that stays usable on very large maps.
- A parse cache keyed by git blob id, so a second run re-reads only what changed. Above 15,000
  source files only the files the change can reach are read, and the page says so.
- One call-following step for all six languages: a call is followed when it is certain, matched
  by name when only the name agrees, and counted as not followed otherwise. Places that only
  refer to a function (a table, a callback) are counted apart from calls.
- The agent skill `skills/changemap/` (Agent Skills format) and the Claude Code plugin in
  `.claude-plugin/`.
- Documentation, issue forms and a security policy.

### Known limits

- Step order in a flow follows the order calls are written, not branches or loops.
- Calls through values the code does not type, function pointers and reflection are not
  followed. The page counts them.
- The lines added or removed in a call are not shown on its arrow; the arrow's panel lists the
  caller and callee pairs.
- Moved code is found only when a deleted and a new module in one package share function names.
