# Requirements

What the owner needs from changemap, in his words where possible. Taken from an interview on
2026-11-28. What it says about answering a plan and about very large changes was added on
2026-11-29, from what he said that day. SPEC.md says how to build it; where the two disagree,
this file wins and SPEC.md must be fixed.

## The need in one paragraph

AI writes pull requests of 1,000 to 15,000 lines. Nobody can read them line by line. The owner
wants to open a change he did not write and understand it at the depth he chooses: the picture
in 2 minutes, more in 10 minutes, everything he needs in 30. The same tool must work before the
code exists (a plan), while the AI is coding, and on the finished pull request. It must still
work when the change is far larger: "Making millions of LoC diff accessible too, with least
cognitive effort, UI does heavy lifting."

## Principles

1. **The map is the product.** "Map is your bread and butter. Zoom out: 2 minute picture. Drill
   down: get lower details." The first screen is the map, with no click needed.
2. **Depth is the user's choice.** Nothing forces a full read; nothing stops one.
3. **Details open inside the map.** A package opens into its modules, a module into its
   functions and the calls between them, a function into its code diff. One continuous picture,
   like zooming a street map. The side panel is secondary; a panel that is a long list instead
   of a picture is a fault.
4. **Show changes clearly; do not judge.** Things that can break should be plain to see from
   how the change is drawn. No verdicts, no warnings list as the main feature.
5. **The script does the work.** The page costs no tokens. Words from a model are optional,
   and are always marked as written by a model.
6. **Bad names in the code are the code's problem.** The tool shows the names as they are and
   does not invent meanings for them.
7. **No code, no friction.** "No code no friction solution. Agentic coding optimized." The
   developer looks and clicks. He writes no code, no JSON and no command to answer the AI, and
   copies nothing by hand between the page and the AI when the AI opened the page for him.

## What the user must be able to find out

All four, from the same map:

- **The approach.** What was replaced by what; the shape of the solution.
- **What it touches.** Which parts changed and which did not.
- **How the flow runs now.** For a route or job: what runs, in order, before and now.
- **What can break.** Seen from the drawing: callers that were not updated, changed code no
  test reaches, data and settings changes, changed code that many routes depend on, and
  anything else of that kind.

## What the user does with it

- Approve the approach or push back, before reading lines.
- Read only the parts that matter.
- Explain the change to other people.
- Steer the AI while the work is still going on.

## Must have

### Code on the page

- Click a function: see its before/now diff, only that function.
- From there, open the whole function or file, before and now.
- Click an arrow: see the calling lines that were added or removed.
- "Code inside changed" with nothing more to see is a fault. (Found on `lib.deps` in the
  public example: two functions changed inside, and the page showed no way to see how.)
- Each module says in one computed line what happened to it, for example "2 functions edited
  inside; 2 callers removed; 2 new callers".

### Flow

- A route or job shows the order things run in, before and now, not only what is connected.
- The best form for this (step list, lit path, sequence drawing) is to be chosen from
  research on how people read and understand code and diagrams, not by guess.
- The parts of a change are connected and can be gone through one by one: one order with
  numbers, a line from each part to the next, and a Next that does not stop at the end of a
  part. The page shows what is left. A line never claims a call the code does not have.

### Variables

- "It must also highlight vars added or changed or deleted whatever, just like flow." A
  variable that is added, changed or deleted is a box on the map like a function, with its old
  and its new value.
- Which variables: the ones outside functions. Module values and constants, class fields and
  enum members. A variable inside a function stays in that function's diff.
- An arrow runs from each function that reads or writes the variable. A function that reads a
  changed value is drawn even when its own code was not edited.
- A plan may name variables to add, change or delete. They are answered like the rest of the
  plan, and plan against built says built, missing or never planned.

### Noise

- Renames, moved code, formatting, generated files and tests are folded away and counted
  ("moved 12 functions, 900 lines of tests"), and can be opened. The map shows real changes.

