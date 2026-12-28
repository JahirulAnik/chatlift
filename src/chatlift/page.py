"""Make one web page from a backup file, to read the chats without LibreChat."""

from __future__ import annotations

import html
import json
import os
import tempfile
from importlib.resources import files
from pathlib import Path
from typing import Any

from .backup import read_chats

PLACE = "<!--CHATS-->"


def write_page(source: Path, target: Path) -> int:
    """Returns the number of chats. The page appears only when it is complete."""
    before, after = files(__package__).joinpath("page.html").read_text("utf-8").split(PLACE)
    count = 0
    handle, name = tempfile.mkstemp(prefix=target.name + ".", suffix=".part", dir=target.parent)
    part = Path(name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as page:
            page.write(before)
            for _, chat in read_chats(source):
                page.write(_block(chat))
                count += 1
            page.write(after)
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
    return count


def _block(chat: dict[str, Any]) -> str:
    options = chat.get("options")
    if not isinstance(options, dict):
        options = {}
    last = [str(m.get("createdAt") or "") for m in chat["messages"] if isinstance(m, dict)]
    date = max(last, default="") or str(options.get("updatedAt") or "")
    facts = {
        "title": str(chat.get("title") or "Untitled"),
        "date": date,
        "archived": "true" if options.get("isArchived") else "false",
    }
    names = " ".join(f'data-{key}="{html.escape(value)}"' for key, value in facts.items())
    # Without "<" in the data, no text in a chat can end this block and become part of the page.
    data = json.dumps(chat, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    data = data.encode("utf-8", "backslashreplace").decode("utf-8")
    return f'<script type="application/json" data-chat {names}>{data}</script>\n'
