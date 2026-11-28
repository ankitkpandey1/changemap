---
name: changemap
description: Make a clickable before/now map of a pull request, a branch, two commits or a plan, then answer questions about the change from its data file instead of reading the diff. Use when the user says "what does this PR do", "explain this PR", "map this change", "show me what changed", "how does this route run now", "draw the plan before you code", or hands you a changemap review-notes file, or wants to report a problem with changemap itself. Also use before reviewing any change over about 500 lines.
license: Apache-2.0
compatibility: Needs the changemap command (uv tool install changemap) and git. The GitHub command-line tool gh is optional; it is needed only for pull request numbers and for filing feedback.
metadata:
  author: changemap authors
  version: "1.0.0"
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
`uv tool install changemap` (or `pipx install changemap`). Do not install without a yes.
Run `changemap doctor` if anything fails.

## 2. Make the page

Pick the line that matches what the user said. Always pass `--json` so you have the data file.

- A pull request number: `changemap pr 123 --json /tmp/changemap.json --open`
- The current branch against the default branch: `changemap --json /tmp/changemap.json --open`
- Two commits or refs: `changemap BASE HEAD --json /tmp/changemap.json --open`
- Another folder: add `--repo DIR`. Another page path: add `--out FILE`.

Tell the user, in one line, where the page is. The command prints the path.

If the command stops with a sentence, relay that sentence and what it says to do. Do not retry
with guessed options.

## 3. Pass on what the script could not follow

The data file has `reader: {followed, guessed, missed}`. These count calls the script followed
for certain, matched by method name only, and could not follow.

- Tell the user all three numbers in one short sentence.
- Say that arrows drawn from a guess are marked on the page.
- When `missed` is above zero, say the map may lack some arrows. Never say the change is safe
  or complete.

## 4. Answer follow-up questions from the data file

Read `references/data-file.md` for the shape of the file. Then:

- Answer "what changed", "what runs now", "who calls this" from the JSON first.
- Read source code only when the user asks how something works inside, and only that function.
- Say which part of the answer is from the map and which from the code you read.
- If the file does not hold the answer, say so. Do not guess.

## 5. Summary, only if asked

Do not write a summary unprompted. If the user asks for one, write at most five plain
sentences from the data file only: what is gone, what is new, what is connected for the first
time, which routes or tasks changed. Start with "Written by a model from the changemap data:".
Never put model text into the page.

## 6. Plan before code

When you propose a feature or a large change, draw the plan before writing code.

1. Write `plan.json`. The format is in `references/plan-file.md`.
2. Run `changemap --plan plan.json --open`.
3. Tell the user: dashed boxes and arrows are a plan written by a model; they are a claim, not
   computed from code. Wait for their review. Do not start the code.
4. When they hand back their Markdown notes, read it, change the plan, and draw it again.
5. Start coding only when the user says the plan is accepted.

Plan against built (marking each planned item built or not) is not built yet. Do not promise it.

## 7. Act on review notes the user hands back

The page exports the reader's flags as Markdown. It starts with `# Review notes:` and has
numbered items. Each item has a title, a `Where:` line and a note.

1. Read every item. Use `Where:` to find the box, arrow or flow it points at.
2. For each item, either fix the code or answer the question. Say which you did.
3. Do not skip an item and do not argue the reader out of one. If an item is unclear, ask.
4. Run changemap again on the new state and tell the user the new page path.

## 8. Feedback about changemap itself

If the user, or you, hit a problem with the tool (wrong or missing arrow, confusing screen,
crash, idea), follow `references/feedback.md`. Draft the issue, search for duplicates, show the
whole draft, and file it only after an explicit yes. Never put the user's code, paths, names or
URLs in it. Security problems never go in a public issue.

Do not confuse this with flags. Flags are the reader's notes on their own pull request and stay
on their machine.
