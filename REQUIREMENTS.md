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

## Decisions the owner left to the builder

- **What a box is at the top zoom level.** Decision: packages, the code's own structure,
  because that is the picture developers already carry in their heads and it is always true.
  The separate jobs inside one pull request are shown as a way to light up part of that same
  map, not as a second layout.
- **The form of the flow view.** Open until the research is done.

## Quality bar

- The project will be open source. Highest quality of work.
- The owner is the sole author of every commit. No tool attribution lines.
- Clean room: no private code, names or pull request content in this repo.
- Screens follow Steve Krug's "Don't Make Me Think": self-evident, plain words.
- Design choices are checked against research and the current state of the art, and the
  sources are written down.

## Known gaps between this file and what exists (2026-11-28)

- No code diff anywhere on the page.
- Drill-down happens in the side panel, not inside the map; the map stops at modules.
- Flow shows what is reached, with no order.
- No folding of noise; no moved-code detection.
- No plan view in the real page, no comments, no editing, no `--watch`.
- No computed one-line summary per module.
- Only Python is read.
