---
name: changemap
description: Show what a large pull request or branch does as a clickable before/now map of the code, without reading the diff. Use for "what does this PR do", "explain this PR", "map this change", "show me what changed in the architecture", or before reviewing any change over about 500 lines.
---

# changemap (draft: the `changemap` command is not built yet, see SPEC.md)

The page is made by a script, not by you. Do not read the diff to describe the change.

1. Work out the two commits.
   - A pull request number: `changemap pr <number> --open --json /tmp/changemap.json`
   - A branch or "my changes": `changemap --open --json /tmp/changemap.json`
   - Two refs: `changemap <base> <head> --open --json /tmp/changemap.json`
2. Tell the user the path of the page in one line.
3. Only if the user asks for a summary: read the JSON file, not the diff. Write at most five
   plain sentences: what is gone, what is new, what is connected for the first time, which
   routes changed. Say that you wrote them from the map's data. Use only facts in the file.
4. For follow-up questions, answer from the JSON first. Read source code only when the user
   asks about how something works inside.

5. When you propose a feature or a large change: write the plan as a plan file (SPEC.md
   section 10), run `changemap --plan plan.json --open`, and let the user look before you code.

Never give a verdict on the change. This skill is for understanding, not review.
If the command reports blind spots (unresolved calls, unsupported files), pass them on.
