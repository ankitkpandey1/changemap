---
name: changemap
description: Make a clickable before/now map of a pull request (by number or web address), a branch, two commits, the working tree or a plan, then answer questions about the change from its data file instead of reading the diff. Reads Python, TypeScript and JavaScript, Java, Rust, C and C++, and HTML templates. Use when the user says "what does this PR do", "explain this PR", "map this change", "show me what changed", "how does this route run now", "draw the plan before you code", "watch my changes", or hands you a changemap review-notes file, or wants to report a problem with changemap itself. Also use before reviewing any change over about 500 lines.
license: Apache-2.0
compatibility: Needs the changemap command (uv tool install changemap or uvx changemap) and git. The GitHub command-line tool gh is optional; it is used for pull request numbers when present (without it, origin is read) and for filing feedback.
metadata:
  author: changemap authors
  version: "1.0.2"
  homepage: https://github.com/ankitkpandey1/changemap
allowed-tools: Bash(changemap:*)
---

# changemap

`changemap` is a script. It makes one offline HTML page from a pull request, two commits or a
plan file. It uses no model, so the page costs no tokens. Do not read the diff to describe the
change; run the tool and use its data file.

Never give a verdict on the change. This skill is for understanding, not for review.

## 1. Check the tool is there

Run `changemap --version`. If the command is missing, tell the user and offer
`uv tool install changemap` (or `uvx changemap` to run it once, or `pipx install changemap`). Never a bare
`pip install`: it may land in another project's environment. Do not install without a yes.
Run `changemap doctor` if anything fails: it prints the versions of changemap, Python, git and
gh, checks the language packages and the cache folder, and says how to fix each problem.

## 2. Make the page

Pick the line that matches what the user said. Always pass `--json` so you have the data file.

- A pull request number, inside a clone: `changemap pr 123 --json /tmp/changemap.json --open`
  (it uses `gh` if installed; without it, it reads the pull request from `origin`)
- A pull request or compare link, no clone needed (GitHub, GitLab, Gitea, Forgejo, Codeberg,
  Azure DevOps or Bitbucket Cloud):
  `changemap https://github.com/OWNER/REPO/pull/123 --json /tmp/changemap.json --open`
- Two commits on any git server, no clone: `changemap --remote URL BASE HEAD --json ...`
- The current branch against the default branch: `changemap --json /tmp/changemap.json --open`
- Two commits or refs: `changemap BASE HEAD --json /tmp/changemap.json --open`
- Another folder: add `--repo DIR`. Another page path: add `--out FILE`.
- To ignore the parse cache: add `--no-cache`. It is only a speed-up, never a source of wrong
  answers.

With a web address, the command fetches only the two commits and the source files it reads from
the git server, into a throwaway folder in the user's cache. Say so if the user asks where the
network is used. It never sends the user's code anywhere.

Languages read: Python, TypeScript and JavaScript, Java, Rust, C and C++, and HTML templates.
Files in any other language are ignored; if the change is mostly in one, tell the user the map
will be thin.

Tell the user, in one line, where the page is. The command prints the path.

If the command stops with a sentence, relay that sentence and what it says to do. Do not retry
with guessed options.

## 3. Pass on what the script could not follow

The data file has `reader: {scope, followed, guessed, missed, refs}` (and `languages`):

- `followed`: calls the script traced to one definition, for certain.
- `guessed`: calls matched by method name only. Arrows drawn from them are marked on the page.
- `missed`: calls it could not follow (values it cannot type, reflection).

Source files it could not read are in `skipped`, each with a reason; the command also prints
them on stderr and the page lists them. When there are any, say how many.

- Tell the user all three numbers in one short sentence.
- Say that arrows drawn from a guess are marked on the page.
- When `missed` is above zero, say the map may lack some arrows. Never say the change is safe
  or complete.

## 4. Answer follow-up questions from the data file

Read `references/data-file.md` for the shape of the file. Then:

- Answer "what changed", "what runs now", "who calls this" from the JSON first. For "which
  values changed" and "what reads this setting", read the items of `fns` with `var: true`
  (Python only).
- Read source code only when the user asks how something works inside, and only that function.
- Say which part of the answer is from the map and which from the code you read.
- If the file does not hold the answer, say so. Do not guess.

## 4b. Name the parts of a big change, only if asked