### Words about the approach

- Always: short computed sentences (zero tokens).
- Optional: a note written by a model through the skill, shown apart from computed facts and
  labelled as written by a model.

### The four moments

1. **Plan before code.** The AI's intended change drawn on today's code. "It is like changemap
   which shows diff but before code change is actually made": the plan reads like a finished
   change, with its parts, what each function does, its steps and the calls.
2. **While the AI is coding.** `--watch`: the open page redraws on its own as files change,
   and what just changed is easy to spot.
3. **Plan against built.** What was planned and built, planned and missing, built but never
   planned.
4. **The finished pull request.** Before and now.

### Answering a plan

- Any part, function, step or call of the plan takes an answer with one click: OK, Not needed,
  Ask (with a note) or More detail. On a call there is also "Call this instead", picked from a
  list. No answer means no objection, so the developer answers only what he wants changed.
- The developer changes a plan by answering it, not by typing a new one: the page has no
  form to rename, add, delete or re-link boxes. The AI that wrote the plan changes it.
- The page gives back the answers in a form the AI reads and re-plans from.
- The answers go back with no copy and paste. The command that opened the page takes them
  from the page, keeps them in one file beside the plan, and prints them for the AI when the
  developer presses Send or Approve. A page opened as a plain file cannot send; it gives the
  answers as text to copy.
- When the AI has changed the plan, the same page shows the new plan and marks what is new,
  changed or gone since the last answers. An answer stays on the thing it was given to, and
  stops counting when the plan changes what it says there.
- Approve ends the planning. The AI writes the code from the approved plan, and the same map
  then shows the plan against what was built, part by part.
- A plan that does not fit today's code is never shown to the developer. The tool refuses it
  and tells the AI each problem in one line.
- The one thing the page may write is the answers. It sends them only to the command that
  serves it, on `127.0.0.1`; the command checks the address and a one-time token, and writes
  only the answers file beside the plan. Nothing leaves the machine. (Allowed by the owner on
  2026-11-29.)

### Very large changes

- A change of a million lines opens in seconds and shows a first screen a person can take
  in: the biggest parts of the change, not every part.
- Everything that is not drawn stays within reach: by search, by folder, and by lists that
  grow a screen at a time.
- The page does the heavy work. The reader is never asked to wait minutes or to scroll
  thousands of boxes.

### Who uses it and how

- A reviewer runs it on his own machine.
- The owner runs it during his own development and planning.
- AI agents read the data file to answer questions about the change.
- Not needed now: a CI job that posts the page; the author attaching it to the pull request.

### Languages in the first release

Python, TypeScript and JavaScript, Java, Rust, C and C++, HTML.

### Install and run anywhere

- Runs on Linux, macOS and Windows. No Node, JVM, compiler or Graphviz on the user's machine.
- The page is one HTML file that opens offline in any current browser.
- Install like the best agent tools: point any coding agent at the README and it can install
  and use the tool with no other help. The README must be good enough for that, and for a
  person: what it is, one picture, one install command, one run command.

## Decisions the owner left to the builder

All UI and design choices are the builder's. ("UI design is up on you.") The owner said the map
is the product; if research shows a better form for some part, the builder may use it.

- **Flow view.** Decision: an ordered list of steps, grouped by module, before and now side by
  side with added, removed and changed steps marked; the same path lights up on the map; each
  step opens its diff. On the map an opened part is that same list: its steps top to bottom in
  run order, a step set in under the step that calls it. A flow that is no part (an entry point) is drawn as that list too, alone on the map, also when it is opened from By folder. Call-path tools of this kind beat plain browsing in studies (Reacher,
  Stacksplorer). No study compares this with a sequence diagram, so this is a judgement.
