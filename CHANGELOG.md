# Changelog

All notable changes are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project follows
[Semantic Versioning](https://semver.org/).

## [Unreleased]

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
