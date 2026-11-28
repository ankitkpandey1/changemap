# CLAUDE.md

Read `AGENTS.md`. It holds the layout, the build and test steps, and the rules for this repo.
`REQUIREMENTS.md` is read first and wins over every other file.

Claude-specific notes:

- Do not add co-author or tool-attribution lines to commits, pull requests or files.
  The owner is the sole author.
- Do not commit, push, publish or change repository visibility unless asked.
- Plugin files are in `.claude-plugin/`. Check them with `claude plugin validate .` after any
  change to them or to `skills/changemap/`.
- Keep `skills/changemap/SKILL.md` under 500 lines; put detail in `skills/changemap/references/`.