- **Before and now.** Decision: one merged map with added, removed and changed drawn
  differently, plus the switch to either side (Gleicher's "explicit encoding").
- **Drill-down.** Decision: open in place inside the map, neighbours keep their positions,
  breadcrumb and minimap always there; long code shows beside the map so the map stays in view.
- **Code diff.** Decision: one column (unified), per function, unchanged runs folded;
  side-by-side on request.
- **Plan check.** People over-trust a plan that only looks plausible (Plan-Then-Execute, CHI
  2025). So the plan view must show the plan against the real code and, later, against what
  was built.
- "CG-Diff" (arXiv 2609.32057) organises a change around the call graph and is the closest
  published work found. It is cited in the README.

- **What a box is at the top zoom level.** Decision: the page opens on the parts of the
  change: the separate jobs inside one pull request, each a box that holds the functions it
  touches. The folder view, packages as the code's own structure, is one click away ("By
  folder") and stays what the reader sees when they choose it. Both are drawn from the same
  data; a reader's choice is kept.
- **The plan file.** Decision: the AI writes the plan as parts (what each is for, and its
  functions in run order), files, and functions with one sentence on what each does, its steps
  in plain words and its calls. A function is named `path:function` everywhere. The older
  form, files with function names only, is still drawn.
- **Answers to a plan.** Decision: four answers and silence. "Silence means no objection" is
  a judgement: asking for an answer on every item made a six-file plan ask thirty questions.
  Answers are given in the side panel or with one key each (`a`, `x`, `q`, `m`).
- **How the answers get back.** Decision: the command that serves the plan waits, prints the
  answers and ends, so the AI that ran it reads them as the command's output. The address of
  the page is worked out from the plan's path, so a page left open finds the next plan.
- **How much of a very large change is drawn.** Decision: the 24 biggest parts in reading
  order and the 150 biggest of the smaller ones under them; lists show a screen and grow on
  request; on a crowded picture only the two strongest arrows of each box show until a box is
  pointed at or picked. These numbers are judgements from one test change.
- **The order the parts are read in.** Decision: a plan's or an agent's parts keep the order
  they were given. Of the computed parts, those joined by calls are read together, a part
  before the parts it calls; a part an entry point starts comes first, then the part with most
  changed lines. Then the smaller parts folder by folder, then the separate edits. The first
  screen shows only the line from each part to the next at rest; the other arrows between
  parts come with the pointer on a card.

## Quality bar

- The project will be open source. Highest quality of work.
- The owner is the sole author of every commit. No tool attribution lines.
- Clean room: no private code, names or pull request content in this repo.
- Screens follow Steve Krug's "Don't Make Me Think": self-evident, plain words.
- Design choices are checked against research and the current state of the art, and the
  sources are written down.

## Known gaps between this file and what exists (version 1.2.0)

Done:

- The map opens in place: package, then modules, then functions. Calls roll up to whatever
  boxes are on the map. Before, Now and What changed share one layout; an opened part shows
  the steps of the side chosen, closed up.
- An opened part reads top to bottom, and a function's panel starts with its code; the lists
  around it stand below, counted in one line above the code.
- Click a function: its diff, with What changed, Whole file, Before and Now tabs. Click an
  arrow: the calls behind it.
- Flow: routes, tasks, event listeners, commands and `main` that are new, moved, removed or
  run changed code, as ordered steps before and now, numbered on the map; and groups of changed
  functions that call each other where no entry point reaches them, so every big change has parts.
- The parts in one order: numbers on the cards and in the list, a line from each part to the
  next (the arrow with its count where the code joins them, dotted where it does not), Start,
  Next that goes on into the next part, and a tick on a part whose changes were all opened.
  An agent can name the parts in a flows file; the tool checks them against the code.
- Changed files outside the map (tests, docs, configuration, dependencies, CI, migrations, data) with line counts;
  the author's commit subjects and a pull request description in the data file.
- Flags with notes, exported as Markdown for the author or an AI agent.
- The reader's totals (followed, matched by name, not followed) on the page and in the data
  file; calls matched by method name are marked.
- Noise: tests left out; functions where only comments changed drawn grey and counted.
- Variables outside functions, in Python: added, changed and deleted, each a box with its old
  and new value and an arrow from every function that reads or writes it, edited or not.
- Plan before code (`--plan`): a plan with parts, what each function does, its steps and its
  calls, checked against today's code before it is drawn.
- Answering a plan by clicking (OK, Not needed, Ask, More detail, Call this instead), the
  answers back to the AI through the command that serves the page (`--plan FILE --watch`),
  the next plan on the same page with what changed marked, and Approve.
- Plan against built (`--plan FILE BASE HEAD`), read by the plan's own parts.
- A plan can name variables to add, change or delete (Python only). They are answered like
  functions, and plan against built says built, missing or never planned.
- A very large change: on one made-up change (40 packages, 4,000 files, 40,000 functions, 1.8
  million changed lines) the first box is drawn in about 3 seconds in Chrome, where it took
  169 seconds before, and the first screen has 165 boxes, where it had 26,878.
- While the AI is coding (`--watch`).
- The finished pull request, from a clone or by web address with no clone.
- Python, TypeScript and JavaScript, Java, Rust, C and C++, HTML.
- Linux, macOS and Windows; one install with no Node, JVM, compiler or Graphviz.

Still missing or limited:

- Variables are read in Python only. For TypeScript and JavaScript, Java, Rust, C and C++ this
  is not built yet; those still list only new named values. In Python a value set as
  `self.x = ...` inside a method is not a variable of the map, and a use is followed only where
  the code says what an object is: a field read through an object nothing types is not seen.
- For a planned variable, plan against built says whether the variable was built. It does not
  say whether the functions the plan lists under `used_by` really use it in the built code.
- The line from part to part is drawn between the bigger parts. The smaller parts in the grid
  have their numbers and no line. The ticks are kept in the browser the page was read in;
  they are not in the page file and do not reach another reader.

- Very large changes were measured on a made-up repository, in one browser. On it the
  command still takes about nine and a half minutes and 1.4 GB of memory, and the page is one
  63 MB file; none of that was made smaller. Measured again with variables read, on a busier
  machine: 937 seconds, against 926 for the code before variables on the same machine. One edit repeated in 40,000 functions is still
  about 26,800 parts, and a part that the code gives no name is named by a list of its files.
- A plan is compared with built code only between two commits. It is not redrawn against the
  working tree while the AI is still writing the code.
- An answer is given in the side panel or with a key, not on the box itself.
- A plan cannot say that a file or a function is renamed. Files match by path and functions
  by name.
- The page that sends answers was tried in Chrome on Linux only.
- Step order in a flow follows the order calls are written, not branches or loops.
- Parts are cut by calls between changed functions only. A mutual-recursion cycle or one hub that
  everything calls can still make a part with many functions; it is then cut again below its starting
  function, which may not match how a person would split it. A changed function that calls and is
  called by no changed function is in no part (`loose`).
- A test file is said to name a function when it uses its name as a word, in the same language; common names can match by
  chance. A shallow remote read lists no commits and reads the files of `other` only when the server can send them.
- A flows file is checked for names that are not in the map and for hops with no call. It is
  not checked for whether the agent's account of the change is right.
- The lines added or removed in a call are not drawn on its arrow.
- Moved code is found only when a deleted and a new module in one package share function names.
- Resolution is by names and stated types. Calls through values the code does not type,
  function pointers, reflection and dependency-injection configuration are not followed; they
  are counted. No per-language resolved share has been measured and published.
- "What can break" is read from the drawing (new and removed calls, entry points that reach
  changed code); there is no list of callers that were not updated after a signature change,
  and migrations, dependency files and configuration changes are not shown.
- Nobody outside the project has yet been asked whether the page makes a large change clear
  (SPEC.md section 11, M5).
