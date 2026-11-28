# Feedback about changemap itself

Use this for problems with the tool: a wrong or missing arrow, a confusing screen, a crash,
an idea. Feedback goes to GitHub issues on `ankitkpandey1/changemap`. People and AI agents
can both send it.

This is separate from flags. Flags are the reader's notes on their own pull request. They stay
on the reader's machine and never go in an issue.

Security problems never go in a public issue. Send the user to the private report page:
https://github.com/ankitkpandey1/changemap/security/advisories/new

## Steps

1. **Draft** the issue from the form fields of the issue form (`.github/ISSUE_TEMPLATE/feedback.yml`):
   what you were trying to do, what happened, what you expected, the kind (wrong or missing
   arrow, confusing screen, crash, idea, other), the language of the code, and who is writing
   (an AI agent on a person's behalf). `changemap feedback` prints a draft to start from
   (`--kind arrow|screen|crash|idea|other`, `--title`, `--body-file`). It never reads the
   user's repository, and `--send` files the issue only after the user types yes.
2. **Search for a duplicate first:**
   `gh issue list --repo ankitkpandey1/changemap --search "short words about the problem"`
   If one matches, tell the user and offer to add a comment there instead.
3. **Add the facts about the tool:** the output of `changemap doctor` and of
   `changemap --version`.
4. **Remove private content.** Put in no code, file paths, names, URLs or pull request text
   from the user's repository. Describe the shape instead. Good: "a method call on an untyped
   parameter was not followed". Bad: anything with a real function name or path.
5. **Show the whole draft** to the user and ask: file this issue? Wait for an explicit yes.
6. **File it** with `gh issue create --repo ankitkpandey1/changemap --title "..." --body-file DRAFT.md`
   only after the yes.
7. If `gh` is missing, not signed in, or the answer is no: print the draft text and the
   pre-filled link `https://github.com/ankitkpandey1/changemap/issues/new?template=feedback.yml`
   so the user can send it themselves.

Tick the box "This issue contains no private code, names or URLs" only after step 4.
