"""Short names and package labels for modules, as the map shows them."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

CONTAINERS = {"crates", "packages", "apps", "libs", "modules", "services", "projects", "plugins"}
DOMAINS = {"com", "org", "net", "io"}  # the start of a Java package: com.acme.app


def parts(module: str) -> list[str]:
    """The parts of a dotted module name that say something.

    Four things are dropped. In a project folder that sits inside a bigger repository
    (`providers/x/src/pkg/...`) everything up to the nested `src` is the repository's layout,
    not the code's; but a monorepo's folder of projects (`packages/x/src/...`) goes alone, because
    the project's name says where the code is. A reverse domain (`com.acme.app...`) is not a place.
    And a package whose name repeats (`app.app.x`) shows the name once.
    """
    names = module.split(".")
    if len(names) > 2 and names[0] in CONTAINERS:
        names = [names[1], *names[names.index("src", 2) + 1 :]] if "src" in names[2:] else names[1:]
    elif len(names) > 3 and names[0] in DOMAINS:
        names = names[2:]
    elif "src" in names[1:]:
        cut = len(names) - 1 - names[::-1].index("src")
        if cut >= 1 and cut + 1 < len(names):
            names = names[cut + 1 :]
    if len(names) > 1 and names[0] == names[1]:
        names = names[2:] or names[:1]
    return names


def _shown(module: str) -> list[str]:
    """The parts a box shows. A package's `__init__` (also a folder's `index.js`) is named for its package."""
    return parts(module.removesuffix(".__init__"))


def short(module: str) -> str:
    """The last two parts: enough to tell modules apart, short enough to read."""
    return ".".join(_shown(module)[-2:])


def leaf(module: str) -> str:
    return _shown(module)[-1]


def top(module: str) -> str:
    """The top-level package, used as the box for modules the change did not touch."""
    return parts(module)[0]


def _folder(module: str) -> list[str]:
    """The folders a module is shown under. A file that sits straight in a project's `src`
    (`web/src/App.tsx`) has no folder left once the layout is dropped, so it is under its project (`web`)."""
    shown = parts(module)[:-1]
    if shown or "." not in module:
        return shown
    above = [name for name in module.split(".")[:-1] if name != "src"]
    return above[-1:] or ["src"]


def folder_label(module: str) -> str | None:
    """The folder of a file whose name is all that is left of it once the layout is dropped
    (`web.src.lens` is `lens`, in `web`). None for a module inside a package: its package is its box."""
    if len(parts(module)) != 1:
        return None
    folder = _folder(module)
    return folder[-1] if folder else None


def group_labels(modules: Iterable[str]) -> dict[str, str | None]:
    """The package label to draw each module under, or None when it stands alone.

    The label is the name of the folder the module is in. A package's `__init__` is named
    `pkg.__init__`, so it sits under its own package, though its box shows `pkg`. A box around one
    module says nothing, so a module alone in its folder joins the folder above when that one
    already holds a group, and otherwise stays ungrouped.
    """
    folders = {m: _folder(m) for m in modules}
    own = Counter(f[-1] for f in folders.values() if f)
    labels: dict[str, str | None] = {}
    for module, folder in folders.items():
        if folder and own[folder[-1]] > 1:
            labels[module] = folder[-1]
        elif len(folder) > 1 and own[folder[-2]] > 1:
            labels[module] = folder[-2]
        else:
            labels[module] = None
    return labels
