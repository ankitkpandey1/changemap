# changemap

See what a huge pull request does without reading it.

AI coding tools write pull requests of 1,000 to 15,000 lines. Nobody reads those line by line.
`changemap` compares two commits and makes one web page: a clickable map of how the code was
connected before and how it is connected now.

It is a tool for understanding, not for review. It gives no verdict.

It will read Python, TypeScript and JavaScript, C and C++, Java, Rust and HTML. It will also
draw a plan before any code is written, so you can see what an AI intends to build.

**It uses no AI model to make the page, so it costs no tokens.** A plain script reads the code
at both commits and works out the difference.

## What the page shows

- A map of the modules the change touched: deleted in red, new in green, changed in amber.
- Before / Now / What changed, on one fixed layout, so you see what appears and disappears.
- Click a box: its added, removed and changed functions, main ones first, with signatures.
- Click an arrow: the exact calls that were added or removed between two modules.
- Click an API route: what that route reached before, and what it reaches now.
- Headline lists: routes removed and added, links made for the first time, new named values.
- A plain statement of what the script could not see.

Open [`examples/litestar-fullstack-pr237.html`](examples/litestar-fullstack-pr237.html) in a
browser to try it on a real public pull request.

## Status

This repo holds the design and a working prototype. The real tool is not built yet.

| File | What it is |
|---|---|
| [`SPEC.md`](SPEC.md) | What to build, in order, with acceptance checks. Start here. |
| [`CLAUDE.md`](CLAUDE.md) | Rules for anyone (or any agent) building it. |
| [`prototype/`](prototype/) | The throwaway scripts that made the example. Python only. |
| [`skills/changemap/SKILL.md`](skills/changemap/SKILL.md) | Draft of the Claude Code skill. |
| [`REQUIREMENTS.md`](REQUIREMENTS.md) | What the tool must do for its user. Read this first. |
| [`examples/`](examples/) | Output on a public pull request. |
| [`plan/`](plan/) | The plan for building this tool, in the tool's own plan format. |

## Try the prototype

Needs `git`, Python 3.9+ and Graphviz (`dot`).

    prototype/run.sh /path/to/repo BASE_REF HEAD_REF out.html https://github.com/owner/repo

It handles Python only and is slow on big repos (about two minutes on a large one).

## Licence

Not chosen yet. The repo is private for now.
