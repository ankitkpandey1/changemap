# Rules for building changemap

Read `SPEC.md` first. These rules win when something is unclear.

1. **No model makes the page.** The page comes from code that compares two commits. Do not add
   a model call to the tool. The skill may add a short summary; see SPEC section 8.
2. **Say only what was computed.** Every number and name on the page comes from the delta file.
   If the tool could not see something, the page says so in plain words. Never guess.
3. **Simple.** One command, two commits in, one page out. No modes, no config file, no plugins
   system. Add an option only when a real case needs it.
4. **Don't make me think** (Steve Krug). A first-time reader must understand each screen without
   help. Plain words: "deleted", "new", "calls", not "removed symbol" or "edge". One obvious
   thing to click next. No jargon, no unexplained signs. Test by showing the page to someone
   who has not seen it.
5. **Main things first.** Lists are ordered by what matters: entry points, public functions and
   big changes on top; helpers folded away.
6. **One file, works offline.** The page is a single HTML file with no network requests.
7. **Clean room.** Nothing from a private codebase goes into this repo: no code, names, paths,
   pull request text or screenshots. Examples and tests use public, permissively licensed
   projects or fixtures written for this repo.
8. **Same input, same output.** Running twice on the same two commits gives the same bytes.
9. **Tests are part of the work.** Each milestone in the spec has acceptance checks. Run them and
   report the real result. Test clicks in a real browser, not only by loading the page.
10. **The prototype is evidence, not a base.** Read it to see what works. Do not extend it; build
    from the spec.

Read REQUIREMENTS.md before SPEC.md. Where they disagree, REQUIREMENTS.md wins.
