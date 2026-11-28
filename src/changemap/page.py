"""Put the data into the built page. The result is one HTML file that works offline."""

from __future__ import annotations

import json
from importlib import resources
from pathlib import Path
from typing import Any

from changemap.errors import ChangemapError

PLACEHOLDER = "__CHANGEMAP_DATA__"


def template() -> str:
    """The built page, with the placeholder where the data goes."""
    try:
        text = resources.files("changemap").joinpath("page.html").read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        raise ChangemapError("The page file is missing from this install. Reinstall changemap.") from None
    if text.count(PLACEHOLDER) != 1:
        raise ChangemapError("The page file inside this install is damaged. Reinstall changemap.")
    return text


def render(data: dict[str, Any]) -> str:
    """The page with `data` written into it.

    The data sits inside a <script> element, so `</` and `<!--` are written so that the browser
    cannot read them as markup. JSON.parse reads both back as the same text.
    """
    payload = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    payload = payload.replace("</", "<\\/").replace("<!--", "<\\u0021--")
    return template().replace(PLACEHOLDER, payload)


def write(data: dict[str, Any], out: Path) -> None:
    """Write the page. Bytes, not text mode, so every system writes the same file."""
    out.write_bytes(render(data).encode("utf-8"))


def write_json(data: dict[str, Any], out: Path) -> None:
    out.write_bytes(json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
