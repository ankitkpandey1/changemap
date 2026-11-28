# Requirements

What the owner needs from changemap, in his words where possible. Taken from an interview on
2026-11-28. SPEC.md says how to build it; where the two disagree, this file wins and SPEC.md
must be fixed.

## The need in one paragraph

AI writes pull requests of 1,000 to 15,000 lines. Nobody can read them line by line. The owner
wants to open a change he did not write and understand it at the depth he chooses: the picture
in 2 minutes, more in 10 minutes, everything he needs in 30. The same tool must work before the
code exists (a plan), while the AI is coding, and on the finished pull request.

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

### Noise

- Renames, moved code, formatting, generated files and tests are folded away and counted
  ("moved 12 functions, 900 lines of tests"), and can be opened. The map shows real changes.

### Words about the approach

- Always: short computed sentences (zero tokens).
- Optional: a note written by a model through the skill, shown apart from computed facts and
  labelled as written by a model.

### The four moments

1. **Plan before code.** The AI's intended change drawn on today's code.
2. **While the AI is coding.** `--watch`: the open page redraws on its own as files change,
   and what just changed is easy to spot.
3. **Plan against built.** What was planned and built, planned and missing, built but never
   planned.
4. **The finished pull request.** Before and now.

### Answering a plan

- Comment on any planned box or arrow, and mark it accepted or rejected.
- Edit the plan on the map: add, delete, rename and re-link boxes.
- The page gives back the comments and the edited plan in a form the AI reads and re-plans
  from.

### Who uses it and how

- A reviewer runs it on his own machine.
- The owner runs it during his own development and planning.
- AI agents read the data file to answer questions about the change.
- Not needed now: a CI job that posts the page; the author attaching it to the pull request.

### Languages in the first release

Python, TypeScript and JavaScript, C and C++, Java, Rust, HTML.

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
  step opens its diff. Call-path tools of this kind beat plain browsing in studies (Reacher,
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
- Check before public release: "CG-Diff" (arXiv 2609.32057) organises a change around the call
  graph and is the closest published work found; it has not been read yet.

- **What a box is at the top zoom level.** Decision: packages, the code's own structure,
  because that is the picture developers already carry in their heads and it is always true.
  The separate jobs inside one pull request are shown as a way to light up part of that same
  map, not as a second layout.

## Quality bar

- The project will be open source. Highest quality of work.
- The owner is the sole author of every commit. No tool attribution lines.
- Clean room: no private code, names or pull request content in this repo.
- Screens follow Steve Krug's "Don't Make Me Think": self-evident, plain words.
- Design choices are checked against research and the current state of the art, and the
  sources are written down.

## Known gaps between this file and what exists (2026-11-28)

Done in the page (`web/`), shown on the public example:

- The map opens in place: package, then modules, then functions. Calls roll up to whatever
  boxes are on the map.
- Click a function: its diff, with Before, Now and Whole file tabs. Click an arrow: the calls
  behind it.
- Flow: routes, tasks and event listeners that are new, moved, removed or run changed code, as
  ordered steps before and now, numbered on the map.
- Flags with notes, exported as Markdown for the author or an AI agent.
- The reader's totals (followed, matched by name, not followed) are shown; calls matched by
  method name are marked.
- Functions where only comments changed are drawn grey and counted.
- Parts of the change: modules joined by a new or removed call can be lit up together.
- Back and Forward, a light and dark switch, search, and `/`, `Esc`, `j`, `k` keys.

Still missing:

- Plan view in the real page, editing a plan, comments on planned boxes, and plan against
  built.
- `--watch`.
- Calling lines on arrows.
- Step order follows the order calls are written, not branches or loops.
- Moved code is found only when a deleted and a new module in one package share function names.
- Languages other than Python (TypeScript and JavaScript, C and C++, Java, Rust, HTML).
- The installable command (in progress), so the README is written for the release.
- The page still reads the prototype's data shape, not the SPEC delta.
