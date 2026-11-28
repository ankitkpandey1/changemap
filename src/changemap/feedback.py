"""`changemap feedback`: draft an issue about the tool itself.

The draft holds only what the user writes plus the version and `changemap doctor` output. It
never reads the user's repository. Filing needs `--send` and a typed yes.
"""

from __future__ import annotations

import os
import tempfile
from urllib.parse import quote

from changemap import doctor
from changemap.errors import ChangemapError
from changemap.git import run

REPO = "ankitkpandey1/changemap"
KINDS = {
    "arrow": "Wrong or missing arrow",
    "screen": "Confusing screen",
    "crash": "Crash",
    "idea": "Idea",
    "other": "Other",
}
TEMPLATE = """\
### What were you trying to do?

(one or two sentences)

### What happened?

(describe the shape of it; no code, file paths, names or URLs from your own repository)

### What did you expect?

(one sentence)

### Language of the code

Python
"""


def draft(kind: str, body: str | None) -> tuple[str, str]:
    """The issue text and the doctor output it carries."""
    facts, _ = doctor.report(paths=False)
    text = (
        f"{(body or TEMPLATE).rstrip()}\n\n### Kind\n\n{KINDS[kind]}\n\n"
        f"### Output of `changemap doctor`\n\n```text\n{facts}\n```\n"
    )
    return text, facts


def link(title: str, facts: str) -> str:
    """The pre-filled issue form, for people who would rather send it themselves."""
    query = f"template=feedback.yml&title={quote(title)}&doctor={quote(facts)}"
    return f"https://github.com/{REPO}/issues/new?{query}"


def send(title: str, body: str) -> str:
    """File the issue with gh and return what gh prints (the issue's address)."""
    handle, name = tempfile.mkstemp(suffix=".md")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(body)
        done = run(["gh", "issue", "create", "--repo", REPO, "--title", title, "--body-file", name])
    finally:
        os.unlink(name)
    if done.returncode != 0:
        raise ChangemapError("gh could not file the issue. Run `gh auth login`, or use the link above.")
    return done.stdout.decode("utf-8", "replace").strip()