When the change is large and the user wants it told as a few parts, do not read the data file
(it can be many megabytes). Run inside the repository (BASE and HEAD may be full SHAs):

    changemap BASE HEAD --outline - --json /tmp/changemap.json --out /tmp/changemap.html

`--outline`, `--flows`, `--json` and `--out` combine. The outline goes to stdout, the page path to
stderr. The `change:` line is one commit subject, not a summary of the range. List the changed ids with
`changemap BASE HEAD --outline - | grep -E '^ *[-~+=][^ ]+:[^ ]+  :'`.

Then write a flows file and run again with `--flows FILE`:

- Group by theme with `"functions": [ids]`. Order does not matter: the tool orders them by the
  real calls and never marks one as claimed.
- Use `"steps": [ids]` only for a chain you know runs in that order. A hop the map has no call
  for shows as `(not found)` in the outline and as claimed on the page. That is a note, not an
  error.
- Name every changed function you can. Mark `skim` only for mechanical code.

Details and what the tool checks are in `references/flows-file.md`. The page opens on your
flows, marked as written by the agent.

## 5. Summary, only if asked

Do not write a summary unprompted. If the user asks for one, write at most five plain
sentences from the data file only: what is gone, what is new, what is connected for the first
time, which routes or tasks changed. Start with "Written by a model from the changemap data:".
Never put model text into the page.

## 6. Plan before code

When you propose a feature or a large change, show the plan before writing code. The user
answers by clicking; you read the answers as the command's output. Nothing is copied by hand.

1. Write `plan.json`. The format, the check and the answers are in `references/plan-file.md`.
2. Run `changemap --plan plan.json --watch --open`. If it prints problems, the plan does not
   fit the code: fix each line and run it again. The user never sees a plan with problems.
3. The command prints the page's address and then waits for the user. It can wait a long time,
   so run it in the background or with a long timeout. Tell the user in one line: the plan is
   open in the browser; dashed boxes are your plan, not code; answer only what should change,
   then press Send or Approve.
4. When the user presses Send or Approve, the command prints the answers and ends. If your
   wait ran out first, nothing is lost: run the same command again (same address, the open
   page reconnects), or run `changemap --plan plan.json --answers` to print the last answers.
5. First line `changes asked`: change `plan.json` to answer every line (`not needed`,
   `call instead`, `question`, `more detail`), leave unanswered items alone, and go to step 2.
   The page then shows your new plan and marks what changed.
6. First line `approved` or `approved with changes`: write the code now. With changes, make
   them as you write; do not open another round. Do not write code before this line.

Do not edit `plan.answers.json`; the page writes it. With `--stay` the command keeps serving
after an answer. Without `--watch` the command only writes the page as a file, which cannot
send: the user would have to copy the answers to you.

After the code exists, compare the plan with what was built (the approval prints the exact
command): `changemap --plan plan.json BASE HEAD --open`, or `changemap --plan plan.json URL` for
a pull request on a server. Each part of the plan shows what was built, what was not found in
the code and what was built but never planned. Files match by path and functions by name, so a
renamed item shows as not found. Once the planned files exist, `changemap --plan plan.json`
alone is refused; use the command with BASE and HEAD.

For a large plan, `changemap --plan plan.json --outline -` prints it by its parts, functions
and steps, so you can check it reads well before you open it.

## 7. Watch while you code

When the user wants to follow your work as it happens, run `changemap --watch --open` in the
background (`--port N` picks the port; add a commit to compare against it). The page redraws as
files change, including uncommitted and untracked ones, and marks what just changed. Tell the
user the address it prints. It serves on 127.0.0.1 only. Stop it when the user is done.

## 8. Act on review notes the user hands back

The page exports the reader's flags as Markdown. It starts with `# Review notes:` and has
numbered items. Each item has a title, a `Where:` line and a note.

1. Read every item. Use `Where:` to find the box, arrow or flow it points at.
2. For each item, either fix the code or answer the question. Say which you did.
3. Do not skip an item and do not argue the reader out of one. If an item is unclear, ask.
4. Run changemap again on the new state and tell the user the new page path.

## 9. Feedback about changemap itself

If the user, or you, hit a problem with the tool (wrong or missing arrow, confusing screen,
crash, idea), follow `references/feedback.md`. Draft the issue, search for duplicates, show the
whole draft, and file it only after an explicit yes. Never put the user's code, paths, names or
URLs in it. Security problems never go in a public issue.

Do not confuse this with flags. Flags are the reader's notes on their own pull request and stay
on their machine.
